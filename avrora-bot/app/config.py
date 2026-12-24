"""Настройки из переменных окружения. Секреты в коде не хранятся."""

from datetime import datetime
from typing import Annotated
from zoneinfo import ZoneInfo

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

TZ = ZoneInfo("Asia/Tashkent")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    bot_token: SecretStr
    database_url: SecretStr
    redis_url: SecretStr

    manager_chat_id: int
    manager_ids: Annotated[frozenset[int], NoDecode] = frozenset()
    owner_ids: Annotated[frozenset[int], NoDecode] = frozenset()

    manager_username: str | None = None
    manager_phone: str | None = None

    # После этого часа кнопка «Сегодня» скрывается. Пусто — показывается всегда.
    same_day_cutoff_hour: int | None = None

    @field_validator("manager_ids", "owner_ids", mode="before")
    @classmethod
    def split_ids(cls, value):
        if isinstance(value, str):
            return frozenset(int(x) for x in value.replace(";", ",").split(",") if x.strip())
        if isinstance(value, int):
            return frozenset({value})
        return value

    @field_validator("same_day_cutoff_hour", "manager_username", "manager_phone", mode="before")
    @classmethod
    def empty_is_none(cls, value):
        return None if value == "" else value

    @model_validator(mode="after")
    def require_contact_and_owner(self):
        if not (self.manager_username or self.manager_phone):
            raise ValueError("Задайте MANAGER_USERNAME или MANAGER_PHONE")
        if not self.owner_ids:
            raise ValueError("Задайте OWNER_IDS")
        return self

    @property
    def staff_ids(self) -> frozenset[int]:
        return self.manager_ids | self.owner_ids


def now() -> datetime:
    return datetime.now(TZ)


class DbSettings(BaseSettings):
    """Для миграций и служебных скриптов: нужен только адрес БД."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: SecretStr
