"""Тексты сообщений, собираемые из данных. Ввод клиента всегда экранируется."""

from datetime import date
from html import escape

from aiogram.types import InlineKeyboardMarkup

from app.bot.keyboards import inline
from app.db.models import Order
from app.domain.pricing import (
    Tariff,
    format_area,
    format_meters,
    format_sum,
    rate_for,
    total_area_cm2,
)
from app.domain.statuses import FINAL, NEXT, TITLES, Status
from app.texts import t


def carpet_lines(lang: str, carpets: list) -> list[str]:
    return [
        t(
            lang,
            "carpet_line",
            n=i,
            length=format_meters(length),
            width=format_meters(width),
            area=format_area(length * width),
        )
        for i, (length, width, *_) in enumerate(carpets, 1)
    ]


def carpet_details(lang: str, carpets: list, tariff: Tariff | None) -> list[str]:
    """Строки ковров с типом и ставкой."""
    result = []
    for line, (length, width, category) in zip(carpet_lines(lang, carpets), carpets, strict=True):
        detail = t(lang, f"kind_{category}")
        rate = rate_for(length * width, category, tariff) if tariff else None
        if rate is not None:
            detail += " · " + t(lang, "per_m2", rate=format_sum(rate))
        result.append(f"{line}\n    <i>{detail}</i>")
    return result


def price_text(lang: str, area: int, price: int | None, tariff: Tariff | None) -> str:
    if price is None:
        return t(lang, "price_unknown")
    text = t(lang, "price", price=format_sum(price))
    if tariff and area <= tariff.threshold_cm2:
        note = t(lang, "price_minimum", threshold=format_area(tariff.threshold_cm2))
        text += f"\n<i>{note}</i>"
    return text


def carpet_summary(lang: str, carpets: list, price: int | None, tariff: Tariff | None) -> str:
    area = total_area_cm2(carpets)
    return "\n".join(
        [
            t(lang, "carpets_title"),
            *carpet_details(lang, carpets, tariff),
            "",
            t(lang, "total_area", area=format_area(area)),
            price_text(lang, area, price, tariff),
        ]
    )


def pickup_text(lang: str, day: date, slot: str) -> str:
    return f"{day:%d.%m.%Y}, {t(lang, 'slot_' + slot).lower()}"


def review(lang: str, data: dict, price: int | None, tariff: Tariff | None) -> str:
    pickup = pickup_text(lang, date.fromisoformat(data["pickup_date"]), data["slot"])
    return "\n".join(
        [
            t(lang, "review_title"),
            "",
            f"{t(lang, 'l_name')}: {escape(data['name'])}",
            f"{t(lang, 'l_phone')}: {escape(data['phone'])}",
            f"{t(lang, 'l_address')}: {escape(data['address'])}",
            f"{t(lang, 'l_pickup')}: {pickup}",
            "",
            carpet_summary(lang, data["carpets"], price, tariff),
        ]
    )


def order_price_line(lang: str, order: Order) -> str:
    price = order.final_price if order.final_price is not None else order.estimated_price
    if price is None:
        return t(lang, "price_unknown")
    return t(lang, "price", price=format_sum(price))


def card(order: Order) -> str:
    """Карточка для сотрудников (на русском)."""
    if order.final_price is not None:
        price = f"💰 Цена (назначена менеджером): <b>{format_sum(order.final_price)} сум</b>"
    elif order.estimated_price is not None:
        price = f"💰 Предварительно: <b>{format_sum(order.estimated_price)} сум</b>"
    else:
        price = "💰 Цена: <b>⚠️ требует уточнения</b>"
    carpets = carpet_details(
        "ru",
        [(c.length_cm, c.width_cm, c.category) for c in order.carpets],
        order.tariff,
    )
    return "\n".join(
        [
            f"<b>Заявка №{order.id}</b> — {TITLES[Status(order.status)]}",
            "",
            f"👤 {escape(order.name)}",
            f"📱 {escape(order.phone)}",
            f"📍 {escape(order.address)}",
            f"🗓 Забрать: {pickup_text('ru', order.pickup_date, order.pickup_slot)}",
            f"🌐 Язык клиента: {'русский' if order.lang == 'ru' else 'узбекский'}",
            "",
            *carpets,
            f"Общая площадь: <b>{format_area(order.area_cm2)} м²</b>",
            price,
        ]
    )


def card_keyboard(order: Order) -> InlineKeyboardMarkup | None:
    status = Status(order.status)
    if status in FINAL:
        return None
    following = NEXT[status]
    label = "✅ Подтвердить" if status == Status.NEW else f"➡️ {TITLES[following]}"
    return inline(
        [(label, f"o:st:{order.id}:{status}:{following}")],
        [("💰 Указать цену", f"o:price:{order.id}"), ("❌ Отменить", f"o:ask:{order.id}:{status}")],
    )
