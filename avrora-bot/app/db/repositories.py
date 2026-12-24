from datetime import datetime
from uuid import UUID

from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Carpet, Client, Order, StatusLog, TariffRow


async def get_lang(s: AsyncSession, telegram_id: int) -> str | None:
    return await s.scalar(select(Client.lang).where(Client.telegram_id == telegram_id))


async def set_lang(s: AsyncSession, telegram_id: int, lang: str) -> None:
    stmt = insert(Client).values(telegram_id=telegram_id, lang=lang)
    await s.execute(
        stmt.on_conflict_do_update(index_elements=[Client.telegram_id], set_={"lang": lang})
    )


async def current_tariff(s: AsyncSession) -> TariffRow:
    return (await s.scalars(select(TariffRow).order_by(TariffRow.id.desc()).limit(1))).one()


async def insert_order(
    s: AsyncSession, values: dict, carpets: list[tuple[int, int, str]]
) -> int | None:
    """Возвращает id новой заявки или None, если черновик уже сохранён."""
    stmt = (
        insert(Order)
        .values(**values)
        .on_conflict_do_nothing(index_elements=[Order.draft_id])
        .returning(Order.id)
    )
    order_id = await s.scalar(stmt)
    if order_id is None:
        return None
    s.add_all(
        Carpet(order_id=order_id, position=i, length_cm=length, width_cm=width, category=category)
        for i, (length, width, category) in enumerate(carpets, 1)
    )
    s.add(StatusLog(order_id=order_id, actor_id=values["telegram_id"], new_status="new"))
    return order_id


async def get_order(s: AsyncSession, order_id: int) -> Order | None:
    return await s.get(Order, order_id, populate_existing=True)


async def get_by_draft(s: AsyncSession, draft_id: UUID) -> Order | None:
    return await s.scalar(select(Order).where(Order.draft_id == draft_id))


async def list_by_status(s: AsyncSession, status: str, limit: int) -> list[Order]:
    stmt = select(Order).where(Order.status == status).order_by(Order.id).limit(limit)
    return list(await s.scalars(stmt))


async def search_orders(s: AsyncSession, query: str, limit: int) -> list[Order]:
    query = query.strip().lstrip("№#").strip()
    digits = "".join(c for c in query if c.isdigit())
    conditions = []
    if query and all(c.isdigit() or c in "+ -()" for c in query):
        if digits and len(digits) <= 9:
            conditions.append(Order.id == int(digits))
        if len(digits) >= 4:
            conditions.append(Order.phone.contains(digits, autoescape=True))
    elif len(query) >= 2:
        conditions.append(func.lower(Order.name).contains(query.lower(), autoescape=True))
    if not conditions:
        return []
    stmt = select(Order).where(or_(*conditions)).order_by(Order.id.desc()).limit(limit)
    return list(await s.scalars(stmt))


async def change_status(
    s: AsyncSession, order_id: int, expected: str, new: str, actor_id: int
) -> bool:
    """Меняет статус, только если он всё ещё равен expected."""
    changed = await s.scalar(
        update(Order)
        .where(Order.id == order_id, Order.status == expected)
        .values(status=new)
        .returning(Order.id)
    )
    if changed is None:
        return False
    s.add(StatusLog(order_id=order_id, actor_id=actor_id, old_status=expected, new_status=new))
    return True


async def set_final_price(s: AsyncSession, order_id: int, price: int) -> bool:
    changed = await s.scalar(
        update(Order)
        .where(Order.id == order_id, Order.status.not_in(["delivered", "cancelled"]))
        .values(final_price=price)
        .returning(Order.id)
    )
    return changed is not None


async def lock_unnotified(s: AsyncSession, order_id: int) -> Order | None:
    stmt = (
        select(Order)
        .where(Order.id == order_id, Order.manager_notified_at.is_(None))
        .with_for_update(skip_locked=True)
    )
    return await s.scalar(stmt)


async def unnotified_ids(s: AsyncSession, limit: int = 20) -> list[int]:
    stmt = (
        select(Order.id).where(Order.manager_notified_at.is_(None)).order_by(Order.id).limit(limit)
    )
    return list(await s.scalars(stmt))


def mark_notified(order: Order, chat_id: int, message_id: int) -> None:
    order.manager_notified_at = datetime.now()
    order.manager_chat_id = chat_id
    order.manager_message_id = message_id
