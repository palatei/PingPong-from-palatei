from aiogram.fsm.state import State, StatesGroup


class Form(StatesGroup):
    dims = State()
    width = State()
    cm = State()
    kind = State()
    carpets = State()
    name = State()
    phone = State()
    address = State()
    day = State()
    date = State()
    slot = State()
    review = State()
    cancel = State()


class Staff(StatesGroup):
    price = State()
    search = State()


class Owner(StatesGroup):
    value = State()
    confirm = State()
