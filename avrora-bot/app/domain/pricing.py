"""Расчёт стоимости. Размеры в целых сантиметрах, площадь в см² — без погрешностей float."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

CM2_PER_M2 = 10_000
# Клиент выбирает для каждого ковра один вариант; услуга заменяет тариф типа.
CATEGORIES = ("synthetic", "wool", "silk", "odor", "express", "premium")
UNKNOWN = "unknown"
# Правило большого ковра действует только на первые две строки прайса.
BIG_CATEGORIES = frozenset({"synthetic", "wool"})


@dataclass(frozen=True)
class Tariff:
    id: int
    threshold_cm2: int  # до этой общей площади включительно действует min_price
    min_price: int
    rates: Mapping[str, int]  # сум за м² по вариантам
    big_threshold_cm2: int  # ковёр из BIG_CATEGORIES больше этой площади — не дешевле big_rate
    big_rate: int


def total_area_cm2(carpets: Iterable[Sequence]) -> int:
    return sum(length * width for length, width, *_ in carpets)


def rate_for(area_cm2: int, category: str, tariff: Tariff) -> int | None:
    rate = tariff.rates.get(category)
    if rate is None:
        return None
    big = category in BIG_CATEGORIES and area_cm2 > tariff.big_threshold_cm2
    return max(rate, tariff.big_rate) if big else rate


def estimate_price(carpets: Sequence[Sequence], tariff: Tariff) -> int | None:
    """carpets — (длина_см, ширина_см, вариант).

    До порога включительно — минимальная цена, выше — сумма «площадь × ставка».
    None означает, что цену должен уточнить менеджер (тип ковра неизвестен).
    """
    area = total_area_cm2(carpets)
    if area <= 0:
        raise ValueError("area must be positive")
    if area <= tariff.threshold_cm2:
        return tariff.min_price
    total = 0
    for length, width, category in carpets:
        rate = rate_for(length * width, category, tariff)
        if rate is None:
            return None
        total += length * width * rate
    # Округление до целого сума один раз, половина — вверх.
    return (total + CM2_PER_M2 // 2) // CM2_PER_M2


def is_cheaper_above_threshold(tariff: Tariff) -> bool:
    """True, если сразу после порога заказ может выйти дешевле минимальной цены."""
    return min(tariff.rates.values()) * tariff.threshold_cm2 < tariff.min_price * CM2_PER_M2


def format_meters(cm: int) -> str:
    return f"{cm / 100:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def format_area(area_cm2: int) -> str:
    return f"{area_cm2 / CM2_PER_M2:.4f}".rstrip("0").rstrip(".").replace(".", ",")


def format_sum(value: int) -> str:
    return f"{value:,}".replace(",", " ")
