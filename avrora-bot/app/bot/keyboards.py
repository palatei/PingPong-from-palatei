from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from app.texts import LANG_BUTTONS, t


def inline(*rows: list[tuple[str, str]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=text, callback_data=data) for text, data in row]
            for row in rows
            if row
        ]
    )


def languages() -> InlineKeyboardMarkup:
    return inline([(title, f"lang:{code}") for code, title in LANG_BUTTONS.items()])


def main_menu(lang: str) -> InlineKeyboardMarkup:
    return inline(
        [(t(lang, "btn_order"), "menu:order")],
        [(t(lang, "btn_manager"), "menu:manager")],
        [(t(lang, "btn_lang"), "menu:lang")],
    )


def nav(lang: str) -> list[tuple[str, str]]:
    return [(t(lang, "btn_back"), "nav:back"), (t(lang, "btn_cancel"), "nav:cancel")]


def phone(lang: str) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=t(lang, "btn_share_phone"), request_contact=True)],
            [KeyboardButton(text=t(lang, "btn_back")), KeyboardButton(text=t(lang, "btn_cancel"))],
        ],
        resize_keyboard=True,
    )
