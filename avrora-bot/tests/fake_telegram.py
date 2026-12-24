"""Подмена Telegram: записывает всё, что бот отправил, и позволяет «нажимать» кнопки."""

import itertools
from datetime import UTC, datetime
from html.parser import HTMLParser

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.methods import (
    AnswerCallbackQuery,
    EditMessageReplyMarkup,
    EditMessageText,
    SendMessage,
)
from aiogram.types import (
    CallbackQuery,
    Chat,
    Contact,
    InlineKeyboardMarkup,
    Message,
    Update,
    User,
)


class _HtmlCheck(HTMLParser):
    """Telegram отклоняет незнакомые и незакрытые теги — проверяем так же."""

    def __init__(self, text):
        super().__init__()
        self.stack = []
        self.feed(text)
        assert not self.stack, f"unclosed tags in {text!r}"

    def handle_starttag(self, tag, attrs):
        assert tag in {"b", "i", "code", "a"}, f"unsupported tag <{tag}>"
        self.stack.append(tag)

    def handle_endtag(self, tag):
        assert self.stack and self.stack.pop() == tag, f"unbalanced </{tag}>"


class FakeSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.ids = itertools.count(1000)
        self.messages: dict[int, dict[int, Message]] = {}
        self.log: list[tuple[int, str]] = []
        self.alerts: list[str] = []
        self.broken_chats: set[int] = set()
        self.callbacks_expired = False

    async def close(self):
        pass

    async def stream_content(self, *args, **kwargs):
        yield b""

    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, SendMessage):
            chat_id = int(method.chat_id)
            if chat_id in self.broken_chats:
                raise TelegramNetworkError(method=method, message="network is down")
            _HtmlCheck(method.text)
            markup = method.reply_markup
            message = Message(
                message_id=next(self.ids),
                date=datetime.now(UTC),
                chat=Chat(id=chat_id, type="private" if chat_id > 0 else "supergroup"),
                text=method.text,
                reply_markup=markup if isinstance(markup, InlineKeyboardMarkup) else None,
            )
            self.messages.setdefault(chat_id, {})[message.message_id] = message
            self.log.append((chat_id, method.text))
            return message
        if isinstance(method, EditMessageText | EditMessageReplyMarkup):
            chat = self.messages[int(method.chat_id)]
            old = chat[method.message_id]
            update = {"reply_markup": method.reply_markup}
            if isinstance(method, EditMessageText):
                _HtmlCheck(method.text)
                update["text"] = method.text
            chat[method.message_id] = old.model_copy(update=update)
            return chat[method.message_id]
        if isinstance(method, AnswerCallbackQuery):
            if self.callbacks_expired:
                raise TelegramBadRequest(
                    method=method,
                    message="Bad Request: query is too old and response timeout expired "
                    "or query ID is invalid",
                )
            if method.text:
                self.alerts.append(method.text)
            return True
        return True


class World:
    def __init__(self, dp, bot: Bot):
        self.dp, self.bot = dp, bot
        self.tg: FakeSession = bot.session
        self.update_ids = itertools.count(1)

    def texts(self, chat_id: int) -> list[str]:
        return [text for chat, text in self.tg.log if chat == chat_id]

    def last(self, chat_id: int) -> str:
        return self.texts(chat_id)[-1]

    def buttons(self, chat_id: int) -> list[str]:
        message = list(self.tg.messages[chat_id].values())[-1]
        rows = message.reply_markup.inline_keyboard if message.reply_markup else []
        return [b.callback_data for row in rows for b in row]

    def find(self, chat_id: int, prefix: str) -> tuple[Message, str]:
        for message in reversed(list(self.tg.messages.get(chat_id, {}).values())):
            if message.reply_markup:
                for row in message.reply_markup.inline_keyboard:
                    for button in row:
                        if button.callback_data.startswith(prefix):
                            return message, button.callback_data
        raise AssertionError(f"no button {prefix!r} in chat {chat_id}")

    async def feed(self, **kwargs):
        await self.dp.feed_update(self.bot, Update(update_id=next(self.update_ids), **kwargs))

    async def send(self, user_id: int, text=None, *, contact=None, chat_id=None):
        chat_id = chat_id or user_id
        message = Message(
            message_id=next(self.tg.ids),
            date=datetime.now(UTC),
            chat=Chat(id=chat_id, type="private" if chat_id > 0 else "supergroup"),
            from_user=User(id=user_id, is_bot=False, first_name="Тест"),
            text=text,
            contact=Contact(phone_number=contact, first_name="Тест") if contact else None,
        )
        await self.feed(message=message)

    def callback(self, user_id: int, message: Message, data: str) -> CallbackQuery:
        return CallbackQuery(
            id=str(next(self.update_ids)),
            from_user=User(id=user_id, is_bot=False, first_name="Тест"),
            chat_instance="x",
            message=message,
            data=data,
        )

    async def press(self, user_id: int, prefix: str, *, chat_id=None):
        message, data = self.find(chat_id or user_id, prefix)
        await self.feed(callback_query=self.callback(user_id, message, data))
