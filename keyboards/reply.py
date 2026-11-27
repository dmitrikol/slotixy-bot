from aiogram.types import ReplyKeyboardMarkup, KeyboardButton


def main_menu(is_master: bool = False, is_admin: bool = False) -> ReplyKeyboardMarkup:
    keyboard = [
        [KeyboardButton(text="📅 Записаться")],
        [KeyboardButton(text="📋 Мои записи")],
        [KeyboardButton(text="📜 История записей")],
        [
            KeyboardButton(text="ℹ️ О салоне"),
            KeyboardButton(text="📍 Контакты"),
        ],
    ]
    if is_master:
        keyboard.append([KeyboardButton(text="🔑 Кабинет мастера")])
    if is_admin:
        keyboard.append([KeyboardButton(text="🔧 Админ-панель")])

    return ReplyKeyboardMarkup(
        keyboard=keyboard,
        resize_keyboard=True,
        input_field_placeholder="Выберите действие"
    )


def cancel_only():
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="❌ Отмена")]],
        resize_keyboard=True,
    )