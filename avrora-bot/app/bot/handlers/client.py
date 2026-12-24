"""Сценарий клиента. Работает только в личных чатах."""

import logging
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from html import escape

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, ReplyKeyboardMarkup, ReplyKeyboardRemove, User
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import config
from app.bot import keyboards, views
from app.bot.states import Form
from app.db import repositories as repo
from app.domain import parsing
from app.domain.pricing import (
    CATEGORIES,
    UNKNOWN,
    estimate_price,
    format_meters,
    format_sum,
)
from app.services.notifier import Notifier
from app.services.orders import Draft, OrderService
from app.services.tariffs import TariffService
from app.texts import CHOOSE_LANG, t

log = logging.getLogger(__name__)
SLOTS = ("morning", "afternoon", "any")
NOON = 12


@dataclass
class Ctx:
    bot: Bot
    chat_id: int
    user: User
    state: FSMContext
    lang: str
    settings: config.Settings
    tariffs: TariffService
    orders: OrderService
    notifier: Notifier

    async def data(self) -> dict:
        return await self.state.get_data()

    async def say(self, text: str, markup=None) -> None:
        await self.bot.send_message(self.chat_id, text, reply_markup=markup)

    async def drop_reply_keyboard(self) -> None:
        if (await self.data()).get("reply_kb"):
            await self.say("👌", ReplyKeyboardRemove())
            await self.state.update_data(reply_kb=False)

    async def show(self, text: str, markup) -> None:
        """Отправляет вопрос текущего шага; кнопки прежних сообщений перестают действовать."""
        if not isinstance(markup, ReplyKeyboardMarkup):
            await self.drop_reply_keyboard()
        message = await self.bot.send_message(self.chat_id, text, reply_markup=markup)
        await self.state.update_data(
            prompt_id=message.message_id, reply_kb=isinstance(markup, ReplyKeyboardMarkup)
        )

    async def error(self, code: str) -> None:
        await self.say(t(self.lang, f"err_{code}"))

    def contacts(self) -> str:
        parts = []
        if self.settings.manager_username:
            parts.append("@" + escape(self.settings.manager_username.lstrip("@")))
        if self.settings.manager_phone:
            parts.append(escape(self.settings.manager_phone))
        return "\n".join(parts)


async def reset(ctx: Ctx) -> None:
    await ctx.drop_reply_keyboard()
    await ctx.state.set_state(None)
    await ctx.state.set_data({"lang": ctx.lang})


async def show_menu(ctx: Ctx, text_key: str = "welcome") -> None:
    await reset(ctx)
    await ctx.say(t(ctx.lang, text_key), keyboards.main_menu(ctx.lang))


# ---------- время забора ----------


def day_available(day: date, settings: config.Settings) -> bool:
    now = config.now()
    cutoff = settings.same_day_cutoff_hour
    if day > now.date():
        return True
    return day == now.date() and (cutoff is None or now.hour < cutoff)


def slots_for(day: date) -> list[str]:
    now = config.now()
    late = day == now.date() and now.hour >= NOON
    return [s for s in SLOTS if not (late and s == "morning")]


def pickup_valid(data: dict, settings: config.Settings) -> bool:
    day = date.fromisoformat(data["pickup_date"])
    return day_available(day, settings) and data["slot"] in slots_for(day)


# ---------- отрисовка шагов ----------


async def quote(ctx: Ctx, carpets: list):
    tariff = await ctx.tariffs.current_or_none()
    price = estimate_price(carpets, tariff) if tariff else None
    return tariff, price


async def goto(ctx: Ctx, step) -> None:
    lang = ctx.lang
    nav = keyboards.nav(lang)
    await ctx.state.set_state(step)
    data = await ctx.data()
    carpets = data.get("carpets", [])

    if step == Form.dims:
        await ctx.show(t(lang, "ask_dims", n=len(carpets) + 1), keyboards.inline(nav))
    elif step == Form.width:
        length = format_meters(data["pending_length"])
        await ctx.show(t(lang, "ask_width", length=length), keyboards.inline(nav))
    elif step == Form.cm:
        size = " × ".join(format_meters(x) for x in data["suggestion"])
        await ctx.show(
            t(lang, "confirm_cm", size=size),
            keyboards.inline([(t(lang, "btn_yes_cm", size=size), "cm:yes")], nav),
        )
    elif step == Form.kind:
        tariff = await ctx.tariffs.current_or_none()
        rows = []
        for category in CATEGORIES:
            label = t(lang, f"kind_{category}")
            if tariff:
                label += f" — {format_sum(tariff.rates[category])}"
            rows.append([(label, f"kind:{category}")])
        rows.append([(t(lang, f"kind_{UNKNOWN}"), f"kind:{UNKNOWN}")])
        size = " × ".join(format_meters(x) for x in data["pending_sides"])
        await ctx.show(t(lang, "ask_kind", size=size), keyboards.inline(*rows, nav))
    elif step == Form.carpets:
        tariff, price = await quote(ctx, carpets)
        await ctx.show(
            views.carpet_summary(lang, carpets, price, tariff),
            keyboards.inline(
                [(t(lang, "btn_continue"), "c:next")],
                [(t(lang, "btn_add"), "c:add")],
                [(t(lang, "btn_remove"), "c:remove")],
                nav,
            ),
        )
    elif step == Form.name:
        name = " ".join(ctx.user.first_name.split())[:64]
        suggested = [(name, "name:tg")] if any(c.isalpha() for c in name) and len(name) > 1 else []
        await ctx.show(t(lang, "ask_name"), keyboards.inline(suggested, nav))
    elif step == Form.phone:
        await ctx.show(t(lang, "ask_phone"), keyboards.phone(lang))
    elif step == Form.address:
        await ctx.show(t(lang, "ask_address"), keyboards.inline(nav))
    elif step == Form.day:
        today = config.now().date()
        rows = []
        for offset, key in enumerate(("btn_today", "btn_tomorrow", "btn_day")):
            day = today + timedelta(days=offset)
            if day_available(day, ctx.settings):
                rows.append([(t(lang, key, date=f"{day:%d.%m}"), f"day:{day.isoformat()}")])
        rows.append([(t(lang, "btn_other_day"), "day:other")])
        await ctx.show(t(lang, "ask_day"), keyboards.inline(*rows, nav))
    elif step == Form.date:
        await ctx.show(t(lang, "ask_date"), keyboards.inline(nav))
    elif step == Form.slot:
        day = date.fromisoformat(data["pickup_date"])
        rows = [[(t(lang, f"slot_{s}"), f"slot:{s}")] for s in slots_for(day)]
        await ctx.show(t(lang, "ask_slot", date=f"{day:%d.%m}"), keyboards.inline(*rows, nav))
    elif step == Form.review:
        await ctx.state.update_data(editing=False)
        tariff, price = await quote(ctx, carpets)
        await ctx.state.update_data(quoted_price=price)
        await ctx.show(
            views.review(lang, data, price, tariff),
            keyboards.inline(
                [(t(lang, "btn_confirm"), f"r:confirm:{data['draft_id']}")],
                [(t(lang, "btn_edit"), "r:edit"), (t(lang, "btn_cancel"), "nav:cancel")],
                [(t(lang, "btn_back"), "nav:back"), (t(lang, "btn_manager"), "menu:manager")],
            ),
        )


async def advance(ctx: Ctx, next_step) -> None:
    """После правки из сводки возвращаемся в сводку, иначе идём дальше."""
    editing = (await ctx.data()).get("editing")
    await goto(ctx, Form.review if editing else next_step)


async def start_order(ctx: Ctx) -> None:
    await reset(ctx)
    await ctx.state.update_data(draft_id=uuid.uuid4().hex, carpets=[])
    await goto(ctx, Form.dims)


async def go_back(ctx: Ctx) -> None:
    current = await ctx.state.get_state()
    data = await ctx.data()
    carpets, editing = data.get("carpets", []), data.get("editing")
    if current in (Form.width.state, Form.cm.state, Form.kind.state):
        await goto(ctx, Form.dims)
    elif current == Form.dims.state:
        if carpets:
            await goto(ctx, Form.carpets)
        else:
            await show_menu(ctx)
    elif current in (Form.date.state, Form.slot.state):
        await goto(ctx, Form.day)
    elif current == Form.cancel.state:
        await goto(ctx, data["return_to"])
    elif editing:
        await goto(ctx, Form.review)
    else:
        previous = {
            Form.carpets.state: Form.dims,
            Form.name.state: Form.carpets,
            Form.phone.state: Form.name,
            Form.address.state: Form.phone,
            Form.day.state: Form.address,
            Form.review.state: Form.slot,
        }
        await goto(ctx, previous.get(current, Form.dims))


async def ask_cancel(ctx: Ctx) -> None:
    current = await ctx.state.get_state()
    if current != Form.cancel.state:
        await ctx.state.update_data(return_to=current)
    await ctx.state.set_state(Form.cancel)
    await ctx.show(
        t(ctx.lang, "cancel_confirm"),
        keyboards.inline(
            [(t(ctx.lang, "btn_yes_cancel"), "x:yes"), (t(ctx.lang, "btn_no"), "x:no")]
        ),
    )


async def ask_kind(ctx: Ctx, sides: list[int]) -> None:
    await ctx.state.update_data(pending_sides=sides, suggestion=None, pending_length=None)
    await goto(ctx, Form.kind)


async def submit(ctx: Ctx) -> None:
    data = await ctx.data()
    if not pickup_valid(data, ctx.settings):
        await ctx.say(t(ctx.lang, "pickup_expired"))
        await ctx.state.update_data(editing=True)
        await goto(ctx, Form.day)
        return
    carpets = [tuple(c) for c in data["carpets"]]
    try:
        tariff = await ctx.tariffs.current()
        if estimate_price(carpets, tariff) != data.get("quoted_price"):
            await ctx.say(t(ctx.lang, "quote_changed"))
            await goto(ctx, Form.review)
            return
        order, created = await ctx.orders.submit(
            Draft(
                draft_id=uuid.UUID(data["draft_id"]),
                telegram_id=ctx.user.id,
                lang=ctx.lang,
                name=data["name"],
                phone=data["phone"],
                address=data["address"],
                pickup_date=date.fromisoformat(data["pickup_date"]),
                pickup_slot=data["slot"],
                carpets=carpets,
            ),
            tariff,
        )
    except Exception:
        log.exception("Order was not saved")
        await ctx.say(t(ctx.lang, "db_error", contacts=ctx.contacts()))
        return
    await reset(ctx)
    key = "accepted" if created else "already_accepted"
    await ctx.say(t(ctx.lang, key, n=order.id), keyboards.main_menu(ctx.lang))
    if created:
        await ctx.notifier.send_card(order.id)


# ---------- обработчики ----------


def build_router(sessions: async_sessionmaker[AsyncSession]) -> Router:
    router = Router(name="client")
    router.message.filter(F.chat.type == "private")
    router.callback_query.filter(F.message.chat.type == "private")

    async def load_lang(user_id: int, state: FSMContext) -> str | None:
        lang = (await state.get_data()).get("lang")
        if lang:
            return lang
        try:
            async with sessions() as s:
                return await repo.get_lang(s, user_id)
        except Exception:
            log.exception("Language is unavailable")
            return None

    async def context(handler, event, data):
        state: FSMContext = data["state"]
        lang = await load_lang(event.from_user.id, state)
        message = event.message if isinstance(event, CallbackQuery) else event
        data["ctx"] = Ctx(
            bot=data["bot"],
            chat_id=message.chat.id,
            user=event.from_user,
            state=state,
            lang=lang or "ru",
            settings=data["settings"],
            tariffs=data["tariffs"],
            orders=data["orders"],
            notifier=data["notifier"],
        )
        data["has_lang"] = lang is not None
        return await handler(event, data)

    router.message.middleware(context)
    router.callback_query.middleware(context)

    async def save_lang(ctx: Ctx, lang: str) -> None:
        ctx.lang = lang
        await ctx.state.update_data(lang=lang)
        try:
            async with sessions.begin() as s:
                await repo.set_lang(s, ctx.user.id, lang)
        except Exception:
            log.exception("Language was not saved")

    # ----- команды -----

    @router.message(CommandStart())
    async def start(message: Message, ctx: Ctx, has_lang: bool):
        if has_lang:
            await show_menu(ctx)
        else:
            await reset(ctx)
            await ctx.say(CHOOSE_LANG, keyboards.languages())

    @router.message(Command("manager"))
    async def manager_command(message: Message, ctx: Ctx):
        await ctx.say(t(ctx.lang, "manager_contact", contacts=ctx.contacts()))

    @router.message(Command("language"))
    async def language_command(message: Message, ctx: Ctx):
        await ctx.say(CHOOSE_LANG, keyboards.languages())

    @router.message(Command("cancel"))
    async def cancel_command(message: Message, ctx: Ctx):
        if await ctx.state.get_state() in Form.__all_states_names__:
            await ask_cancel(ctx)
        else:
            await show_menu(ctx, "start_hint")

    # ----- кнопки, доступные всегда -----

    @router.callback_query(F.data.startswith("lang:"))
    async def choose_lang(callback: CallbackQuery, ctx: Ctx):
        await callback.answer()
        lang = callback.data.split(":")[1]
        if lang not in ("ru", "uz"):
            return
        await save_lang(ctx, lang)
        current = await ctx.state.get_state()
        if current in Form.__all_states_names__ and current != Form.cancel.state:
            await goto(ctx, current)
        else:
            await show_menu(ctx)

    @router.callback_query(F.data == "menu:manager")
    async def manager_button(callback: CallbackQuery, ctx: Ctx):
        await callback.answer()
        await ctx.say(t(ctx.lang, "manager_contact", contacts=ctx.contacts()))

    @router.callback_query(F.data.startswith("r:confirm:"))
    async def confirm(callback: CallbackQuery, ctx: Ctx):
        draft = callback.data.split(":")[2]
        data = await ctx.data()
        if await ctx.state.get_state() == Form.review.state and data.get("draft_id") == draft:
            if callback.message.message_id != data.get("prompt_id"):
                await callback.answer(t(ctx.lang, "outdated"))
                return
            await callback.answer()
            await submit(ctx)
            return
        # Повторное нажатие после отправки.
        order = await ctx.orders.find_by_draft(uuid.UUID(draft))
        if order and order.telegram_id == ctx.user.id:
            await callback.answer()
            await ctx.say(t(ctx.lang, "already_accepted", n=order.id))
        else:
            await callback.answer(t(ctx.lang, "outdated"))

    # ----- остальные кнопки: только из актуального сообщения -----

    async def fresh(callback: CallbackQuery, state: FSMContext) -> bool:
        if await state.get_state() is None:
            return callback.data.startswith("menu:")
        return callback.message.message_id == (await state.get_data()).get("prompt_id")

    @router.callback_query(F.data == "menu:order", fresh)
    async def order_button(callback: CallbackQuery, ctx: Ctx):
        await callback.answer()
        await start_order(ctx)

    @router.callback_query(F.data == "menu:lang", fresh)
    async def lang_button(callback: CallbackQuery, ctx: Ctx):
        await callback.answer()
        await ctx.say(CHOOSE_LANG, keyboards.languages())

    @router.callback_query(F.data == "nav:back", fresh)
    async def back_button(callback: CallbackQuery, ctx: Ctx):
        await callback.answer()
        await go_back(ctx)

    @router.callback_query(F.data == "nav:cancel", fresh)
    async def cancel_button(callback: CallbackQuery, ctx: Ctx):
        await callback.answer()
        await ask_cancel(ctx)

    @router.callback_query(Form.cancel, F.data.startswith("x:"), fresh)
    async def cancel_answer(callback: CallbackQuery, ctx: Ctx):
        await callback.answer()
        if callback.data == "x:yes":
            await show_menu(ctx, "cancelled")
        else:
            await go_back(ctx)

    @router.callback_query(Form.cm, F.data == "cm:yes", fresh)
    async def cm_yes(callback: CallbackQuery, ctx: Ctx):
        await callback.answer()
        sides = (await ctx.data())["suggestion"]
        if len(sides) == 2:
            await ask_kind(ctx, sides)
        else:
            await ctx.state.update_data(pending_length=sides[0])
            await goto(ctx, Form.width)

    @router.callback_query(Form.kind, F.data.startswith("kind:"), fresh)
    async def kind_button(callback: CallbackQuery, ctx: Ctx):
        await callback.answer()
        category = callback.data.split(":")[1]
        data = await ctx.data()
        if category not in (*CATEGORIES, UNKNOWN):
            return
        carpet = [*data["pending_sides"], category]
        await ctx.state.update_data(carpets=[*data.get("carpets", []), carpet], pending_sides=None)
        await goto(ctx, Form.carpets)

    @router.callback_query(Form.carpets, F.data == "c:add", fresh)
    async def carpet_add(callback: CallbackQuery, ctx: Ctx):
        if len((await ctx.data())["carpets"]) >= parsing.MAX_CARPETS:
            limit = parsing.MAX_CARPETS
            await callback.answer(t(ctx.lang, "max_carpets", limit=limit), show_alert=True)
            return
        await callback.answer()
        await goto(ctx, Form.dims)

    @router.callback_query(Form.carpets, F.data == "c:next", fresh)
    async def carpet_next(callback: CallbackQuery, ctx: Ctx):
        await callback.answer()
        await advance(ctx, Form.name)

    @router.callback_query(Form.carpets, F.data == "c:remove", fresh)
    async def carpet_remove(callback: CallbackQuery, ctx: Ctx):
        await callback.answer()
        carpets = (await ctx.data())["carpets"]
        rows = [
            [(line, f"c:del:{i}")] for i, line in enumerate(views.carpet_lines(ctx.lang, carpets))
        ]
        back = [(t(ctx.lang, "btn_back"), "c:list")]
        await ctx.show(t(ctx.lang, "remove_which"), keyboards.inline(*rows, back))

    @router.callback_query(Form.carpets, F.data == "c:list", fresh)
    async def carpet_list(callback: CallbackQuery, ctx: Ctx):
        await callback.answer()
        await goto(ctx, Form.carpets)

    @router.callback_query(Form.carpets, F.data.startswith("c:del:"), fresh)
    async def carpet_delete(callback: CallbackQuery, ctx: Ctx):
        await callback.answer()
        carpets = list((await ctx.data())["carpets"])
        index = int(callback.data.split(":")[2])
        if index < len(carpets):
            del carpets[index]
        await ctx.state.update_data(carpets=carpets)
        await goto(ctx, Form.carpets if carpets else Form.dims)

    @router.callback_query(Form.name, F.data == "name:tg", fresh)
    async def name_from_telegram(callback: CallbackQuery, ctx: Ctx):
        await callback.answer()
        await ctx.state.update_data(name=" ".join(ctx.user.first_name.split())[:64])
        await advance(ctx, Form.phone)

    @router.callback_query(Form.day, F.data.startswith("day:"), fresh)
    async def day_button(callback: CallbackQuery, ctx: Ctx):
        await callback.answer()
        value = callback.data.split(":", 1)[1]
        if value == "other":
            await goto(ctx, Form.date)
        elif not day_available(date.fromisoformat(value), ctx.settings):
            await ctx.error("date_today")
            await goto(ctx, Form.day)
        else:
            await ctx.state.update_data(pickup_date=value)
            await goto(ctx, Form.slot)

    @router.callback_query(Form.slot, F.data.startswith("slot:"), fresh)
    async def slot_button(callback: CallbackQuery, ctx: Ctx):
        await callback.answer()
        slot = callback.data.split(":")[1]
        if slot not in slots_for(date.fromisoformat((await ctx.data())["pickup_date"])):
            await goto(ctx, Form.slot)
            return
        await ctx.state.update_data(slot=slot)
        await goto(ctx, Form.review)

    @router.callback_query(Form.review, F.data == "r:edit", fresh)
    async def edit_menu(callback: CallbackQuery, ctx: Ctx):
        await callback.answer()
        fields = ("carpets", "name", "phone", "address", "pickup")
        rows = [[(t(ctx.lang, f"e_{f}"), f"e:{f}")] for f in fields]
        back = [(t(ctx.lang, "btn_back"), "e:review")]
        await ctx.show(t(ctx.lang, "edit_which"), keyboards.inline(*rows, back))

    @router.callback_query(Form.review, F.data.startswith("e:"), fresh)
    async def edit_field(callback: CallbackQuery, ctx: Ctx):
        await callback.answer()
        steps = {
            "carpets": Form.carpets,
            "name": Form.name,
            "phone": Form.phone,
            "address": Form.address,
            "pickup": Form.day,
        }
        step = steps.get(callback.data.split(":")[1])
        if step is None:
            await goto(ctx, Form.review)
            return
        await ctx.state.update_data(editing=True)
        await goto(ctx, step)

    @router.callback_query()
    async def stale(callback: CallbackQuery, ctx: Ctx):
        await callback.answer(t(ctx.lang, "outdated"))

    # ----- текстовый ввод -----

    @router.message(Form.phone, F.contact)
    async def phone_contact(message: Message, ctx: Ctx):
        try:
            phone = parsing.parse_phone(message.contact.phone_number, from_contact=True)
        except parsing.InputError as e:
            await ctx.error(e.code)
            return
        await ctx.state.update_data(phone=phone)
        await advance(ctx, Form.address)

    @router.message(Form.phone, F.text)
    async def phone_text(message: Message, ctx: Ctx):
        if message.text == t(ctx.lang, "btn_back"):
            await go_back(ctx)
        elif message.text == t(ctx.lang, "btn_cancel"):
            await ask_cancel(ctx)
        else:
            try:
                phone = parsing.parse_phone(message.text)
            except parsing.InputError as e:
                await ctx.error(e.code)
                return
            await ctx.state.update_data(phone=phone)
            await advance(ctx, Form.address)

    @router.message(Form.dims, F.text)
    @router.message(Form.cm, F.text)
    async def dims_text(message: Message, ctx: Ctx):
        try:
            sides = parsing.parse_dimensions(message.text)
        except parsing.CentimetersSuspected as e:
            await ctx.state.update_data(suggestion=e.sides_cm)
            await goto(ctx, Form.cm)
            return
        except parsing.InputError as e:
            await ctx.error(e.code)
            return
        if len(sides) == 1:
            await ctx.state.update_data(pending_length=sides[0])
            await goto(ctx, Form.width)
        else:
            await ask_kind(ctx, sides)

    @router.message(Form.width, F.text)
    async def width_text(message: Message, ctx: Ctx):
        try:
            sides = parsing.parse_dimensions(message.text)
        except parsing.CentimetersSuspected as e:
            sides = e.sides_cm  # «250» на шаге ширины — это сантиметры
            if len(sides) != 1:
                await ctx.error("one_side")
                return
            length = (await ctx.data())["pending_length"]
            await ctx.state.update_data(suggestion=[length, sides[0]])
            await goto(ctx, Form.cm)
            return
        except parsing.InputError as e:
            await ctx.error(e.code)
            return
        if len(sides) != 1:
            await ctx.error("one_side")
            return
        await ask_kind(ctx, [(await ctx.data())["pending_length"], sides[0]])

    async def take_text(message: Message, ctx: Ctx, parser, key: str, next_step):
        try:
            value = parser(message.text)
        except parsing.InputError as e:
            await ctx.error(e.code)
            return
        await ctx.state.update_data(**{key: value})
        await advance(ctx, next_step)

    @router.message(Form.name, F.text)
    async def name_text(message: Message, ctx: Ctx):
        await take_text(message, ctx, parsing.parse_name, "name", Form.phone)

    @router.message(Form.address, F.text)
    async def address_text(message: Message, ctx: Ctx):
        await take_text(message, ctx, parsing.parse_address, "address", Form.day)

    @router.message(Form.date, F.text)
    async def date_text(message: Message, ctx: Ctx):
        try:
            day = parsing.parse_date(message.text, config.now().date())
        except parsing.InputError as e:
            await ctx.error(e.code)
            return
        if not day_available(day, ctx.settings):
            await ctx.error("date_today")
            return
        await ctx.state.update_data(pickup_date=day.isoformat())
        await goto(ctx, Form.slot)

    @router.message(Form.carpets)
    async def carpets_text(message: Message, ctx: Ctx):
        # Клиент может сразу прислать размер следующего ковра.
        if message.text and len((await ctx.data())["carpets"]) < parsing.MAX_CARPETS:
            try:
                sides = parsing.parse_dimensions(message.text)
            except parsing.InputError:
                sides = []
            if len(sides) == 2:
                await ask_kind(ctx, sides)
                return
        await ctx.say(t(ctx.lang, "use_buttons"))

    @router.message(Form.kind)
    @router.message(Form.day)
    @router.message(Form.slot)
    @router.message(Form.review)
    @router.message(Form.cancel)
    async def buttons_expected(message: Message, ctx: Ctx):
        await ctx.say(t(ctx.lang, "use_buttons"))

    @router.message(Form.dims)
    @router.message(Form.width)
    @router.message(Form.cm)
    @router.message(Form.name)
    @router.message(Form.phone)
    @router.message(Form.address)
    @router.message(Form.date)
    async def not_text(message: Message, ctx: Ctx):
        await ctx.say(t(ctx.lang, "need_text"))

    @router.message()
    async def anything_else(message: Message, ctx: Ctx, has_lang: bool):
        if has_lang:
            await show_menu(ctx, "start_hint")
        else:
            await ctx.say(CHOOSE_LANG, keyboards.languages())

    return router
