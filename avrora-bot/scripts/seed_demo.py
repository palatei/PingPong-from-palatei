"""Вымышленные заявки для проверки панели сотрудника. Только для тестовой базы!

python -m scripts.seed_demo --yes
"""

import asyncio
import sys
import uuid
from datetime import datetime, timedelta

from sqlalchemy import update

from app import config
from app.config import DbSettings
from app.db.models import Order
from app.db.session import create_engine, create_sessionmaker
from app.services.orders import Draft, OrderService
from app.services.tariffs import TariffService

DEMO = [
    ("Тест Алишер", "+998900000001", "Тестовый адрес, дом 1", [(200, 300, "synthetic")]),
    (
        "Test Dilnoza",
        "+998900000002",
        "Test manzil, 2-uy",
        [(250, 400, "wool"), (150, 230, "silk")],
    ),
    ("Тест Мария", "+998900000003", "Тестовый адрес, дом 3", [(300, 500, "premium")]),
]


async def main() -> None:
    engine = create_engine(DbSettings().database_url.get_secret_value())
    sessions = create_sessionmaker(engine)
    service = OrderService(sessions)
    tariff = await TariffService(sessions).current()
    for i, (name, phone, address, carpets) in enumerate(DEMO, 1):
        draft = Draft(
            draft_id=uuid.uuid5(uuid.NAMESPACE_DNS, f"avrora-demo-{i}"),
            telegram_id=0,  # несуществующий получатель: клиентам ничего не уйдёт
            lang="uz" if i == 2 else "ru",
            name=name,
            phone=phone,
            address=address,
            pickup_date=config.now().date() + timedelta(days=i),
            pickup_slot="any",
            carpets=carpets,
        )
        order, created = await service.submit(draft, tariff)
        if created:
            # Отмечаем как доставленные, чтобы бот не слал демо-карточки в рабочий чат.
            async with sessions.begin() as s:
                await s.execute(
                    update(Order)
                    .where(Order.id == order.id)
                    .values(manager_notified_at=datetime.now())
                )
        print(f"№{order.id} {'создана' if created else 'уже есть'}")
    await engine.dispose()


if __name__ == "__main__":
    if "--yes" not in sys.argv:
        sys.exit("Добавит вымышленные заявки в БД из DATABASE_URL. Запустите с --yes.")
    asyncio.run(main())
