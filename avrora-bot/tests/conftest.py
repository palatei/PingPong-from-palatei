import os
from datetime import datetime

import pytest
from aiogram.fsm.storage.memory import MemoryStorage, SimpleEventIsolation
from sqlalchemy import text

from app import config
from app.db.models import Base, TariffRow
from app.db.session import create_engine, create_sessionmaker
from app.main import build_dispatcher, create_bot
from tests.fake_telegram import FakeSession, World

# Отдельная тестовая база: она очищается перед каждым тестом.
DB_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://avrora:avrora@localhost/avrora_test"
)
PRICE_LIST = dict(
    threshold_cm2=150_000,
    min_price=225_000,
    rates={
        "synthetic": 15_000,
        "wool": 17_000,
        "silk": 20_000,
        "odor": 18_000,
        "express": 20_000,
        "premium": 25_000,
    },
    big_threshold_cm2=200_000,
    big_rate=18_000,
)
CLIENT, MANAGER, OWNER, STRANGER, GROUP = 111, 222, 333, 444, -100500
NOW = datetime(2026, 3, 10, 9, 0, tzinfo=config.TZ)


@pytest.fixture
def clock(monkeypatch):
    holder = {"now": NOW}
    monkeypatch.setattr(config, "now", lambda: holder["now"])
    return holder


@pytest.fixture
def settings():
    return config.Settings(
        _env_file=None,
        bot_token="123456789:TEST-TOKEN-NOT-REAL-000000000000000",
        database_url=DB_URL,
        redis_url="redis://localhost",
        manager_chat_id=GROUP,
        manager_ids=str(MANAGER),
        owner_ids=str(OWNER),
        manager_username="avrora_test_manager",
    )


@pytest.fixture
async def sessions():
    assert DB_URL.rsplit("/", 1)[1].endswith("test"), "tests wipe the database"
    engine = create_engine(DB_URL)
    async with engine.begin() as connection:
        await connection.execute(text("DROP SCHEMA public CASCADE"))
        await connection.execute(text("CREATE SCHEMA public"))
        await connection.run_sync(Base.metadata.create_all)
    maker = create_sessionmaker(engine)
    async with maker.begin() as s:
        s.add(TariffRow(**PRICE_LIST))
    yield maker
    await engine.dispose()


@pytest.fixture
def world(settings, sessions, clock):
    bot = create_bot(settings, session=FakeSession())
    dp = build_dispatcher(bot, settings, sessions, MemoryStorage(), SimpleEventIsolation())
    return World(dp, bot)
