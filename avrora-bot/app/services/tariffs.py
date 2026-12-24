import logging

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db import repositories as repo
from app.db.models import TariffRow
from app.domain.pricing import CATEGORIES, Tariff

log = logging.getLogger(__name__)
FIELDS = ("threshold_cm2", "min_price", "big_threshold_cm2", "big_rate")


def _to_domain(row: TariffRow) -> Tariff:
    return Tariff(
        row.id,
        row.threshold_cm2,
        row.min_price,
        row.rates,
        row.big_threshold_cm2,
        row.big_rate,
    )


class TariffService:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]):
        self._sessions = sessions

    async def current(self) -> Tariff:
        async with self._sessions() as s:
            return _to_domain(await repo.current_tariff(s))

    async def current_or_none(self) -> Tariff | None:
        """Для предварительного показа: при сбое БД заказ можно продолжать."""
        try:
            return await self.current()
        except Exception:
            log.exception("Tariff is unavailable")
            return None

    async def change(self, field: str, value: int, actor_id: int) -> Tariff:
        """field — одно из FIELDS или «rate:<вариант>»."""
        kind = field.removeprefix("rate:")
        if field not in FIELDS and not (field.startswith("rate:") and kind in CATEGORIES):
            raise ValueError(field)
        async with self._sessions.begin() as s:
            old = await repo.current_tariff(s)
            values = {name: getattr(old, name) for name in FIELDS}
            values["rates"] = dict(old.rates)
            if field.startswith("rate:"):
                values["rates"][kind] = value
            else:
                values[field] = value
            row = TariffRow(**values, created_by=actor_id)
            s.add(row)
            await s.flush()
            return _to_domain(row)
