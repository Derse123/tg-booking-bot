import tempfile
import unittest
from datetime import date
from pathlib import Path

from booking_bot.config import load_business_config
from booking_bot.handler import BookingBotHandler
from booking_bot.storage import BookingStorage, SlotAlreadyTakenError

REPO_ROOT = Path(__file__).resolve().parent.parent


class FakeTelegramApi:
    """In-memory Telegram Bot API double for deterministic E2E handler testing."""

    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.edited: list[dict] = []
        self.documents: list[dict] = []
        self.answered_callbacks: list[str] = []

    def send_message(self, chat_id: int, text: str, reply_markup=None, parse_mode: str = "HTML"):
        self.sent.append({"chat_id": chat_id, "text": text, "reply_markup": reply_markup})
        return {"message_id": len(self.sent)}

    def edit_message_text(self, chat_id: int, message_id: int, text: str, reply_markup=None, parse_mode: str = "HTML"):
        self.edited.append({"chat_id": chat_id, "message_id": message_id, "text": text, "reply_markup": reply_markup})
        return True

    def answer_callback_query(self, callback_query_id: str, text: str = ""):
        self.answered_callbacks.append(callback_query_id)
        return True

    def send_document(self, chat_id: int, filename: str, content: bytes, caption: str = ""):
        self.documents.append({"chat_id": chat_id, "filename": filename, "content": content, "caption": caption})
        return {"message_id": 999}


def _msg_update(chat_id: int, text: str, user_id: int | None = None, username: str = "client1") -> dict:
    uid = user_id if user_id is not None else chat_id
    return {
        "update_id": 1,
        "message": {
            "message_id": 10,
            "chat": {"id": chat_id},
            "from": {"id": uid, "username": username},
            "text": text,
        },
    }


def _cb_update(chat_id: int, data: str, user_id: int | None = None) -> dict:
    uid = user_id if user_id is not None else chat_id
    return {
        "update_id": 2,
        "callback_query": {
            "id": f"cb_{data}",
            "from": {"id": uid, "username": "client1"},
            "message": {"message_id": 10, "chat": {"id": chat_id}},
            "data": data,
        },
    }


class TestBookingBot(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test_bookings.db"
        self.cfg = load_business_config(REPO_ROOT / "business_config.json")
        self.storage = BookingStorage(self.db_path)
        self.api = FakeTelegramApi()
        self.admin_id = 900001
        self.handler = BookingBotHandler(self.cfg, self.storage, self.api, admin_chat_id=self.admin_id)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_load_all_3_business_presets(self) -> None:
        paths = [
            REPO_ROOT / "business_config.json",
            REPO_ROOT / "presets" / "beauty_salon.json",
            REPO_ROOT / "presets" / "auto_service.json",
        ]
        for p in paths:
            cfg = load_business_config(p)
            self.assertGreaterEqual(len(cfg.services), 3)
            self.assertGreaterEqual(len(cfg.masters), 2)
            self.assertGreaterEqual(len(cfg.time_slots), 5)

    def test_double_booking_protection_sqlite(self) -> None:
        today = date.today().isoformat()
        rec = self.storage.create_booking(
            user_id=101,
            username="ivan",
            client_name="Иван",
            client_phone="+7 999 111-22-33",
            service_id="haircut",
            service_name="Мужская стрижка",
            price_rub=1200,
            master_id="alex",
            master_name="Алексей",
            booking_date=today,
            slot_time="12:00",
        )
        self.assertEqual(rec.status, "confirmed")
        with self.assertRaises(SlotAlreadyTakenError):
            self.storage.create_booking(
                user_id=202,
                username="petr",
                client_name="Пётр",
                client_phone="+7 999 444-55-66",
                service_id="beard",
                service_name="Моделирование бороды",
                price_rub=800,
                master_id="alex",
                master_name="Алексей",
                booking_date=today,
                slot_time="12:00",
            )
        # Cancelling frees the exact same slot for another client
        cancelled = self.storage.cancel_booking(rec.id, user_id=101)
        self.assertIsNotNone(cancelled)
        rec2 = self.storage.create_booking(
            user_id=202,
            username="petr",
            client_name="Пётр",
            client_phone="+7 999 444-55-66",
            service_id="beard",
            service_name="Моделирование бороды",
            price_rub=800,
            master_id="alex",
            master_name="Алексей",
            booking_date=today,
            slot_time="12:00",
        )
        self.assertEqual(rec2.client_name, "Пётр")

    def test_e2e_client_booking_and_admin_notification(self) -> None:
        uid = 5001
        today = date.today().isoformat()
        self.handler.handle_update(_msg_update(uid, "/start"))
        self.handler.handle_update(_cb_update(uid, "book:start"))
        self.handler.handle_update(_cb_update(uid, "book:svc:haircut"))
        self.handler.handle_update(_cb_update(uid, "book:mst:alex"))
        self.handler.handle_update(_cb_update(uid, f"book:dt:{today}"))
        self.handler.handle_update(_cb_update(uid, "book:tm:14:00"))
        self.handler.handle_update(_msg_update(uid, "Максим"))
        self.handler.handle_update(_msg_update(uid, "+7 (999) 555-44-33"))

        active = self.storage.list_user_bookings(uid)
        self.assertEqual(len(active), 1)
        self.assertEqual(active[0].slot_time, "14:00")
        self.assertIn("14:00", self.storage.get_taken_slots("alex", today))

        # Admin must have received notification
        admin_msgs = [m for m in self.api.sent if m["chat_id"] == self.admin_id]
        self.assertEqual(len(admin_msgs), 1)
        self.assertIn("Максим", admin_msgs[0]["text"])

    def test_client_cancel_frees_slot_and_notifies_admin(self) -> None:
        uid = 5002
        today = date.today().isoformat()
        rec = self.storage.create_booking(
            user_id=uid,
            username="anna",
            client_name="Анна",
            client_phone="+7 999 222-33-44",
            service_id="combo",
            service_name="Стрижка + борода",
            price_rub=1800,
            master_id="dmitry",
            master_name="Дмитрий",
            booking_date=today,
            slot_time="15:00",
        )
        self.handler.handle_update(_cb_update(uid, f"my:cancel:{rec.id}"))
        self.assertEqual(len(self.storage.list_user_bookings(uid)), 0)
        self.assertNotIn("15:00", self.storage.get_taken_slots("dmitry", today))
        admin_msgs = [m for m in self.api.sent if m["chat_id"] == self.admin_id]
        self.assertTrue(any("Отмена записи" in m["text"] for m in admin_msgs))

    def test_admin_commands_today_stats_export_and_acl(self) -> None:
        today = date.today().isoformat()
        self.storage.create_booking(
            user_id=10,
            username="u10",
            client_name="Олег",
            client_phone="+7 900 100-20-30",
            service_id="combo",
            service_name="Стрижка + борода",
            price_rub=1800,
            master_id="alex",
            master_name="Алексей",
            booking_date=today,
            slot_time="11:00",
        )
        # Non-admin denied
        self.handler.handle_update(_msg_update(10, "/export"))
        self.assertEqual(len(self.api.documents), 0)
        self.assertIn("только администратору", self.api.sent[-1]["text"])

        # Admin /today, /stats, /export
        self.handler.handle_update(_msg_update(self.admin_id, "/today"))
        self.assertIn("Олег", self.api.sent[-1]["text"])

        self.handler.handle_update(_msg_update(self.admin_id, "/stats"))
        self.assertIn("1800", self.api.sent[-1]["text"])

        self.handler.handle_update(_msg_update(self.admin_id, "/export"))
        self.assertEqual(len(self.api.documents), 1)
        doc = self.api.documents[0]
        self.assertTrue(doc["filename"].endswith(".csv"))
        # UTF-8 BOM for Russian Excel + semicolon delimiter
        self.assertTrue(doc["content"].startswith(b"\xef\xbb\xbf"))
        decoded = doc["content"].decode("utf-8-sig")
        self.assertIn("Олег", decoded)
        self.assertIn(";", decoded)

    def test_phone_and_name_validation(self) -> None:
        uid = 5003
        today = date.today().isoformat()
        self.handler.handle_update(_cb_update(uid, "book:start"))
        self.handler.handle_update(_cb_update(uid, "book:svc:haircut"))
        self.handler.handle_update(_cb_update(uid, "book:mst:alex"))
        self.handler.handle_update(_cb_update(uid, f"book:dt:{today}"))
        self.handler.handle_update(_cb_update(uid, "book:tm:16:00"))
        self.handler.handle_update(_msg_update(uid, "A"))  # too short
        self.assertIn("корректное имя", self.api.sent[-1]["text"])
        self.handler.handle_update(_msg_update(uid, "Кирилл"))
        self.handler.handle_update(_msg_update(uid, "abc"))  # invalid phone
        self.assertIn("неверно", self.api.sent[-1]["text"])
        self.assertEqual(len(self.storage.list_user_bookings(uid)), 0)

    def test_docs_index_html_integrity(self) -> None:
        html_path = REPO_ROOT / "docs" / "index.html"
        self.assertTrue(html_path.exists())
        txt = html_path.read_text(encoding="utf-8")
        self.assertIn("Derse123/tg-booking-bot", txt)
        self.assertIn("switchPreset('barbershop'", txt)
        self.assertIn("switchPreset('beauty'", txt)
        self.assertIn("switchPreset('auto'", txt)
        self.assertIn("downloadCsv()", txt)
        self.assertIn("</html>", txt)

    def test_ci_and_repo_files_present(self) -> None:
        for rel in (
            "README.md",
            "LICENSE",
            ".gitignore",
            ".env.example",
            ".github/workflows/ci.yml",
            "GITHUB_PROFILE_README.md",
            "AVITO_DRAFT.md",
        ):
            self.assertTrue((REPO_ROOT / rel).exists(), f"Missing {rel}")


if __name__ == "__main__":
    unittest.main()
