"""Полные сценарии через настоящий Dispatcher и PostgreSQL."""

import asyncio
import logging
import sys
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app.db.models import Order, StatusLog, TariffRow
from app.db.session import create_engine, create_sessionmaker
from app.logs import SafeFormatter
from tests.conftest import CLIENT, GROUP, MANAGER, NOW, OWNER, PRICE_LIST, STRANGER


async def start(w, lang="ru", user=CLIENT):
    await w.send(user, "/start")
    if any(b.startswith("lang:") for b in w.buttons(user)):
        await w.press(user, f"lang:{lang}")
    await w.press(user, "menu:order")


async def add(w, size, kind="synthetic", user=CLIENT):
    await w.send(user, size)
    await w.press(user, f"kind:{kind}")


async def fill(w, *carpets, kind="synthetic", user=CLIENT):
    """От первого ковра до сводки."""
    for i, size in enumerate(carpets):
        if i:
            await w.press(user, "c:add")
        await add(w, size, kind, user)
    await w.press(user, "c:next")
    await w.send(user, "Алишер")
    await w.send(user, "90 123 45 67")
    await w.send(user, "Юнусабад, 4 квартал, дом 1")
    await w.press(user, f"day:{(NOW.date() + timedelta(days=1)).isoformat()}")
    await w.press(user, "slot:morning")


async def orders(sessions):
    async with sessions() as s:
        return list(await s.scalars(select(Order).order_by(Order.id)))


async def set_rate(sessions, category, rate):
    async with sessions.begin() as s:
        values = dict(PRICE_LIST)
        values["rates"] = {**values["rates"], category: rate}
        s.add(TariffRow(**values))


async def test_full_order_several_carpets(world, sessions):
    await start(world)
    await fill(world, "2x3", "1,5 х 2")
    review = world.last(CLIENT)
    assert "9 м²" in review and "225 000 сум" in review and "+998901234567" in review

    await world.press(CLIENT, "r:confirm")

    (order,) = await orders(sessions)
    assert order.area_cm2 == 90_000 and order.estimated_price == 225_000
    assert [(c.length_cm, c.width_cm) for c in order.carpets] == [(200, 300), (150, 200)]
    assert order.pickup_date == date(2026, 3, 11) and order.pickup_slot == "morning"
    assert order.manager_notified_at is not None
    card = world.last(GROUP)
    for part in (
        "№1",
        "Алишер",
        "+998901234567",
        "Юнусабад",
        "2 × 3 м",
        "1,5 × 2 м",
        "9 м²",
        "225 000 сум",
        "11.03.2026",
    ):
        assert part in card, part
    assert "№1 принята" in world.last(CLIENT)


async def test_uzbek_order_and_language_is_remembered(world, sessions):
    await start(world, "uz")
    await fill(world, "2x3")
    assert "Buyurtmani tekshiring" in world.last(CLIENT)
    await world.press(CLIENT, "r:confirm")
    assert "qabul qilindi" in world.last(CLIENT)
    assert "узбекский" in world.last(GROUP)
    await world.send(CLIENT, "/start")
    assert "Assalomu alaykum" in world.last(CLIENT)


@pytest.mark.parametrize(
    "carpet, kind, area, price",
    [
        ("2x5", "premium", "10", "225 000"),
        ("3x5", "wool", "15", "225 000"),
        ("4x4", "wool", "16", "272 000"),
        ("5x5", "synthetic", "25", "450 000"),
    ],
)
async def test_prices_in_bot(world, carpet, kind, area, price):
    await start(world)
    await add(world, carpet, kind)
    assert f"{area} м²" in world.last(CLIENT) and f"{price} сум" in world.last(CLIENT)


async def test_unknown_kind_means_no_invented_price(world, sessions):
    await start(world)
    await fill(world, "4x5", kind="unknown")
    assert "уточнит менеджер" in world.last(CLIENT)
    assert "225 000" not in world.last(CLIENT)
    await world.press(CLIENT, "r:confirm")
    (order,) = await orders(sessions)
    assert order.estimated_price is None
    assert "требует уточнения" in world.last(GROUP)


async def test_kind_step(world):
    await start(world)
    await world.send(CLIENT, "4x4")
    assert "kind:premium" in world.buttons(CLIENT)
    await world.send(CLIENT, "шерсть")
    assert "кнопок" in world.last(CLIENT)
    await world.press(CLIENT, "nav:back")
    assert "Ковёр №1" in world.last(CLIENT)
    await add(world, "4x4", "wool")
    assert "Шерсть" in world.last(CLIENT) and "17 000 сум/м²" in world.last(CLIENT)


async def test_dimension_steps_and_bad_input(world):
    await start(world)
    for bad, fragment in [
        ("ковёр", "разобрать"),
        ("-2x3", "отрицательным"),
        ("0x3", "нулю"),
        ("2x40", "Слишком большой"),
    ]:
        await world.send(CLIENT, bad)
        assert fragment in world.last(CLIENT), bad
    await world.send(CLIENT, contact="998901234567")
    assert "текстом" in world.last(CLIENT)

    await world.send(CLIENT, "250x300")
    assert "2,5 × 3 м" in world.last(CLIENT)
    await world.press(CLIENT, "cm:yes")
    await world.press(CLIENT, "kind:synthetic")
    assert "7,5 м²" in world.last(CLIENT)

    await world.press(CLIENT, "c:add")
    await world.send(CLIENT, "2")
    assert "ширину" in world.last(CLIENT)
    await add(world, "2x3")
    assert "только ширину" in world.last(CLIENT)
    await add(world, "1,5")
    assert "10,5 м²" in world.last(CLIENT)

    await world.press(CLIENT, "c:next")
    await world.send(CLIENT, "1")
    assert "обращаться" in world.last(CLIENT)
    await world.send(CLIENT, "Алишер")
    await world.send(CLIENT, "12345")
    assert "распознать номер" in world.last(CLIENT)
    await world.send(CLIENT, contact="998901234567")
    await world.send(CLIENT, "ab")
    assert "подробнее" in world.last(CLIENT)
    await world.send(CLIENT, "Чиланзар, дом 5")
    await world.press(CLIENT, "day:other")
    await world.send(CLIENT, "01.01.2026")
    assert "уже прошла" in world.last(CLIENT)
    await world.send(CLIENT, "15.03")
    assert "15.03" in world.last(CLIENT)


async def test_remove_carpet(world):
    await start(world)
    await add(world, "2x3")
    await add(world, "3x3")  # следующий ковёр можно прислать без кнопки
    assert "15 м²" in world.last(CLIENT)
    await world.press(CLIENT, "c:remove")
    await world.press(CLIENT, "c:del:0")
    assert "Общая площадь: <b>9 м²</b>" in world.last(CLIENT)
    await world.press(CLIENT, "c:remove")
    await world.press(CLIENT, "c:del:0")
    assert "Ковёр №1" in world.last(CLIENT)


async def test_back_walks_through_every_step(world):
    await start(world)
    await fill(world, "2x3")
    for fragment in ("какое время", "Когда забрать", "адрес"):
        await world.press(CLIENT, "nav:back")
        assert fragment in world.last(CLIENT)
    await world.press(CLIENT, "nav:back")  # телефон
    assert "номер телефона" in world.last(CLIENT)
    await world.send(CLIENT, "⬅️ Назад")
    assert "Как вас зовут" in world.last(CLIENT)
    await world.press(CLIENT, "nav:back")
    assert "Ваши ковры" in world.last(CLIENT)
    await world.press(CLIENT, "nav:back")
    assert "Ковёр №2" in world.last(CLIENT)
    await world.press(CLIENT, "nav:back")
    assert "Ваши ковры" in world.last(CLIENT)


async def test_edit_every_field(world, sessions):
    await start(world)
    await fill(world, "2x3")

    async def edit(field):
        await world.press(CLIENT, "r:edit")
        await world.press(CLIENT, f"e:{field}")

    await edit("name")
    await world.send(CLIENT, "Дилноза <b>")
    assert "Дилноза &lt;b&gt;" in world.last(CLIENT)
    await edit("phone")
    await world.send(CLIENT, "+998 93 000 00 01")
    await edit("address")
    await world.send(CLIENT, "Мирабад, дом 7")
    await edit("pickup")
    await world.press(CLIENT, f"day:{NOW.date().isoformat()}")
    await world.press(CLIENT, "slot:afternoon")
    await edit("carpets")
    await world.press(CLIENT, "c:add")
    await add(world, "1x1")
    await world.press(CLIENT, "c:next")
    review = world.last(CLIENT)
    for part in ("+998930000001", "Мирабад", "10.03.2026", "7 м²", "Проверьте"):
        assert part in review, part
    await edit("name")
    await world.press(CLIENT, "nav:back")
    assert "Проверьте" in world.last(CLIENT)


async def test_cancel(world, sessions):
    await start(world)
    await add(world, "2x3")
    await world.press(CLIENT, "nav:cancel")
    await world.press(CLIENT, "x:no")
    assert "Ваши ковры" in world.last(CLIENT)
    await world.send(CLIENT, "/cancel")
    await world.press(CLIENT, "x:yes")
    assert "отменено" in world.last(CLIENT)
    assert await orders(sessions) == []


async def test_stale_buttons_do_nothing(world):
    await start(world)
    await add(world, "2x3")
    old, data = world.find(CLIENT, "c:add")
    await world.press(CLIENT, "c:next")
    count = len(world.texts(CLIENT))
    await world.feed(callback_query=world.callback(CLIENT, old, data))
    assert len(world.texts(CLIENT)) == count
    assert world.tg.alerts[-1] == "Эта кнопка уже неактуальна"


@pytest.mark.parametrize("concurrent", [False, True])
async def test_double_confirm_creates_one_order(world, sessions, concurrent):
    await start(world)
    await fill(world, "2x3")
    message, data = world.find(CLIENT, "r:confirm")
    presses = [world.feed(callback_query=world.callback(CLIENT, message, data)) for _ in range(2)]
    if concurrent:
        await asyncio.gather(*presses)
    else:
        for press in presses:
            await press
    assert len(await orders(sessions)) == 1
    assert len(world.texts(GROUP)) == 1
    assert "уже принята" in world.last(CLIENT)


async def test_same_draft_is_saved_once_by_database(world, sessions):
    """Даже без блокировки событий (два процесса) уникальный ключ не даст дубль."""
    import uuid

    from app.services.orders import Draft

    service = world.dp["orders"]
    tariff = await world.dp["tariffs"].current()
    draft = Draft(
        uuid.uuid4(),
        CLIENT,
        "ru",
        "A",
        "+998901234567",
        "addr 1",
        date(2026, 3, 11),
        "any",
        [(200, 300, "synthetic")],
    )
    results = await asyncio.gather(*(service.submit(draft, tariff) for _ in range(5)))
    assert sorted(created for _, created in results) == [False] * 4 + [True]
    assert len({order.id for order, _ in results}) == 1
    async with sessions() as s:
        assert await s.scalar(select(func.count()).select_from(StatusLog)) == 1


async def test_database_down_then_back(world, sessions, caplog):
    await start(world)
    await fill(world, "2x3")
    service, tariffs = world.dp["orders"], world.dp["tariffs"]
    dead_engine = create_engine("postgresql+asyncpg://avrora:avrora@localhost:1/avrora_test")
    service._sessions = tariffs._sessions = create_sessionmaker(dead_engine)

    caplog.set_level(logging.INFO)
    await world.press(CLIENT, "r:confirm")
    assert "не потерялись" in world.last(CLIENT) and "@avrora_test_manager" in world.last(CLIENT)
    log = "\n".join(SafeFormatter().format(r) for r in caplog.records)
    assert "Order was not saved" in log
    for private in ("+998901234567", "Юнусабад", "Алишер"):
        assert private not in log

    service._sessions = tariffs._sessions = sessions
    await world.press(CLIENT, "r:confirm")
    assert "№1 принята" in world.last(CLIENT)
    await dead_engine.dispose()


async def test_price_change_before_confirm_is_shown_first(world, sessions):
    await start(world)
    await fill(world, "4x5")
    assert "300 000" in world.last(CLIENT)
    await set_rate(sessions, "synthetic", 20_000)
    await world.press(CLIENT, "r:confirm")
    assert "Стоимость обновилась" in world.texts(CLIENT)[-2]
    assert "400 000" in world.last(CLIENT)
    assert await orders(sessions) == []
    await world.press(CLIENT, "r:confirm")
    assert (await orders(sessions))[0].estimated_price == 400_000


async def test_expired_pickup_time_is_asked_again(world, sessions, clock):
    await start(world)
    await fill(world, "2x3")
    clock["now"] = NOW + timedelta(days=3)
    await world.press(CLIENT, "r:confirm")
    assert "уже прошло" in world.texts(CLIENT)[-2]
    assert await orders(sessions) == []


async def test_today_morning_hidden_after_noon_and_cutoff(world, clock, settings):
    clock["now"] = NOW.replace(hour=13)
    await start(world)
    await add(world, "2x3")
    await world.press(CLIENT, "c:next")
    await world.press(CLIENT, "name:tg")
    await world.send(CLIENT, "90 123 45 67")
    await world.send(CLIENT, "Чиланзар, дом 5")
    await world.press(CLIENT, f"day:{NOW.date().isoformat()}")
    assert "slot:morning" not in world.buttons(CLIENT)
    settings.same_day_cutoff_hour = 12
    await world.press(CLIENT, "nav:back")
    assert f"day:{NOW.date().isoformat()}" not in world.buttons(CLIENT)


async def test_card_delivery_is_retried(world, sessions):
    world.tg.broken_chats.add(GROUP)
    await start(world)
    await fill(world, "2x3")
    await world.press(CLIENT, "r:confirm")
    assert "принята" in world.last(CLIENT)
    assert (await orders(sessions))[0].manager_notified_at is None

    world.tg.broken_chats.clear()
    notifier = world.dp["notifier"]
    await asyncio.gather(notifier.flush_pending(), notifier.flush_pending())
    assert len(world.texts(GROUP)) == 1
    assert (await orders(sessions))[0].manager_notified_at is not None


async def make_order(world, carpet="2x3"):
    await start(world)
    await fill(world, carpet)
    await world.press(CLIENT, "r:confirm")


async def test_manager_statuses_price_and_notifications(world, sessions):
    await make_order(world, "4x5")
    await world.press(MANAGER, "o:price:1", chat_id=GROUP)
    await world.send(MANAGER, "дорого", chat_id=GROUP)
    assert "Введите сумму" in world.last(GROUP)
    await world.send(MANAGER, "350 000", chat_id=GROUP)
    assert (await orders(sessions))[0].final_price == 350_000

    old_card, confirm = world.find(GROUP, "o:st:1:new:confirmed")
    await world.feed(callback_query=world.callback(MANAGER, old_card, confirm))
    assert "подтверждён" in world.last(CLIENT) and "350 000" in world.last(CLIENT)

    # Второй менеджер нажимает устаревшую кнопку.
    await world.feed(callback_query=world.callback(OWNER, old_card, confirm))
    assert "уже изменён" in world.tg.alerts[-1]

    for step in ("confirmed:picked_up", "picked_up:washing"):
        await world.press(MANAGER, f"o:st:1:{step}", chat_id=GROUP)
    await world.press(MANAGER, "o:ask:1", chat_id=GROUP)
    await world.press(MANAGER, "o:keep:1", chat_id=GROUP)
    await world.press(MANAGER, "o:ask:1", chat_id=GROUP)
    await world.press(MANAGER, "o:st:1:washing:cancelled", chat_id=GROUP)
    assert (await orders(sessions))[0].status == "cancelled"
    assert "отменена" in world.last(CLIENT)
    async with sessions() as s:
        log = list(await s.scalars(select(StatusLog.new_status).order_by(StatusLog.id)))
    assert log == ["new", "confirmed", "picked_up", "washing", "cancelled"]


async def test_button_pressed_while_bot_was_down(world, sessions):
    """Telegram уже не принимает ответ на нажатие, но само действие выполняется целиком."""
    await start(world)
    await fill(world, "2x3")
    world.tg.callbacks_expired = True
    await world.press(CLIENT, "r:confirm")
    assert "№1 принята" in world.last(CLIENT)

    await world.press(MANAGER, "o:st:1:new:confirmed", chat_id=GROUP)
    assert (await orders(sessions))[0].status == "confirmed"
    assert "подтверждён" in world.last(CLIENT)
    world.find(GROUP, "o:st:1:confirmed:picked_up")  # карточка обновилась


async def test_stranger_has_no_access(world, sessions):
    await make_order(world)
    card, data = world.find(GROUP, "o:st:")
    await world.feed(callback_query=world.callback(STRANGER, card, data))
    assert world.tg.alerts[-1] == "Нет доступа"
    assert (await orders(sessions))[0].status == "new"

    for command in ("/admin", "/find 1", "/tariff"):
        await world.send(STRANGER, command)
        assert "Алишер" not in "".join(world.texts(STRANGER))
        assert "Тарифы" not in "".join(world.texts(STRANGER))

    # Менеджер не может менять тарифы.
    await world.send(MANAGER, "/admin")
    assert "t:show" not in world.buttons(MANAGER)
    message, _ = world.find(MANAGER, "a:new")
    await world.feed(callback_query=world.callback(MANAGER, message, "t:edit:rate:wool"))
    assert world.tg.alerts[-1] == "Нет доступа"


async def test_search(world):
    await make_order(world)
    await world.send(MANAGER, "/admin")
    await world.press(MANAGER, "a:new")
    assert world.buttons(MANAGER) == ["o:open:1"]
    for query in ("1", "4567", "+998 90 123-45-67", "алиш"):
        await world.send(MANAGER, f"/find {query}")
        assert "Найдено: 1" in world.last(MANAGER), query
    for query in ("999", "%%", "__"):
        await world.send(MANAGER, f"/find {query}")
        assert "Ничего не найдено" in world.last(MANAGER), query
    await world.press(MANAGER, "a:find")
    await world.send(MANAGER, "Алишер")
    await world.press(MANAGER, "o:open:1")
    assert "Заявка №1" in world.last(MANAGER)


async def test_owner_sets_tariff(world):
    await world.send(OWNER, "/tariff")
    assert "Premium-стирка: <b>25 000</b>" in world.last(OWNER)
    await world.press(OWNER, "t:edit:rate:wool")
    await world.send(OWNER, "abc")
    assert "Не получилось" in world.last(OWNER)
    await world.send(OWNER, "14 000")
    await world.press(OWNER, "t:save")
    card = list(world.tg.messages[OWNER].values())
    assert any("14 000" in m.text and "⚠️" in m.text for m in card)
    tariff = await world.dp["tariffs"].current()
    assert tariff.rates["wool"] == 14_000 and tariff.rates["premium"] == 25_000

    for field, text, expected in [("big_rate", "19 000", 19_000), ("min_price", "240000", 240_000)]:
        await world.send(OWNER, "/tariff")
        await world.press(OWNER, f"t:edit:{field}")
        await world.send(OWNER, text)
        await world.press(OWNER, "t:save")
        assert getattr(await world.dp["tariffs"].current(), field) == expected

    await world.send(OWNER, "/tariff")
    await world.press(OWNER, "t:edit:threshold_cm2")
    await world.send(OWNER, "nan")
    assert "Не получилось" in world.last(OWNER)
    await world.send(OWNER, "12,5")
    await world.press(OWNER, "t:no")
    assert (await world.dp["tariffs"].current()).threshold_cm2 == 150_000


def test_log_hides_token_and_exception_text():
    try:
        raise ValueError("secret " + "+998" + "901234567")
    except ValueError:
        args = ("A" * 35,)
        record = logging.LogRecord(
            "x", logging.ERROR, __file__, 1, "url bot123456789:%s failed", args, sys.exc_info()
        )
    output = SafeFormatter().format(record)
    assert "+998901234567" not in output
    assert "A" * 35 not in output and output.endswith("ValueError")


async def test_unexpected_error_is_explained(world):
    dead_engine = create_engine("postgresql+asyncpg://avrora:avrora@localhost:1/avrora_test")
    world.dp["orders"]._sessions = create_sessionmaker(dead_engine)
    await world.send(MANAGER, "/find 1")
    assert "Что-то пошло не так" in world.last(MANAGER)
    await dead_engine.dispose()


async def test_language_switch_mid_order_keeps_draft(world):
    await start(world)
    await add(world, "2x3")
    await world.send(CLIENT, "/language")
    await world.press(CLIENT, "lang:uz")
    assert "Gilamlaringiz" in world.last(CLIENT) and "6 m²" in world.last(CLIENT)
