from app.texts import ru, uz

LANGS = {"ru": ru.TEXTS, "uz": uz.TEXTS}
CHOOSE_LANG = "Выберите язык / Tilni tanlang"
LANG_BUTTONS = {"ru": "🇷🇺 Русский", "uz": "🇺🇿 O‘zbekcha"}


def t(lang: str | None, key: str, **kwargs) -> str:
    text = LANGS.get(lang or "ru", ru.TEXTS)[key]
    return text.format(**kwargs) if kwargs else text
