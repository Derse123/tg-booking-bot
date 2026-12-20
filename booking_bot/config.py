import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ServiceItem:
    id: str
    name: str
    price_rub: int
    duration_min: int


@dataclass(frozen=True)
class MasterItem:
    id: str
    name: str
    role: str


@dataclass(frozen=True)
class BusinessConfig:
    business_name: str
    tagline: str
    address: str
    phone: str
    work_hours: str
    days_ahead: int
    time_slots: tuple[str, ...]
    services: tuple[ServiceItem, ...]
    masters: tuple[MasterItem, ...]

    def get_service(self, service_id: str) -> ServiceItem | None:
        return next((s for s in self.services if s.id == service_id), None)

    def get_master(self, master_id: str) -> MasterItem | None:
        return next((m for m in self.masters if m.id == master_id), None)


def load_business_config(path: str | Path) -> BusinessConfig:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    services = tuple(
        ServiceItem(
            id=str(s["id"]),
            name=str(s["name"]),
            price_rub=int(s["price_rub"]),
            duration_min=int(s["duration_min"]),
        )
        for s in raw["services"]
    )
    masters = tuple(
        MasterItem(id=str(m["id"]), name=str(m["name"]), role=str(m["role"]))
        for m in raw["masters"]
    )
    slots = tuple(str(t) for t in raw["time_slots"])
    if not services or not masters or not slots:
        raise ValueError("Business config must define at least one service, master, and time slot.")
    return BusinessConfig(
        business_name=str(raw["business_name"]),
        tagline=str(raw.get("tagline", "")),
        address=str(raw.get("address", "")),
        phone=str(raw.get("phone", "")),
        work_hours=str(raw.get("work_hours", "")),
        days_ahead=max(1, min(30, int(raw.get("days_ahead", 7)))),
        time_slots=slots,
        services=services,
        masters=masters,
    )
