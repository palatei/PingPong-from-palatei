"""Настройка тарифов. Доступна только OWNER_IDS и только в личном чате."""

from decimal import Decimal, InvalidOperation

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app import config
from app.bot.keyboards import inline
from app.bot.states import Owner
from app.domain import parsing
from app.domain.pricing import (
    CATEGORIES,
    CM2_PER_M2,
    Tariff,
    format_area,
    format_sum,
    is_cheaper_above_threshold,
)
from app.services.tariffs import TariffService
from app.texts import t

TITLES = {
    **{f"rate:{c}": t("ru", f"kind_{c}") for c in CATEGORIES},
    "big_rate": "Ставка большого ковра",
    "big_threshold_cm2": "Порог большого ковра, м²",
    "min_price": "Минимальная стоимость",
    "threshold_cm2": "Порог минимальной стоимости, м²",
}
AREA_FIELDS = ("threshold_cm2", "big_threshold_cm2")


def is_owner(event: Message | CallbackQuery, settings: config.Settings) -> bool:
    return event.from_user.id in settings.owner_ids


def prompt(field: str) -> str:
    if field in AREA_FIELDS:
        return f"{TITLES[field]}: введите число от 1 до 1000."
    if field == "min_price":
        return f"{TITLES[field]}: введите сумму в сумах."
    return f"{TITLES[field]}: введите ставку за 1 м² в сумах (от 1 000 до 1 000 000)."


def parse_value(field: str, text: str) -> int:
    if field == "min_price":
        return parsing.parse_money(text)
    if field not in AREA_FIELDS:
        return parsing.parse_money(text, minimum=1_000, maximum=1_000_000)
    try:
        meters = Decimal(text.strip().replace(",", "."))
    except InvalidOperation as e:
        raise parsing.InputError("money") from e
    if not meters.is_finite() or not 1 <= meters <= 1000:
        raise parsing.InputError("money")
    return int(meters * CM2_PER_M2)


def describe(tariff: Tariff) -> str:
    threshold = format_area(tariff.threshold_cm2)
    rates = "\n".join(
        f"• {TITLES[f'rate:{c}']}: <b>{format_sum(tariff.rates[c])}</b>" for c in CATEGORIES
    )
    text = (
        "⚙️ <b>Тарифы</b>\n\n"
        f"До {threshold} м² включительно: <b>{format_sum(tariff.min_price)} сум</b>\n"
        f"Больше {threshold} м², сум за м²:\n{rates}\n\n"
        f"Синтетика и шерсть, один ковёр больше {format_area(tariff.big_threshold_cm2)} м²: "
        f"не дешевле <b>{format_sum(tariff.big_rate)}</b> за м²"
    )
    if is_cheaper_above_threshold(tariff):
        text += (
            f"\n\n⚠️ При таких ставках заказ чуть больше {threshold} м² может выйти дешевле "
            "минимальной стоимости."
        )
    return text


MENU = inline(*[[(title, f"t:edit:{field}")] for field, title in TITLES.items()])


def build_router() -> Router:
    router = Router(name="owner")
    router.message.filter(is_owner, F.chat.type == "private")
    router.callback_query.filter(is_owner, F.message.chat.type == "private")

    @router.message(Command("tariff"))
    async def tariff_command(message: Message, state: FSMContext, tariffs: TariffService):
        await state.set_state(None)
        await message.answer(describe(await tariffs.current()), reply_markup=MENU)

    @router.callback_query(F.data == "t:show")
    async def show(callback: CallbackQuery, state: FSMContext, tariffs: TariffService):
        await callback.answer()
        await state.set_state(None)
        await callback.message.answer(describe(await tariffs.current()), reply_markup=MENU)

    @router.callback_query(F.data.startswith("t:edit:"))
    async def edit(callback: CallbackQuery, state: FSMContext):
        await callback.answer()
        field = callback.data.split(":", 2)[2]
        if field not in TITLES:
            return
        await state.set_state(Owner.value)
        await state.update_data(tariff_field=field)
        await callback.message.answer(prompt(field) + "\n/cancel — отмена")

    @router.message(Owner.value, Command("cancel"))
    @router.message(Owner.confirm, Command("cancel"))
    async def cancel(message: Message, state: FSMContext):
        await state.set_state(None)
        await message.answer("Тарифы не изменены.")

    @router.message(Owner.value, F.text, ~F.text.startswith("/"))
    async def value(message: Message, state: FSMContext):
        field = (await state.get_data())["tariff_field"]
        try:
            number = parse_value(field, message.text)
        except parsing.InputError:
            await message.answer("Не получилось. " + prompt(field))
            return
        await state.set_state(Owner.confirm)
        await state.update_data(tariff_value=number)
        shown = f"{format_area(number)} м²" if field in AREA_FIELDS else f"{format_sum(number)} сум"
        await message.answer(
            f"{TITLES[field]}: сохранить <b>{shown}</b>?",
            reply_markup=inline([("✅ Сохранить", "t:save"), ("✖️ Отмена", "t:no")]),
        )

    @router.callback_query(Owner.confirm, F.data == "t:save")
    async def save(callback: CallbackQuery, state: FSMContext, tariffs: TariffService):
        data = await state.get_data()
        tariff = await tariffs.change(
            data["tariff_field"], data["tariff_value"], callback.from_user.id
        )
        await state.set_state(None)
        await callback.answer("Сохранено")
        await callback.message.edit_text(describe(tariff), reply_markup=MENU)

    @router.callback_query(Owner.confirm, F.data == "t:no")
    async def no(callback: CallbackQuery, state: FSMContext):
        await state.set_state(None)
        await callback.answer()
        await callback.message.edit_text("Тарифы не изменены.")

    @router.callback_query(F.data.in_({"t:save", "t:no"}))
    async def outdated(callback: CallbackQuery):
        await callback.answer("Эта кнопка уже неактуальна")

    return router
