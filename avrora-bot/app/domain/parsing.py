"""Разбор и проверка пользовательского ввода."""

import re
from datetime import date, timedelta
from decimal import Decimal

MIN_SIDE_CM = 20
MAX_SIDE_CM = 1500
MAX_CARPETS = 20
MAX_DAYS_AHEAD = 60


class InputError(ValueError):
    """code — ключ текста ошибки."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class CentimetersSuspected(InputError):
    def __init__(self, sides_cm: list[int]):
        super().__init__("cm")
        self.sides_cm = sides_cm


_NUM = r"(\d+(?:[.,]\d+)?)"
_UNIT = r"(?:\s*(?:метр(?:а|ов)?|metr|м|m)\.?)?"
_SEP = r"(?:\s*[xх×*]\s*|\s+(?:на|by)\s+|\s+)"
_DIMS_RE = re.compile(rf"^\s*{_NUM}{_UNIT}(?:{_SEP}{_NUM}{_UNIT})?\s*$", re.IGNORECASE)


def parse_dimensions(text: str) -> list[int]:
    """Возвращает [длина] или [длина, ширина] в сантиметрах."""
    if re.search(r"(^|[\sxх×*])[-−]\s*\d", text):
        raise InputError("negative")
    match = _DIMS_RE.match(text) if len(text) <= 40 else None
    if not match:
        raise InputError("format")
    values = [Decimal(g.replace(",", ".")) for g in match.groups() if g]
    if any(v == 0 for v in values):
        raise InputError("zero")
    if any(v > MAX_SIDE_CM / 100 for v in values):
        # Похоже на сантиметры: 250x300.
        if all(v == v.to_integral_value() and MIN_SIDE_CM <= v <= MAX_SIDE_CM for v in values):
            raise CentimetersSuspected([int(v) for v in values])
        raise InputError("too_large")
    if any(v * 100 != (v * 100).to_integral_value() for v in values):
        raise InputError("precision")
    sides = [int(v * 100) for v in values]
    if any(s < MIN_SIDE_CM for s in sides):
        raise InputError("too_small")
    return sides


def parse_phone(text: str, *, from_contact: bool = False) -> str:
    cleaned = re.sub(r"[\s\-().]", "", text)
    if from_contact and not cleaned.startswith("+"):
        cleaned = "+" + cleaned
    if not re.fullmatch(r"\+?\d+", cleaned):
        raise InputError("phone")
    digits = cleaned.lstrip("+")
    if cleaned.startswith("+"):
        if digits.startswith("998"):
            if len(digits) == 12:
                return cleaned
        elif 10 <= len(digits) <= 15:
            return cleaned
    elif len(digits) == 9:
        return "+998" + digits
    elif len(digits) == 12 and digits.startswith("998"):
        return "+" + digits
    raise InputError("phone")


def parse_name(text: str) -> str:
    name = " ".join(text.split())
    if not 2 <= len(name) <= 64 or not any(c.isalpha() for c in name):
        raise InputError("name")
    return name


def parse_address(text: str) -> str:
    address = " ".join(text.split())
    if not 5 <= len(address) <= 300 or not any(c.isalpha() for c in address):
        raise InputError("address")
    return address


def parse_date(text: str, today: date) -> date:
    match = re.fullmatch(r"\s*(\d{1,2})[./\-](\d{1,2})(?:[./\-](\d{4}))?\s*", text)
    if not match:
        raise InputError("date_format")
    day, month, year = int(match[1]), int(match[2]), match[3]
    years = [int(year)] if year else [today.year, today.year + 1]
    result = None
    for candidate_year in years:
        try:
            candidate = date(candidate_year, month, day)
        except ValueError:
            continue
        if candidate >= today:
            result = candidate
            break
        result = result or candidate
    if result is None:
        raise InputError("date_format")
    if result < today:
        raise InputError("date_past")
    if result > today + timedelta(days=MAX_DAYS_AHEAD):
        raise InputError("date_far")
    return result


def parse_money(text: str, *, minimum: int = 1_000, maximum: int = 100_000_000) -> int:
    cleaned = re.sub(r"[\s_.,']", "", text)
    if not re.fullmatch(r"\d{1,12}", cleaned) or not minimum <= int(cleaned) <= maximum:
        raise InputError("money")
    return int(cleaned)
