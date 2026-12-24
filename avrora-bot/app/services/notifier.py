"""Доставка карточек менеджеру. Заявка сначала в БД, отправка повторяется до успеха."""

import asyncio
import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot import views
from app.db import repositories as repo
from app.db.models import Order

log = logging.getLogger(__name__)


class Notifier:
    def __init__(self, bot: Bot, sessions: async_sessionmaker[AsyncSession], chat_id: int):
        self._bot = bot
        self._sessions = sessions
        self._chat_id = chat_id

    async def send_card(self, order_id: int) -> bool:
        try:
            async with self._sessions.begin() as s:
                # Блокировка строки не даёт отправить одну карточку дважды.
                order = await repo.lock_unnotified(s, order_id)
                if order is None:
                    return False
                message = await self._bot.send_message(
                    self._chat_id,
                    views.card(order),
                    reply_markup=views.card_keyboard(order),
                    request_timeout=10,
                )
                repo.mark_notified(order, self._chat_id, message.message_id)
            return True
        except Exception:
            log.exception("Order %s: manager card was not delivered, will retry", order_id)
            return False

    async def flush_pending(self) -> None:
        async with self._sessions() as s:
            ids = await repo.unnotified_ids(s)
        for order_id in ids:
            await self.send_card(order_id)

    async def run(self, interval: float = 30) -> None:
        while True:
            try:
                await self.flush_pending()
            except Exception:
                log.exception("Retry of manager cards failed")
            await asyncio.sleep(interval)

    async def refresh_card(self, order: Order) -> None:
        """Обновляет карточку в рабочем чате после изменения заявки."""
        if order.manager_message_id is None:
            return
        try:
            await self._bot.edit_message_text(
                views.card(order),
                chat_id=order.manager_chat_id,
                message_id=order.manager_message_id,
                reply_markup=views.card_keyboard(order),
            )
        except TelegramBadRequest:
            pass  # «message is not modified» или сообщение удалено
        except TelegramAPIError:
            log.exception("Order %s: card was not updated", order.id)

    async def tell_client(self, order: Order, text: str) -> bool:
        try:
            await self._bot.send_message(order.telegram_id, text)
            return True
        except TelegramAPIError:
            log.exception("Order %s: client was not notified", order.id)
            return False
