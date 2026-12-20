import html
import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from .config import BusinessConfig
from .storage import BookingStorage, SlotAlreadyTakenError

RU_WEEKDAYS = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")
PHONE_RE = re.compile(r"^\+?[\d\s\-\(\)]{7,20}$")


@dataclass
class DraftBooking:
    step: str = "service"
    service_id: str = ""
    master_id: str = ""
    booking_date: str = ""
    slot_time: str = ""
    client_name: str = ""


class BookingBotHandler:
    """Stateless-storage + lightweight draft FSM handler for Telegram booking updates."""

    def __init__(
        self,
        config: BusinessConfig,
        storage: BookingStorage,
        api: Any,
        admin_chat_id: int | None = None,
    ) -> None:
        self.cfg = config
        self.storage = storage
        self.api = api
        self.admin_chat_id = admin_chat_id
        self._drafts: dict[int, DraftBooking] = {}

    def handle_update(self, update: dict[str, Any]) -> None:
        if "callback_query" in update:
            self._handle_callback(update["callback_query"])
        elif "message" in update:
            self._handle_message(update["message"])

    def _is_admin(self, user_id: int) -> bool:
        return self.admin_chat_id is not None and user_id == self.admin_chat_id

    @staticmethod
    def _main_menu_kb() -> dict[str, Any]:
        return {
            "inline_keyboard": [
                [{"text": "\U0001f4c5 Записаться онлайн", "callback_data": "book:start"}],
                [{"text": "\U0001f5c2 Мои записи", "callback_data": "my:list"}],
                [
                    {"text": "\U0001f4cb Услуги и цены", "callback_data": "info:price"},
                    {"text": "\U0001f4cd Контакты", "callback_data": "info:contacts"},
                ],
            ]
        }

    def _welcome_text(self) -> str:
        name = html.escape(self.cfg.business_name)
        tag = html.escape(self.cfg.tagline)
        return (
            f"<b>{name}</b>\n"
            f"{tag}\n\n"
            f"Выберите действие ниже — запись занимает меньше минуты."
        )

    def _handle_message(self, msg: dict[str, Any]) -> None:
        chat_id = int(msg["chat"]["id"])
        user = msg.get("from", {})
        user_id = int(user.get("id", chat_id))
        username = str(user.get("username", ""))
        text = str(msg.get("text", "")).strip()
        if not text:
            return

        if text.startswith("/start") or text.startswith("/menu"):
            self._drafts.pop(user_id, None)
            self.api.send_message(chat_id, self._welcome_text(), reply_markup=self._main_menu_kb())
            return

        if text.startswith("/cancel"):
            self._drafts.pop(user_id, None)
            self.api.send_message(chat_id, "Оформление отменено.", reply_markup=self._main_menu_kb())
            return

        if any(text.startswith(c) for c in ("/admin", "/today", "/tomorrow", "/stats", "/export")):
            self._handle_admin_command(chat_id, user_id, text)
            return

        draft = self._drafts.get(user_id)
        if not draft:
            self.api.send_message(chat_id, self._welcome_text(), reply_markup=self._main_menu_kb())
            return

        if draft.step == "name":
            if len(text) < 2 or len(text) > 60:
                self.api.send_message(chat_id, "Введите корректное имя (от 2 до 60 символов):")
                return
            draft.client_name = text
            draft.step = "phone"
            self.api.send_message(
                chat_id,
                f"Отлично, <b>{html.escape(text)}</b>! Теперь введите номер телефона (например, <code>+7 999 123-45-67</code>):",
            )
            return

        if draft.step == "phone":
            if not PHONE_RE.match(text):
                self.api.send_message(chat_id, "Похоже, номер указан неверно. Введите телефон цифрами (например, +7 999 123-45-67):")
                return
            self._finalize_booking(chat_id, user_id, username, draft, phone=text)

    def _handle_callback(self, cb: dict[str, Any]) -> None:
        cb_id = str(cb["id"])
        data = str(cb.get("data", ""))
        msg = cb.get("message", {})
        chat_id = int(msg["chat"]["id"])
        message_id = int(msg["message_id"])
        user_id = int(cb["from"]["id"])

        self.api.answer_callback_query(cb_id)

        if data == "menu:home":
            self._drafts.pop(user_id, None)
            self.api.edit_message_text(chat_id, message_id, self._welcome_text(), reply_markup=self._main_menu_kb())
            return

        if data == "info:price":
            lines = [f"<b>Услуги и цены — {html.escape(self.cfg.business_name)}</b>\n"]
            for s in self.cfg.services:
                lines.append(f"• {html.escape(s.name)} — <b>{s.price_rub} руб.</b> ({s.duration_min} мин)")
            lines.append("\n<b>Мастера:</b>")
            for m in self.cfg.masters:
                lines.append(f"• {html.escape(m.name)} — {html.escape(m.role)}")
            kb = {"inline_keyboard": [[{"text": "\U0001f4c5 Записаться", "callback_data": "book:start"}], [{"text": "\u2b05 Назад", "callback_data": "menu:home"}]]}
            self.api.edit_message_text(chat_id, message_id, "\n".join(lines), reply_markup=kb)
            return

        if data == "info:contacts":
            txt = (
                f"<b>{html.escape(self.cfg.business_name)}</b>\n\n"
                f"\U0001f4cd Адрес: {html.escape(self.cfg.address)}\n"
                f"\U0001f552 График: {html.escape(self.cfg.work_hours)}\n"
                f"\U0001f4de Телефон: {html.escape(self.cfg.phone)}"
            )
            kb = {"inline_keyboard": [[{"text": "\U0001f4c5 Записаться", "callback_data": "book:start"}], [{"text": "\u2b05 Назад", "callback_data": "menu:home"}]]}
            self.api.edit_message_text(chat_id, message_id, txt, reply_markup=kb)
            return

        if data == "my:list":
            self._show_user_bookings(chat_id, message_id, user_id)
            return

        if data.startswith("my:cancel:"):
            bid = int(data.split(":")[2])
            rec = self.storage.cancel_booking(bid, user_id=user_id)
            if rec:
                self._notify_admin(
                    f"\u274c <b>Отмена записи #{rec.id}</b>\n"
                    f"Клиент: {html.escape(rec.client_name)} ({html.escape(rec.client_phone)})\n"
                    f"Дата: {rec.booking_date} в {rec.slot_time} ({html.escape(rec.master_name)})"
                )
            self._show_user_bookings(chat_id, message_id, user_id)
            return

        if data == "book:start":
            self._drafts[user_id] = DraftBooking(step="service")
            rows = [
                [{"text": f"{s.name} — {s.price_rub} руб.", "callback_data": f"book:svc:{s.id}"}]
                for s in self.cfg.services
            ]
            rows.append([{"text": "\u2b05 Главное меню", "callback_data": "menu:home"}])
            self.api.edit_message_text(chat_id, message_id, "<b>Шаг 1 из 5.</b> Выберите услугу:", reply_markup={"inline_keyboard": rows})
            return

        if data.startswith("book:svc:"):
            svc_id = data.split(":", 2)[2]
            svc = self.cfg.get_service(svc_id)
            if not svc:
                return
            draft = self._drafts.setdefault(user_id, DraftBooking())
            draft.service_id = svc.id
            draft.step = "master"
            rows = [
                [{"text": f"{m.name} ({m.role})", "callback_data": f"book:mst:{m.id}"}]
                for m in self.cfg.masters
            ]
            rows.append([{"text": "\u2b05 К услугам", "callback_data": "book:start"}])
            self.api.edit_message_text(
                chat_id,
                message_id,
                f"Услуга: <b>{html.escape(svc.name)}</b> ({svc.price_rub} руб.)\n\n<b>Шаг 2 из 5.</b> Выберите мастера:",
                reply_markup={"inline_keyboard": rows},
            )
            return

        if data.startswith("book:mst:"):
            mst_id = data.split(":", 2)[2]
            mst = self.cfg.get_master(mst_id)
            if not mst:
                return
            draft = self._drafts.setdefault(user_id, DraftBooking())
            draft.master_id = mst.id
            draft.step = "date"
            today = date.today()
            buttons = []
            row: list[dict[str, str]] = []
            for delta in range(self.cfg.days_ahead):
                d = today + timedelta(days=delta)
                label = f"{RU_WEEKDAYS[d.weekday()]} {d.strftime('%d.%m')}"
                row.append({"text": label, "callback_data": f"book:dt:{d.isoformat()}"})
                if len(row) == 2:
                    buttons.append(row)
                    row = []
            if row:
                buttons.append(row)
            buttons.append([{"text": "\u2b05 К мастерам", "callback_data": f"book:svc:{draft.service_id}"}])
            self.api.edit_message_text(
                chat_id,
                message_id,
                f"Мастер: <b>{html.escape(mst.name)}</b>\n\n<b>Шаг 3 из 5.</b> Выберите дату:",
                reply_markup={"inline_keyboard": buttons},
            )
            return

        if data.startswith("book:dt:"):
            bdate = data.split(":", 2)[2]
            draft = self._drafts.get(user_id)
            if not draft or not draft.master_id:
                return
            draft.booking_date = bdate
            draft.step = "slot"
            taken = self.storage.get_taken_slots(draft.master_id, bdate)
            free_slots = [t for t in self.cfg.time_slots if t not in taken]
            if not free_slots:
                kb = {"inline_keyboard": [[{"text": "\u2b05 Выбрать другую дату", "callback_data": f"book:mst:{draft.master_id}"}]]}
                self.api.edit_message_text(chat_id, message_id, f"На <b>{bdate}</b> все слоты уже заняты. Выберите другую дату:", reply_markup=kb)
                return
            buttons = []
            row = []
            for t in free_slots:
                row.append({"text": f"\U0001f552 {t}", "callback_data": f"book:tm:{t}"})
                if len(row) == 3:
                    buttons.append(row)
                    row = []
            if row:
                buttons.append(row)
            buttons.append([{"text": "\u2b05 К датам", "callback_data": f"book:mst:{draft.master_id}"}])
            self.api.edit_message_text(
                chat_id,
                message_id,
                f"Дата: <b>{bdate}</b>\n\n<b>Шаг 4 из 5.</b> Выберите свободное время:",
                reply_markup={"inline_keyboard": buttons},
            )
            return

        if data.startswith("book:tm:"):
            slot = data.split(":", 2)[2]
            draft = self._drafts.get(user_id)
            if not draft or not draft.booking_date:
                return
            draft.slot_time = slot
            draft.step = "name"
            self.api.edit_message_text(
                chat_id,
                message_id,
                f"Выбрано время: <b>{draft.booking_date} в {slot}</b>\n\n<b>Шаг 5 из 5.</b> Напишите ваше имя (или /cancel для отмены):",
            )

    def _finalize_booking(self, chat_id: int, user_id: int, username: str, draft: DraftBooking, phone: str) -> None:
        svc = self.cfg.get_service(draft.service_id)
        mst = self.cfg.get_master(draft.master_id)
        if not svc or not mst:
            self._drafts.pop(user_id, None)
            self.api.send_message(chat_id, "Сессия записи устарела, начните заново.", reply_markup=self._main_menu_kb())
            return

        try:
            rec = self.storage.create_booking(
                user_id=user_id,
                username=username,
                client_name=draft.client_name,
                client_phone=phone,
                service_id=svc.id,
                service_name=svc.name,
                price_rub=svc.price_rub,
                master_id=mst.id,
                master_name=mst.name,
                booking_date=draft.booking_date,
                slot_time=draft.slot_time,
            )
        except SlotAlreadyTakenError:
            draft.step = "slot"
            self.api.send_message(
                chat_id,
                "К сожалению, этот слот только что заняли. Выберите другое время через меню.",
                reply_markup=self._main_menu_kb(),
            )
            return

        self._drafts.pop(user_id, None)
        self.api.send_message(
            chat_id,
            f"\u2705 <b>Запись #{rec.id} подтверждена!</b>\n\n"
            f"• Услуга: {html.escape(rec.service_name)} ({rec.price_rub} руб.)\n"
            f"• Мастер: {html.escape(rec.master_name)}\n"
            f"• Дата и время: <b>{rec.booking_date} в {rec.slot_time}</b>\n"
            f"• Адрес: {html.escape(self.cfg.address)}\n\n"
            f"Отменить запись можно в разделе «Мои записи».",
            reply_markup=self._main_menu_kb(),
        )
        self._notify_admin(
            f"\U0001f514 <b>Новая запись #{rec.id}</b>\n"
            f"• Клиент: {html.escape(rec.client_name)} ({html.escape(rec.client_phone)})\n"
            f"• Услуга: {html.escape(rec.service_name)} — {rec.price_rub} руб.\n"
            f"• Мастер: {html.escape(rec.master_name)}\n"
            f"• Слот: <b>{rec.booking_date} в {rec.slot_time}</b>"
        )

    def _show_user_bookings(self, chat_id: int, message_id: int, user_id: int) -> None:
        items = self.storage.list_user_bookings(user_id, only_active=True)
        if not items:
            kb = {"inline_keyboard": [[{"text": "\U0001f4c5 Записаться", "callback_data": "book:start"}], [{"text": "\u2b05 Назад", "callback_data": "menu:home"}]]}
            self.api.edit_message_text(chat_id, message_id, "У вас пока нет активных записей.", reply_markup=kb)
            return
        lines = ["<b>Ваши активные записи:</b>\n"]
        rows = []
        for r in items:
            lines.append(f"#{r.id} • <b>{r.booking_date} {r.slot_time}</b> — {html.escape(r.service_name)} ({html.escape(r.master_name)})")
            rows.append([{"text": f"\u274c Отменить #{r.id} ({r.booking_date} {r.slot_time})", "callback_data": f"my:cancel:{r.id}"}])
        rows.append([{"text": "\u2b05 Главное меню", "callback_data": "menu:home"}])
        self.api.edit_message_text(chat_id, message_id, "\n".join(lines), reply_markup={"inline_keyboard": rows})

    def _notify_admin(self, text: str) -> None:
        if self.admin_chat_id is None:
            return
        try:
            self.api.send_message(self.admin_chat_id, text)
        except Exception:
            pass

    def _handle_admin_command(self, chat_id: int, user_id: int, text: str) -> None:
        if not self._is_admin(user_id):
            self.api.send_message(chat_id, "Команда доступна только администратору бизнеса.")
            return
        cmd = text.split()[0].lower()
        if cmd == "/admin":
            self.api.send_message(
                chat_id,
                "<b>Панель администратора</b>\n"
                "/today — записи на сегодня\n"
                "/tomorrow — записи на завтра\n"
                "/stats — статистика и выручка\n"
                "/export — выгрузка всех записей в CSV (Excel)",
            )
        elif cmd in ("/today", "/tomorrow"):
            target = date.today() + (timedelta(days=1) if cmd == "/tomorrow" else timedelta(days=0))
            iso = target.isoformat()
            recs = self.storage.list_bookings_by_date(iso)
            if not recs:
                self.api.send_message(chat_id, f"На <b>{iso}</b> активных записей нет.")
                return
            lines = [f"<b>Записи на {iso} ({len(recs)}):</b>\n"]
            for r in recs:
                lines.append(
                    f"• <b>{r.slot_time}</b> | {html.escape(r.master_name)} | {html.escape(r.service_name)} ({r.price_rub} руб.)\n"
                    f"  Клиент: {html.escape(r.client_name)}, {html.escape(r.client_phone)}"
                )
            self.api.send_message(chat_id, "\n".join(lines))
        elif cmd == "/stats":
            st = self.storage.get_stats()
            self.api.send_message(
                chat_id,
                f"<b>Статистика записей:</b>\n"
                f"• Всего создано: {st['total']}\n"
                f"• Подтверждённых: {st['confirmed']}\n"
                f"• Отменённых: {st['cancelled']}\n"
                f"• Ожидаемая выручка: <b>{st['revenue_rub']} руб.</b>",
            )
        elif cmd == "/export":
            csv_bytes = self.storage.export_csv_bytes()
            fname = f"bookings_{date.today().isoformat()}.csv"
            self.api.send_document(chat_id, fname, csv_bytes, caption="Выгрузка всех записей (открывается в Excel).")
