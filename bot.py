import asyncio
from config import BOT_TOKEN, PROXY_URL
from aiogram import Bot, Dispatcher
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.client.default import DefaultBotProperties
from database.engine import init_db, async_session
from database.defaults import init_defaults
from handlers import booking, admin, master
from aiogram import BaseMiddleware
from typing import Callable, Dict, Any, Awaitable
from aiogram.types import Update
from apscheduler.schedulers.asyncio import AsyncIOScheduler


class DBSessionMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[Update, Dict[str, Any]], Awaitable[Any]],
        event: Update,
        data: Dict[str, Any],
    ) -> Any:
        async with async_session() as session:
            data["session"] = session
            return await handler(event, data)


async def main():
    await init_db()
    await init_defaults()

    if not BOT_TOKEN:
        raise ValueError("BOT_TOKEN не найден! Проверьте файл .env")

    # Подключение к Telegram. Если в .env задан PROXY_URL — идём через прокси,
    # иначе напрямую (при нестабильной сети без прокси бот будет «задумываться»).
    session = AiohttpSession(proxy=PROXY_URL) if PROXY_URL else None
    print(f"Bot started. Proxy: {PROXY_URL or 'none'}", flush=True)
    bot = Bot(
        token=BOT_TOKEN,
        session=session,
        default=DefaultBotProperties(parse_mode="HTML"),
    )
    dp = Dispatcher(storage=MemoryStorage())
    dp.update.outer_middleware(DBSessionMiddleware())

    # Роутеры
    dp.include_router(admin.router)
    dp.include_router(booking.router)
    dp.include_router(master.router)

    # Планировщик напоминаний
    scheduler = AsyncIOScheduler()
    from services.notifications import send_reminders

    async def reminder_job():
        async with async_session() as db_session:
            await send_reminders(bot, db_session)

    scheduler.add_job(reminder_job, "interval", minutes=5)
    scheduler.start()

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())