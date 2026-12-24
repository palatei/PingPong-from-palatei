import asyncio
import contextlib

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.storage.base import BaseEventIsolation, BaseStorage
from aiogram.fsm.storage.redis import RedisEventIsolation, RedisStorage
from aiogram.methods import AnswerCallbackQuery
from aiogram.types import BotCommand, BotCommandScopeAllPrivateChats
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot.handlers import client, common, owner, staff
from app.config import Settings
from app.db.session import create_engine, create_sessionmaker
from app.logs import setup_logging
from app.services.notifier import Notifier
from app.services.orders import OrderService
from app.services.tariffs import TariffService

DRAFT_TTL = 48 * 60 * 60


def build_dispatcher(
    bot: Bot,
    settings: Settings,
    sessions: async_sessionmaker[AsyncSession],
    storage: BaseStorage,
    isolation: BaseEventIsolation,
) -> Dispatcher:
    dp = Dispatcher(storage=storage, events_isolation=isolation)
    dp["settings"] = settings
    dp["orders"] = OrderService(sessions)
    dp["tariffs"] = TariffService(sessions)
    dp["notifier"] = Notifier(bot, sessions, settings.manager_chat_id)
    dp.include_routers(
        common.build_router(),
        owner.build_router(),
        staff.build_router(),
        staff.build_denied_router(),
        client.build_router(sessions),
    )
    dp.errors.register(common.on_error)
    return dp


async def ignore_expired_callback(make_request, bot, method):
    """Кнопку нажали, пока бот был выключен: отвечать на нажатие поздно, но действие
    (статус, карточка, сообщение клиенту) должно выполниться до конца."""
    try:
        return await make_request(bot, method)
    except TelegramBadRequest as error:
        if isinstance(method, AnswerCallbackQuery) and "query is too old" in error.message:
            return True
        raise


def create_bot(settings: Settings, **kwargs) -> Bot:
    bot = Bot(
        settings.bot_token.get_secret_value(),
        default=DefaultBotProperties(parse_mode="HTML"),
        **kwargs,
    )
    bot.session.middleware(ignore_expired_callback)
    return bot


async def run() -> None:
    setup_logging()
    settings = Settings()
    engine = create_engine(settings.database_url.get_secret_value())
    storage = RedisStorage.from_url(
        settings.redis_url.get_secret_value(), state_ttl=DRAFT_TTL, data_ttl=DRAFT_TTL
    )
    bot = create_bot(settings)
    dp = build_dispatcher(
        bot,
        settings,
        create_sessionmaker(engine),
        storage,
        RedisEventIsolation(storage.redis),
    )
    retry = None
    try:
        await bot.set_my_commands(
            [
                BotCommand(command="start", description="Меню / Menyu"),
                BotCommand(command="manager", description="Менеджер / Menejer"),
                BotCommand(command="language", description="Язык / Til"),
                BotCommand(command="cancel", description="Отмена / Bekor qilish"),
            ],
            scope=BotCommandScopeAllPrivateChats(),
        )
        retry = asyncio.create_task(dp["notifier"].run())
        await dp.start_polling(bot)
    finally:
        if retry:
            retry.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await retry
        await storage.close()
        await engine.dispose()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(run())
