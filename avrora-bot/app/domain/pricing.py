"""Расчёт стоимости. Размеры в целых сантиметрах, площадь в см² — без погрешностей float."""

from collections.abc import Iterable
from dataclasses import dataclass

CM2_PER_M2 = 10_000


@dataclass(frozen=True)
class Tariff:
    id: int
    threshold_cm2: int
    min_price: int
    price_per_m2: int | None  # None — тариф ещё не задан


def total_area_cm2(carpets: Iterable[tuple[int, int]]) -> int:
    return sum(length * width for length, width in carpets)


def estimate_price(area_cm2: int, tariff: Tariff) -> int | None:
    """До порога включительно — минимальная цена, выше — вся площадь × тариф.

    None означает, что цену должен уточнить менеджер.
    """
    if area_cm2 <= 0:
        raise ValueError("area must be positive")
    if area_cm2 <= tariff.threshold_cm2:
        return tariff.min_price
    if tariff.price_per_m2 is None:
        return None
    # Округление до целого сума, половина — вверх.
    return (area_cm2 * tariff.price_per_m2 + CM2_PER_M2 // 2) // CM2_PER_M2


def is_cheaper_above_threshold(tariff: Tariff) -> bool:
    """True, если сразу после порога заказ выйдет дешевле минимальной цены."""
    if tariff.price_per_m2 is None:
        return False
    return tariff.price_per_m2 * tariff.threshold_cm2 < tariff.min_price * CM2_PER_M2


def format_meters(cm: int) -> str:
    return f"{cm / 100:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def format_area(area_cm2: int) -> str:
    return f"{area_cm2 / CM2_PER_M2:.4f}".rstrip("0").rstrip(".").replace(".", ",")


def format_sum(value: int) -> str:
    return f"{value:,}".replace(",", " ")
