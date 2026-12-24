from enum import StrEnum


class Status(StrEnum):
    NEW = "new"
    CONFIRMED = "confirmed"
    PICKED_UP = "picked_up"
    WASHING = "washing"
    READY = "ready"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


NEXT: dict[Status, Status] = {
    Status.NEW: Status.CONFIRMED,
    Status.CONFIRMED: Status.PICKED_UP,
    Status.PICKED_UP: Status.WASHING,
    Status.WASHING: Status.READY,
    Status.READY: Status.DELIVERED,
}
FINAL = frozenset({Status.DELIVERED, Status.CANCELLED})

TITLES = {
    Status.NEW: "🆕 Новая",
    Status.CONFIRMED: "✅ Подтверждена",
    Status.PICKED_UP: "🚚 Забрана",
    Status.WASHING: "🫧 В стирке",
    Status.READY: "📦 Готова",
    Status.DELIVERED: "🏁 Доставлена",
    Status.CANCELLED: "❌ Отменена",
}


def can_transition(old: Status, new: Status) -> bool:
    if old in FINAL:
        return False
    return new == Status.CANCELLED or NEXT.get(old) == new
