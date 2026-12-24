import re
from dataclasses import replace
from datetime import date

import pytest

from app.domain import parsing
from app.domain.pricing import (
    Tariff,
    estimate_price,
    format_area,
    is_cheaper_above_threshold,
    rate_for,
    total_area_cm2,
)
from app.domain.statuses import Status, can_transition
from app.texts import LANGS

TARIFF = Tariff(
    1,
    150_000,
    225_000,
    {
        "synthetic": 15_000,
        "wool": 17_000,
        "silk": 20_000,
        "odor": 18_000,
        "express": 20_000,
        "premium": 25_000,
    },
    200_000,
    18_000,
)


@pytest.mark.parametrize(
    "carpets, price",
    [
        ([(200, 500, "premium")], 225_000),  # 10 м²: минимум для любого типа
        ([(300, 500, "wool")], 225_000),  # ровно 15 м²
        ([(100, 150_1, "synthetic")], 225_150),
        ([(400, 400, "wool")], 272_000),
        ([(500, 500, "synthetic")], 450_000),
        ([(400, 500, "synthetic")], 300_000),  # ровно 20 м²: обычная ставка
        ([(100, 2001, "synthetic")], 360_180),  # 20,01 м²: 18 000
        ([(500, 500, "silk")], 500_000),
        ([(400, 400, "synthetic"), (200, 200, "premium")], 340_000),
        ([(400, 400, "unknown")], None),
        ([(200, 200, "unknown")], 225_000),
    ],
)
def test_prices(carpets, price):
    assert estimate_price(carpets, TARIFF) == price


def test_every_category_rate():
    for category, rate in TARIFF.rates.items():
        assert estimate_price([(400, 500, category)], TARIFF) == 20 * rate


def test_big_carpet_rule_only_for_synthetic_and_wool():
    cheap = replace(TARIFF, rates={**TARIFF.rates, "silk": 10_000, "wool": 10_000})
    assert rate_for(250_000, "wool", cheap) == 18_000
    assert rate_for(250_000, "silk", cheap) == 10_000


def test_price_rounds_half_up_once():
    tariff = replace(TARIFF, rates={**TARIFF.rates, "synthetic": 15_005})
    assert estimate_price([(100, 1500, "synthetic"), (1, 1, "synthetic")], tariff) == 225_077


def test_area_is_exact_sum():
    carpets = [(210, 310), (150, 230), (100, 40)]
    assert total_area_cm2(carpets) == 65_100 + 34_500 + 4_000
    assert format_area(150_001) == "15,0001"


def test_cheap_rate_warning():
    assert not is_cheaper_above_threshold(TARIFF)
    assert is_cheaper_above_threshold(replace(TARIFF, rates={**TARIFF.rates, "wool": 14_999}))


@pytest.mark.parametrize(
    "text, expected",
    [
        ("2x3", [200, 300]),
        ("2,5 х 4", [250, 400]),
        ("2.5*4", [250, 400]),
        ("2 × 3", [200, 300]),
        ("2 3", [200, 300]),
        ("2м на 3м", [200, 300]),
        ("2,35 m x 1,2 m", [235, 120]),
        ("3", [300]),
        ("0,2x15", [20, 1500]),
    ],
)
def test_dimensions(text, expected):
    assert parsing.parse_dimensions(text) == expected


@pytest.mark.parametrize(
    "text, code",
    [
        ("abc", "format"),
        ("2x3x4", "format"),
        ("2, 3", "format"),
        ("", "format"),
        ("9" * 100, "format"),
        ("-2x3", "negative"),
        ("2x-3", "negative"),
        ("0x3", "zero"),
        ("0,1x3", "too_small"),
        ("2x16", "too_large"),
        ("2000x3000", "too_large"),
        ("2,555x3", "precision"),
    ],
)
def test_bad_dimensions(text, code):
    with pytest.raises(parsing.InputError) as error:
        parsing.parse_dimensions(text)
    assert error.value.code == code


def test_centimeters_are_suggested():
    with pytest.raises(parsing.CentimetersSuspected) as error:
        parsing.parse_dimensions("250x300")
    assert error.value.sides_cm == [250, 300]


@pytest.mark.parametrize(
    "text, expected",
    [
        ("90 123 45 67", "+998901234567"),
        ("998901234567", "+998901234567"),
        ("+998 (90) 123-45-67", "+998901234567"),
        ("+7 999 123 45 67", "+79991234567"),
    ],
)
def test_phone(text, expected):
    assert parsing.parse_phone(text) == expected


@pytest.mark.parametrize("text", ["123", "номер", "+998 90 123", "12345678901234567", "90+1234567"])
def test_bad_phone(text):
    with pytest.raises(parsing.InputError):
        parsing.parse_phone(text)


def test_dates():
    today = date(2026, 12, 20)
    assert parsing.parse_date("25.12", today) == date(2026, 12, 25)
    assert parsing.parse_date("05.01", today) == date(2027, 1, 5)
    for text, code in [
        ("31.02", "date_format"),
        ("завтра", "date_format"),
        ("01.12.2026", "date_past"),
        ("01.07", "date_far"),
    ]:
        with pytest.raises(parsing.InputError) as error:
            parsing.parse_date(text, today)
        assert error.value.code == code, text


def test_statuses():
    assert can_transition(Status.NEW, Status.CONFIRMED)
    assert can_transition(Status.READY, Status.CANCELLED)
    assert not can_transition(Status.NEW, Status.DELIVERED)
    assert not can_transition(Status.CANCELLED, Status.CONFIRMED)
    assert not can_transition(Status.DELIVERED, Status.CANCELLED)


def test_translations_match():
    ru, uz = LANGS["ru"], LANGS["uz"]
    assert ru.keys() == uz.keys()
    for key in ru:
        assert set(re.findall(r"{(\w+)}", ru[key])) == set(re.findall(r"{(\w+)}", uz[key])), key
