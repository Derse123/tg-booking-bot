import csv
import io
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


class SlotAlreadyTakenError(Exception):
    """Raised when two users attempt to book the exact same master/date/time slot."""


@dataclass(frozen=True)
class BookingRecord:
    id: int
    user_id: int
    username: str
    client_name: str
    client_phone: str
    service_id: str
    service_name: str
    price_rub: int
    master_id: str
    master_name: str
    booking_date: str
    slot_time: str
    status: str
    created_at: str


class BookingStorage:
    """Thread-safe SQLite storage with database-level double-booking protection."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS bookings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    username TEXT NOT NULL DEFAULT '',
                    client_name TEXT NOT NULL,
                    client_phone TEXT NOT NULL,
                    service_id TEXT NOT NULL,
                    service_name TEXT NOT NULL,
                    price_rub INTEGER NOT NULL,
                    master_id TEXT NOT NULL,
                    master_name TEXT NOT NULL,
                    booking_date TEXT NOT NULL,
                    slot_time TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'confirmed',
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_active_slot
                ON bookings(master_id, booking_date, slot_time)
                WHERE status = 'confirmed'
                """
            )

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> BookingRecord:
        return BookingRecord(
            id=int(row["id"]),
            user_id=int(row["user_id"]),
            username=str(row["username"]),
            client_name=str(row["client_name"]),
            client_phone=str(row["client_phone"]),
            service_id=str(row["service_id"]),
            service_name=str(row["service_name"]),
            price_rub=int(row["price_rub"]),
            master_id=str(row["master_id"]),
            master_name=str(row["master_name"]),
            booking_date=str(row["booking_date"]),
            slot_time=str(row["slot_time"]),
            status=str(row["status"]),
            created_at=str(row["created_at"]),
        )

    def get_taken_slots(self, master_id: str, booking_date: str) -> set[str]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT slot_time FROM bookings
                WHERE master_id = ? AND booking_date = ? AND status = 'confirmed'
                """,
                (master_id, booking_date),
            ).fetchall()
            return {str(r["slot_time"]) for r in rows}

    def create_booking(
        self,
        *,
        user_id: int,
        username: str,
        client_name: str,
        client_phone: str,
        service_id: str,
        service_name: str,
        price_rub: int,
        master_id: str,
        master_name: str,
        booking_date: str,
        slot_time: str,
    ) -> BookingRecord:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            with self._connect() as conn:
                cur = conn.execute(
                    """
                    INSERT INTO bookings (
                        user_id, username, client_name, client_phone,
                        service_id, service_name, price_rub,
                        master_id, master_name, booking_date, slot_time,
                        status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'confirmed', ?)
                    """,
                    (
                        user_id,
                        username or "",
                        client_name.strip(),
                        client_phone.strip(),
                        service_id,
                        service_name,
                        price_rub,
                        master_id,
                        master_name,
                        booking_date,
                        slot_time,
                        now,
                    ),
                )
                booking_id = int(cur.lastrowid)
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
                return self._row_to_record(row)
        except sqlite3.IntegrityError as exc:
            raise SlotAlreadyTakenError(f"Slot {booking_date} {slot_time} for {master_id} is already booked.") from exc

    def list_user_bookings(self, user_id: int, only_active: bool = True) -> list[BookingRecord]:
        sql = "SELECT * FROM bookings WHERE user_id = ?"
        if only_active:
            sql += " AND status = 'confirmed'"
        sql += " ORDER BY booking_date ASC, slot_time ASC"
        with self._connect() as conn:
            rows = conn.execute(sql, (user_id,)).fetchall()
            return [self._row_to_record(r) for r in rows]

    def cancel_booking(self, booking_id: int, user_id: int | None = None) -> BookingRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
            if not row:
                return None
            if user_id is not None and int(row["user_id"]) != user_id:
                return None
            if str(row["status"]) != "confirmed":
                return None
            conn.execute("UPDATE bookings SET status = 'cancelled' WHERE id = ?", (booking_id,))
            updated = conn.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
            return self._row_to_record(updated)

    def list_bookings_by_date(self, booking_date: str) -> list[BookingRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM bookings
                WHERE booking_date = ? AND status = 'confirmed'
                ORDER BY slot_time ASC, master_name ASC
                """,
                (booking_date,),
            ).fetchall()
            return [self._row_to_record(r) for r in rows]

    def get_stats(self) -> dict[str, int]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN status = 'confirmed' THEN 1 ELSE 0 END) AS confirmed,
                    SUM(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END) AS cancelled,
                    COALESCE(SUM(CASE WHEN status = 'confirmed' THEN price_rub ELSE 0 END), 0) AS revenue_rub
                FROM bookings
                """
            ).fetchone()
            return {
                "total": int(row["total"] or 0),
                "confirmed": int(row["confirmed"] or 0),
                "cancelled": int(row["cancelled"] or 0),
                "revenue_rub": int(row["revenue_rub"] or 0),
            }

    def export_csv_bytes(self) -> bytes:
        """Export all bookings as UTF-8-SIG semicolon-delimited CSV ready for Russian Microsoft Excel."""
        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=";", lineterminator="\r\n")
        writer.writerow(
            [
                "ID",
                "Дата",
                "Время",
                "Статус",
                "Услуга",
                "Цена (RUB)",
                "Мастер",
                "Имя клиента",
                "Телефон",
                "Telegram",
                "Создана",
            ]
        )
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM bookings ORDER BY booking_date DESC, slot_time DESC").fetchall()
            for r in rows:
                writer.writerow(
                    [
                        r["id"],
                        r["booking_date"],
                        r["slot_time"],
                        r["status"],
                        r["service_name"],
                        r["price_rub"],
                        r["master_name"],
                        r["client_name"],
                        r["client_phone"],
                        f"@{r['username']}" if r["username"] else str(r["user_id"]),
                        r["created_at"],
                    ]
                )
        return buf.getvalue().encode("utf-8-sig")
