from dataclasses import dataclass
from datetime import date
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db import repositories as repo
from app.db.models import Order
from app.domain.pricing import Tariff, estimate_price, total_area_cm2
from app.domain.statuses import Status, can_transition


@dataclass(frozen=True)
class Draft:
    draft_id: UUID
    telegram_id: int
    lang: str
    name: str
    phone: str
    address: str
    pickup_date: date
    pickup_slot: str
    carpets: list[tuple[int, int, str]]


class OrderService:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]):
        self._sessions = sessions

    async def submit(self, draft: Draft, tariff: Tariff) -> tuple[Order, bool]:
        """Идемпотентно: повторный вызов с тем же draft_id вернёт уже созданную заявку."""
        area = total_area_cm2(draft.carpets)
        values = {
            "draft_id": draft.draft_id,
            "telegram_id": draft.telegram_id,
            "lang": draft.lang,
            "name": draft.name,
            "phone": draft.phone,
            "address": draft.address,
            "pickup_date": draft.pickup_date,
            "pickup_slot": draft.pickup_slot,
            "area_cm2": area,
            "tariff_id": tariff.id,
            "estimated_price": estimate_price(draft.carpets, tariff),
            "status": Status.NEW,
        }
        async with self._sessions.begin() as s:
            order_id = await repo.insert_order(s, values, draft.carpets)
            await s.flush()
            if order_id is None:
                return await repo.get_by_draft(s, draft.draft_id), False
            return await repo.get_order(s, order_id), True

    async def get(self, order_id: int) -> Order | None:
        async with self._sessions() as s:
            return await repo.get_order(s, order_id)

    async def find_by_draft(self, draft_id: UUID) -> Order | None:
        async with self._sessions() as s:
            return await repo.get_by_draft(s, draft_id)

    async def new_orders(self, limit: int = 10) -> list[Order]:
        async with self._sessions() as s:
            return await repo.list_by_status(s, Status.NEW, limit)

    async def search(self, query: str, limit: int = 10) -> list[Order]:
        async with self._sessions() as s:
            return await repo.search_orders(s, query, limit)

    async def change_status(
        self, order_id: int, expected: Status, new: Status, actor_id: int
    ) -> tuple[bool, Order | None]:
        async with self._sessions.begin() as s:
            ok = can_transition(expected, new) and await repo.change_status(
                s, order_id, expected, new, actor_id
            )
            return ok, await repo.get_order(s, order_id)

    async def set_price(self, order_id: int, price: int) -> tuple[bool, Order | None]:
        async with self._sessions.begin() as s:
            ok = await repo.set_final_price(s, order_id, price)
            return ok, await repo.get_order(s, order_id)
