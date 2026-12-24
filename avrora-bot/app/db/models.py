import uuid
from datetime import date, datetime

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Client(Base):
    __tablename__ = "clients"

    telegram_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    lang: Mapped[str] = mapped_column(String(2))


class TariffRow(Base):
    """Только добавление строк: действует последняя, старые заявки ссылаются на свою."""

    __tablename__ = "tariffs"

    id: Mapped[int] = mapped_column(primary_key=True)
    threshold_cm2: Mapped[int]
    min_price: Mapped[int]
    rates: Mapped[dict[str, int]] = mapped_column(JSONB)
    big_threshold_cm2: Mapped[int]
    big_rate: Mapped[int]
    created_by: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    draft_id: Mapped[uuid.UUID] = mapped_column(unique=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, index=True)
    lang: Mapped[str] = mapped_column(String(2))
    name: Mapped[str] = mapped_column(String(64))
    phone: Mapped[str] = mapped_column(String(20), index=True)
    address: Mapped[str] = mapped_column(String(300))
    pickup_date: Mapped[date]
    pickup_slot: Mapped[str] = mapped_column(String(10))
    area_cm2: Mapped[int]
    tariff_id: Mapped[int] = mapped_column(ForeignKey("tariffs.id"))
    estimated_price: Mapped[int | None] = mapped_column(BigInteger)
    final_price: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(12), default="new", index=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())
    manager_notified_at: Mapped[datetime | None]
    manager_chat_id: Mapped[int | None] = mapped_column(BigInteger)
    manager_message_id: Mapped[int | None] = mapped_column(BigInteger)

    tariff: Mapped[TariffRow] = relationship(lazy="selectin")
    carpets: Mapped[list["Carpet"]] = relationship(order_by="Carpet.position", lazy="selectin")


class Carpet(Base):
    __tablename__ = "carpets"
    __table_args__ = (CheckConstraint("length_cm > 0 AND width_cm > 0", name="sides_positive"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    position: Mapped[int]
    length_cm: Mapped[int]
    width_cm: Mapped[int]
    category: Mapped[str] = mapped_column(String(12))


class StatusLog(Base):
    __tablename__ = "order_status_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    actor_id: Mapped[int] = mapped_column(BigInteger)
    old_status: Mapped[str | None] = mapped_column(String(12))
    new_status: Mapped[str] = mapped_column(String(12))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
