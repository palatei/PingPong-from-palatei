"""Начальная схема и тарифы из прайса.

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001"
down_revision = None


def upgrade() -> None:
    now = sa.func.now()
    op.create_table(
        "clients",
        sa.Column("telegram_id", sa.BigInteger, primary_key=True, autoincrement=False),
        sa.Column("lang", sa.String(2), nullable=False),
    )
    tariffs = op.create_table(
        "tariffs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("threshold_cm2", sa.Integer, nullable=False),
        sa.Column("min_price", sa.Integer, nullable=False),
        sa.Column("rates", JSONB, nullable=False),
        sa.Column("big_threshold_cm2", sa.Integer, nullable=False),
        sa.Column("big_rate", sa.Integer, nullable=False),
        sa.Column("created_by", sa.BigInteger),
        sa.Column("created_at", sa.DateTime, server_default=now, nullable=False),
    )
    op.create_table(
        "orders",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("draft_id", sa.Uuid, nullable=False, unique=True),
        sa.Column("telegram_id", sa.BigInteger, nullable=False, index=True),
        sa.Column("lang", sa.String(2), nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("phone", sa.String(20), nullable=False, index=True),
        sa.Column("address", sa.String(300), nullable=False),
        sa.Column("pickup_date", sa.Date, nullable=False),
        sa.Column("pickup_slot", sa.String(10), nullable=False),
        sa.Column("area_cm2", sa.Integer, nullable=False),
        sa.Column("tariff_id", sa.Integer, sa.ForeignKey("tariffs.id"), nullable=False),
        sa.Column("estimated_price", sa.BigInteger),
        sa.Column("final_price", sa.BigInteger),
        sa.Column("status", sa.String(12), nullable=False, index=True),
        sa.Column("created_at", sa.DateTime, server_default=now, nullable=False),
        sa.Column("updated_at", sa.DateTime, server_default=now, nullable=False),
        sa.Column("manager_notified_at", sa.DateTime),
        sa.Column("manager_chat_id", sa.BigInteger),
        sa.Column("manager_message_id", sa.BigInteger),
    )
    op.create_table(
        "carpets",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "order_id",
            sa.Integer,
            sa.ForeignKey("orders.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("length_cm", sa.Integer, nullable=False),
        sa.Column("width_cm", sa.Integer, nullable=False),
        sa.Column("category", sa.String(12), nullable=False),
        sa.CheckConstraint("length_cm > 0 AND width_cm > 0", name="sides_positive"),
    )
    op.create_table(
        "order_status_log",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "order_id",
            sa.Integer,
            sa.ForeignKey("orders.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("actor_id", sa.BigInteger, nullable=False),
        sa.Column("old_status", sa.String(12)),
        sa.Column("new_status", sa.String(12), nullable=False),
        sa.Column("created_at", sa.DateTime, server_default=now, nullable=False),
    )
    # Прайс AVRORA; владелец меняет значения командой /tariff.
    op.bulk_insert(
        tariffs,
        [
            {
                "threshold_cm2": 150_000,
                "min_price": 225_000,
                "rates": {
                    "synthetic": 15_000,
                    "wool": 17_000,
                    "silk": 20_000,
                    "odor": 18_000,
                    "express": 20_000,
                    "premium": 25_000,
                },
                "big_threshold_cm2": 200_000,
                "big_rate": 18_000,
            }
        ],
    )


def downgrade() -> None:
    for table in ("order_status_log", "carpets", "orders", "tariffs", "clients"):
        op.drop_table(table)
