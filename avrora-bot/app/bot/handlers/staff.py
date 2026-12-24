"""Сотрудники: карточки заявок, статусы, цена, поиск. Права проверяются по Telegram ID нажавшего."""

from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, ForceReply, Message

from app import config
from app.bot import views
from app.bot.keyboards import inline
from app.bot.states import Staff
from app.db.models import Order
from app.domain import parsing
from app.domain.pricing import format_sum
from app.domain.statuses import FINAL, TITLES, Status
from app.services.notifier import Notifier
from app.services.orders import OrderService
from app.texts import t


def is_staff(event: Message | CallbackQuery, settings: config.Settings) -> bool:
    return event.from_user.id in settings.staff_ids


def order_list(orders: list[Order]):
    rows = [
        [(f"№{o.id} · {o.name[:20]} · {TITLES[Status(o.status)]}", f"o:open:{o.id}")]
        for o in orders
    ]
    return inline(*rows)


def admin_menu(user_id: int, settings: config.Settings):
    owner_row = [("⚙️ Тарифы", "t:show")] if user_id in settings.owner_ids else []
    return inline([("🆕 Новые заявки", "a:new")], [("🔎 Поиск", "a:find")], owner_row)


async def redraw(message: Message, order: Order) -> None:
    try:
        await message.edit_text(views.card(order), reply_markup=views.card_keyboard(order))
    except TelegramBadRequest:
        pass


async def tell_about_status(notifier: Notifier, order: Order) -> bool:
    lang = order.lang
    if order.status == Status.CONFIRMED:
        text = t(
            lang,
            "order_confirmed",
            n=order.id,
            pickup=views.pickup_text(lang, order.pickup_date, order.pickup_slot),
            price=views.order_price_line(lang, order),
        )
    elif order.status == Status.CANCELLED:
        text = t(lang, "order_cancelled", n=order.id)
    else:
        return True
    return await notifier.tell_client(order, text)


def build_router() -> Router:
    router = Router(name="staff")
    router.message.filter(is_staff)
    router.callback_query.filter(is_staff)
    private = F.chat.type == "private"

    @router.message(private, Command("admin"))
    async def admin(message: Message, state: FSMContext, settings: config.Settings):
        await state.set_state(None)
        await message.answer(
            "Панель сотрудника. Поиск: <code>/find номер, телефон или имя</code>",
            reply_markup=admin_menu(message.from_user.id, settings),
        )

    async def run_search(message: Message, query: str, orders: OrderService):
        found = await orders.search(query)
        if found:
            await message.answer(f"Найдено: {len(found)}", reply_markup=order_list(found))
        else:
            await message.answer("Ничего не найдено. Введите номер заявки, телефон или имя.")

    @router.message(private, Command("find"))
    async def find(
        message: Message, command: CommandObject, state: FSMContext, orders: OrderService
    ):
        if command.args:
            await state.set_state(None)
            await run_search(message, command.args, orders)
        else:
            await state.set_state(Staff.search)
            await message.answer("Введите номер заявки, телефон (или 4 последние цифры) или имя.")

    @router.callback_query(F.data == "a:find", F.message.chat.type == "private")
    async def find_button(callback: CallbackQuery, state: FSMContext):
        await callback.answer()
        await state.set_state(Staff.search)
        await callback.message.answer(
            "Введите номер заявки, телефон (или 4 последние цифры) или имя."
        )

    @router.message(private, Staff.search, F.text, ~F.text.startswith("/"))
    async def search_text(message: Message, state: FSMContext, orders: OrderService):
        await state.set_state(None)
        await run_search(message, message.text, orders)

    @router.callback_query(F.data == "a:new", F.message.chat.type == "private")
    async def new_orders(callback: CallbackQuery, orders: OrderService):
        await callback.answer()
        found = await orders.new_orders()
        if found:
            await callback.message.answer(
                "Новые заявки, начиная с самой старой:", reply_markup=order_list(found)
            )
        else:
            await callback.message.answer("Новых заявок нет 👌")

    @router.callback_query(F.data.startswith("o:open:"), F.message.chat.type == "private")
    async def open_order(callback: CallbackQuery, orders: OrderService):
        await callback.answer()
        order = await orders.get(int(callback.data.split(":")[2]))
        if order:
            await callback.message.answer(
                views.card(order), reply_markup=views.card_keyboard(order)
            )

    @router.callback_query(F.data.startswith("o:ask:"))
    async def ask_cancel(callback: CallbackQuery):
        await callback.answer()
        _, _, order_id, status = callback.data.split(":")
        await callback.message.edit_reply_markup(
            reply_markup=inline(
                [(f"Да, отменить №{order_id}", f"o:st:{order_id}:{status}:cancelled")],
                [("Нет, оставить", f"o:keep:{order_id}")],
            )
        )

    @router.callback_query(F.data.startswith("o:keep:"))
    async def keep(callback: CallbackQuery, orders: OrderService):
        await callback.answer()
        order = await orders.get(int(callback.data.split(":")[2]))
        if order:
            await redraw(callback.message, order)

    @router.callback_query(F.data.startswith("o:st:"))
    async def change_status(callback: CallbackQuery, orders: OrderService, notifier: Notifier):
        _, _, order_id, old, new = callback.data.split(":")
        changed, order = await orders.change_status(
            int(order_id), Status(old), Status(new), callback.from_user.id
        )
        if order is None:
            await callback.answer("Заявка не найдена", show_alert=True)
            return
        if not changed:
            await callback.answer(
                f"Статус уже изменён: {TITLES[Status(order.status)]}", show_alert=True
            )
            await redraw(callback.message, order)
            return
        await callback.answer(TITLES[Status(order.status)])
        await redraw(callback.message, order)
        if callback.message.message_id != order.manager_message_id:
            await notifier.refresh_card(order)
        if not await tell_about_status(notifier, order):
            await callback.message.answer(
                f"⚠️ Клиенту по заявке №{order.id} сообщение не доставлено. Позвоните ему."
            )

    @router.callback_query(F.data.startswith("o:price:"))
    async def ask_price(callback: CallbackQuery, state: FSMContext):
        await callback.answer()
        order_id = int(callback.data.split(":")[2])
        await state.set_state(Staff.price)
        await state.update_data(price_order_id=order_id)
        user = callback.from_user
        await callback.message.answer(
            f'<a href="tg://user?id={user.id}">{escape(user.first_name)}</a>, '
            f"ответьте на это сообщение: цена заявки №{order_id} в сумах.\n/cancel — отмена",
            reply_markup=ForceReply(selective=True),
        )

    @router.message(Staff.price, Command("cancel"))
    async def price_cancel(message: Message, state: FSMContext):
        await state.set_state(None)
        await message.answer("Цена не изменена.")

    @router.message(Staff.price, F.text, ~F.text.startswith("/"))
    async def price_text(
        message: Message,
        state: FSMContext,
        orders: OrderService,
        notifier: Notifier,
        bot: Bot,
    ):
        try:
            price = parsing.parse_money(message.text)
        except parsing.InputError:
            await message.reply("Введите сумму числом, например: 300 000")
            return
        order_id = (await state.get_data())["price_order_id"]
        changed, order = await orders.set_price(order_id, price)
        await state.set_state(None)
        if not changed:
            await message.answer("Заявка уже закрыта или не найдена, цена не изменена.")
            return
        await message.answer(f"Заявка №{order_id}: цена {format_sum(price)} сум сохранена.")
        await notifier.refresh_card(order)
        if message.chat.id != order.manager_chat_id:
            await message.answer(views.card(order), reply_markup=views.card_keyboard(order))
        # Для новой заявки цена попадёт в сообщение о подтверждении.
        if Status(order.status) not in FINAL | {Status.NEW}:
            text = t(order.lang, "price_set", n=order.id, price=format_sum(price))
            await notifier.tell_client(order, text)

    return router


def build_denied_router() -> Router:
    """Нажатия служебных кнопок без прав."""
    router = Router(name="denied")

    @router.callback_query(F.data.regexp(r"^(o|a|t):"))
    async def denied(callback: CallbackQuery):
        await callback.answer("Нет доступа", show_alert=True)

    return router
