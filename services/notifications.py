# services/notifications.py
from aiogram import Bot
from sqlalchemy.ext.asyncio import AsyncSession
from database.crud import get_setting, get_appointments_for_reminder, mark_reminder_sent
from services.messages import format_datetime_ru

async def send_reminders(bot: Bot, session: AsyncSession):
    """Проверяет и отправляет напоминания за 24 часа и за 1 час."""
    # Получаем актуальный адрес из настроек
    address = await get_setting(session, "salon_address", default="")
    address_line = f"📍 {address}" if address else "📍 Ждём вас!"

    for hours, field in [(24, 'reminder_24h_sent'), (1, 'reminder_1h_sent')]:
        appointments = await get_appointments_for_reminder(session, hours, field)
        for app in appointments:
            client_text = (
                f"⏰ Напоминаем, что у вас запись через <b>{hours} ч.</b>\n"
                f"🛠 {app.service.name}\n"
                f"👤 Мастер: {app.master.name}\n"
                f"📅 {format_datetime_ru(app.start_time)}\n"
                f"{address_line}"
            )
            try:
                await bot.send_message(app.client_id, client_text, parse_mode="HTML")
            except Exception:
                pass

            await mark_reminder_sent(session, app.id, field)

    await session.commit()