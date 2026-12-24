import re
from datetime import date

import pytest

from app.domain import parsing
from app.domain.pricing import (
    Tariff,
    estimate_price,
    format_area,
    is_cheaper_above_threshold,
    total_area_cm2,
)
from app.domain.statuses import Status, can_transition
from app.texts import LANGS

# Тариф 20 000 — только тестовое значение, не цена AVRORA.
RATE = Tariff(1, 150_000, 225_000, 20_000)
NO_RATE = Tariff(1, 150_000, 225_000, None)


@pytest.mark.parametrize(
    "area, with_rate, without_rate",
    [
        (10_000, 225_000, 225_000),
        (149_900, 225_000, 225_000),  # 14,99 м²
        (150_000, 225_000, 225_000),  # ровно 15 м²
        (150_001, 300_002, None),
        (200_000, 400_000, None),
    ],
)
def test_price_boundaries(area, with_rate, without_rate):
    assert estimate_price(area, RATE) == with_rate
    assert estimate_price(area, NO_RATE) == without_rate


def test_price_rounds_half_up_to_whole_sum():
    assert estimate_price(150_001, Tariff(1, 150_000, 225_000, 15_005)) == 225_077


def test_area_is_exact_sum():
    carpets = [(210, 310), (150, 230), (100, 40)]
    assert total_area_cm2(carpets) == 65_100 + 34_500 + 4_000
    assert format_area(150_001) == "15,0001"


def test_cheap_rate_warning():
    assert is_cheaper_above_threshold(Tariff(1, 150_000, 225_000, 14_999))
    assert not is_cheaper_above_threshold(Tariff(1, 150_000, 225_000, 15_000))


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
