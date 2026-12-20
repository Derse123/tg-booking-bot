import argparse
import os
import time
from pathlib import Path

from booking_bot.config import load_business_config
from booking_bot.handler import BookingBotHandler
from booking_bot.storage import BookingStorage
from booking_bot.telegram_api import TelegramApiError, TelegramBotApi


def load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Run zero-dependency Telegram Booking Bot")
    parser.add_argument("--config", default="business_config.json", help="Path to business JSON config")
    parser.add_argument("--db", default="data/bookings.db", help="Path to SQLite database file")
    args = parser.parse_args()

    base_dir = Path(__file__).resolve().parent
    load_dotenv(base_dir / ".env")

    token = os.environ.get("BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("Set BOT_TOKEN in .env or environment variables (get it from @BotFather).")

    admin_raw = os.environ.get("ADMIN_CHAT_ID", "").strip()
    admin_chat_id = int(admin_raw) if admin_raw.lstrip("-").isdigit() else None

    cfg = load_business_config(args.config)
    storage = BookingStorage(args.db)
    api = TelegramBotApi(token)
    handler = BookingBotHandler(cfg, storage, api, admin_chat_id=admin_chat_id)

    me = api.call("getMe")
    print(f"Bot @{me.get('username')} started for '{cfg.business_name}' (admin_chat_id={admin_chat_id}). Press Ctrl+C to stop.")

    offset: int | None = None
    while True:
        try:
            updates = api.get_updates(offset=offset, timeout_s=25)
            for upd in updates:
                offset = int(upd["update_id"]) + 1
                try:
                    handler.handle_update(upd)
                except Exception as exc:
                    print(f"[handler error] update={upd.get('update_id')}: {exc}")
        except TelegramApiError as exc:
            print(f"[telegram api error] {exc} (retrying in 3s)")
            time.sleep(3)
        except KeyboardInterrupt:
            print("\nBot stopped cleanly.")
            break


if __name__ == "__main__":
    main()
