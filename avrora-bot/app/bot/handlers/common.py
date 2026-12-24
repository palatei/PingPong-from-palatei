"""Служебная команда /id и обработка непредвиденных ошибок."""

import logging
from html import escape

from aiogram import Bot, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import ErrorEvent, Message

from app import config
from app.texts import t

log = logging.getLogger(__name__)


def build_router() -> Router:
    router = Router(name="common")

    @router.message(Command("id"))
    async def show_id(message: Message):
        # Нужен при настройке: ID сотрудников и рабочего чата для .env.
        await message.answer(
            f"Ваш ID: <code>{message.from_user.id}</code>\nID чата: <code>{message.chat.id}</code>"
        )

    return router


async def on_error(
    event: ErrorEvent, bot: Bot, settings: config.Settings, state: FSMContext | None = None
):
    log.error("Update %s failed", event.update.update_id, exc_info=event.exception)
    callback, message = event.update.callback_query, event.update.message
    try:
        if callback:
            await callback.answer()
            message = callback.message
        if message and message.chat.type == "private":
            try:
                lang = (await state.get_data()).get("lang") if state else None
            except Exception:
                lang = None
            contacts = "\n".join(
                escape(c) for c in (settings.manager_username, settings.manager_phone) if c
            )
            await bot.send_message(message.chat.id, t(lang, "generic_error", contacts=contacts))
    except Exception:
        log.exception("Could not report the error to the user")
    return True
