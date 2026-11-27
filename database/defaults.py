# database/defaults.py
from .engine import async_session
from .crud import set_setting, get_setting

DEFAULTS = {
    "about_text": (
        "✨ Наш салон красоты работает с 2020 года.\n"
        "Мы предлагаем широкий спектр услуг: стрижки, укладки, окрашивание, маникюр и многое другое.\n"
        "Наши мастера — профессионалы с многолетним опытом."
    ),
    "contacts_text": (
        "📞 Телефон: +7 (999) 123-45-67\n"
        "🕒 Часы работы: ежедневно с 9:00 до 20:00\n\n"
        "Мы в соцсетях:\n"
        "Instagram: @salon_example\n"
        "VK: vk.com/salon_example"
    ),
    "salon_address": "ул. Примерная, д. 1",   # ← добавили
}

async def init_defaults():
    async with async_session() as session:
        for key, value in DEFAULTS.items():
            existing = await get_setting(session, key)
            if not existing:
                await set_setting(session, key, value)