# handlers/booking.py
from aiogram import Router, F
from database.crud import is_admin
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.filters import Command
from collections import defaultdict
from html import escape
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime, timedelta
from config import ADMINS

from database.crud import (
    is_admin,
    get_services,
    get_service_by_id,
    get_available_masters,
    create_appointment,
    get_client_appointments,
    cancel_appointment,
    get_appointment_by_id,
    get_setting,
    is_master as check_is_master,
    add_log,                         # ← функция логирования
    get_client_all_appointments,     # ← история
)
from keyboards.inline import services_keyboard, times_keyboard, my_appointments_keyboard
from keyboards.reply import main_menu, cancel_only
from services.availability import generate_all_start_times
from services.messages import format_confirmation, format_datetime_ru, format_date_ru, NOMINATIVE_MONTHS
from aiogram_calendar import SimpleCalendar, SimpleCalendarCallback
from handlers.admin import get_user_display


class BookingStates(StatesGroup):
    choosing_service = State()
    choosing_date = State()
    choosing_time = State()
    waiting_name = State()
    waiting_phone = State()


class RescheduleStates(StatesGroup):
    waiting_for_new_date = State()
    waiting_for_new_time = State()


router = Router()


# ======================== ВСПОМОГАТЕЛЬНАЯ ФУНКЦИЯ ========================
async def get_main_menu_keyboard(session: AsyncSession, user_id: int):
    """Возвращает ReplyKeyboardMarkup с кнопкой «Кабинет мастера», если пользователь — мастер."""
    master = await check_is_master(session, user_id)
    admin = is_admin(user_id)
    return main_menu(is_master=master, is_admin=admin)


# ======================== ГЛАВНОЕ МЕНЮ ========================
@router.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext, session: AsyncSession):
    await state.clear()
    await message.answer(
        "Добро пожаловать в наш салон красоты! ✨\n"
        "Выберите действие в меню ниже.",
        reply_markup=await get_main_menu_keyboard(session, message.from_user.id),
    )


@router.message(F.text == "📅 Записаться")
async def book_appointment(message: Message, state: FSMContext, session: AsyncSession):
    await state.clear()
    services = await get_services(session)
    if not services:
        await message.answer("Нет доступных услуг.", reply_markup=await get_main_menu_keyboard(session, message.from_user.id))
        return
    await message.answer("Выберите услугу:", reply_markup=services_keyboard(services))
    await state.set_state(BookingStates.choosing_service)


@router.message(F.text == "📋 Мои записи")
async def my_appointments(message: Message, session: AsyncSession):
    appointments = await get_client_appointments(session, message.from_user.id)  # только confirmed
    if not appointments:
        await message.answer("У вас нет предстоящих записей.",
                             reply_markup=await get_main_menu_keyboard(session, message.from_user.id))
        return

    for app in appointments:
        text = (
            f"🕒 <b>Запись №{app.id}</b>\n"
            f"🛠 {app.service.name}\n"
            f"👤 Мастер: {app.master.name}\n"
            f"📅 {format_datetime_ru(app.start_time)}\n"
            f"⏳ Длительность: {app.service.duration} мин.\n"
            f"💰 Цена: {app.service.price} ₽\n"
        )
        await message.answer(
            text,
            reply_markup=my_appointments_keyboard(app.id),
            parse_mode="HTML"
        )

    await message.answer("Действия с записями доступны по кнопкам выше.",
                         reply_markup=await get_main_menu_keyboard(session, message.from_user.id))

@router.message(F.text == "📜 История записей")
async def appointment_history(message: Message, session: AsyncSession):
    appointments = await get_client_all_appointments(session, message.from_user.id, limit=100)
    if not appointments:
        await message.answer("У вас пока нет истории записей.",
                             reply_markup=await get_main_menu_keyboard(session, message.from_user.id))
        return

    # Группируем записи по месяцу и году
    grouped = defaultdict(list)
    for app in appointments:
        month_year = (app.start_time.year, app.start_time.month)
        grouped[month_year].append(app)

    # Сортируем группы по убыванию (сначала свежие)
    sorted_groups = sorted(grouped.items(), key=lambda x: (x[0][0], x[0][1]), reverse=True)

    status_emoji = {'confirmed': '🕒', 'completed': '✅', 'cancelled': '❌'}
    status_text = {'confirmed': 'ожидается', 'completed': 'выполнена', 'cancelled': 'отменена'}

    for (year, month), apps in sorted_groups:
        month_name = NOMINATIVE_MONTHS[month]          # <-- Именительный падеж
        header = f"<b>{month_name} {year}</b>"         # <-- Жирное выделение
        lines = [header]
        for app in apps:
            emoji = status_emoji.get(app.status, '❓')
            status = status_text.get(app.status, app.status)
            lines.append(
                f"{emoji} {app.service.name} — {format_datetime_ru(app.start_time)} ({app.master.name}, {status})"
            )
        msg_text = "\n".join(lines)
        if len(msg_text) > 4000:
            for i in range(0, len(msg_text), 4000):
                await message.answer(msg_text[i:i+4000], parse_mode="HTML")
        else:
            await message.answer(msg_text, parse_mode="HTML")

    await message.answer("Это ваша полная история.",
                         reply_markup=await get_main_menu_keyboard(session, message.from_user.id))

@router.message(F.text == "ℹ️ О салоне")
async def about_salon(message: Message, session: AsyncSession):
    text = await get_setting(session, "about_text", default="Информация о салоне пока не добавлена.")
    await message.answer(text, reply_markup=await get_main_menu_keyboard(session, message.from_user.id), disable_web_page_preview=True)


@router.message(F.text == "📍 Контакты")
async def contacts(message: Message, session: AsyncSession):
    base_text = await get_setting(session, "contacts_text", default="Контакты не указаны.")
    address = await get_setting(session, "salon_address", default="")

    lines = base_text.split("\n")
    # Убираем старую строку с адресом, если она есть
    lines = [line for line in lines if not line.startswith("📍 Адрес:")]
    if address:
        result = f"📍 Адрес: {address}\n" + "\n".join(lines)
    else:
        result = "\n".join(lines)

    await message.answer(result, reply_markup=await get_main_menu_keyboard(session, message.from_user.id), disable_web_page_preview=True)


@router.message(F.text == "❌ Отмена")
async def cancel_action(message: Message, state: FSMContext, session: AsyncSession):
    await state.clear()
    await message.answer("Действие отменено.", reply_markup=await get_main_menu_keyboard(session, message.from_user.id))


# ======================== ЦЕПОЧКА БРОНИРОВАНИЯ ========================
@router.callback_query(BookingStates.choosing_service, F.data.startswith("service_"))
async def service_chosen(callback: CallbackQuery, state: FSMContext, session: AsyncSession):
    service_id = int(callback.data.split("_")[1])
    await state.update_data(service_id=service_id)
    calendar = SimpleCalendar()
    await callback.message.answer("Выберите дату:", reply_markup=await calendar.start_calendar())
    await state.set_state(BookingStates.choosing_date)
    await callback.answer()


@router.callback_query(BookingStates.choosing_date, SimpleCalendarCallback.filter())
async def date_chosen(
    callback: CallbackQuery,
    callback_data: SimpleCalendarCallback,
    state: FSMContext,
    session: AsyncSession,
):
    calendar = SimpleCalendar()
    selected, date = await calendar.process_selection(callback, callback_data)
    if selected:
        await state.update_data(date=date)
        data = await state.get_data()
        service = await get_service_by_id(session, data["service_id"])
        # Генерируем слоты, но не раньше текущего момента (для сегодняшней даты)
        slots = generate_all_start_times(date, min_start=datetime.now())
        available = []
        for start in slots:
            masters = await get_available_masters(session, service.id, start, service.duration)
            if masters:
                available.append(start)
        if not available:
            await callback.message.answer("На эту дату свободного времени нет. Выберите другую дату.")
            await callback.message.answer("Выберите дату:", reply_markup=await calendar.start_calendar())
            return
        await callback.message.answer("Выберите время:", reply_markup=times_keyboard(available))
        await state.set_state(BookingStates.choosing_time)


@router.callback_query(BookingStates.choosing_time, F.data.startswith("time_"))
async def time_chosen(callback: CallbackQuery, state: FSMContext):
    start_str = callback.data.split("_", 1)[1]
    start_time = datetime.fromisoformat(start_str)

    # Проверка, что время не прошло
    if start_time < datetime.now():
        await callback.answer("Нельзя записаться на прошедшее время.", show_alert=True)
        return

    await state.update_data(start_time=start_time)
    await callback.message.answer("Введите ваше имя:", reply_markup=cancel_only())
    await state.set_state(BookingStates.waiting_name)
    await callback.answer()


@router.message(BookingStates.waiting_name)
async def name_entered(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not name or len(name) > 100:
        await message.answer("Пожалуйста, введите имя (до 100 символов).", reply_markup=cancel_only())
        return
    await state.update_data(client_name=name)
    await message.answer("Введите контактный телефон:", reply_markup=cancel_only())
    await state.set_state(BookingStates.waiting_phone)


@router.message(BookingStates.waiting_phone)
async def phone_entered(message: Message, state: FSMContext, session: AsyncSession):
    phone = (message.text or "").strip()
    if not phone or len(phone) > 30:
        await message.answer("Пожалуйста, введите телефон (до 30 символов).", reply_markup=cancel_only())
        return
    await state.update_data(client_phone=phone)
    data = await state.get_data()
    service = await get_service_by_id(session, data["service_id"])
    masters = await get_available_masters(session, service.id, data["start_time"], service.duration)
    if not masters:
        await message.answer(
            "К сожалению, за выбранное время запись уже недоступна. Попробуйте снова.",
            reply_markup=await get_main_menu_keyboard(session, message.from_user.id),
        )
        await state.clear()
        return
    master = masters[0]
    end_time = data["start_time"] + timedelta(minutes=service.duration)
    await create_appointment(
        session,
        client_id=message.from_user.id,
        master_id=master.id,
        service_id=service.id,
        start=data["start_time"],
        end=end_time,
        client_name=data["client_name"],
        client_phone=data["client_phone"],
        client_username=message.from_user.username,   # ← добавлено
    )
    text = format_confirmation(service, master, data["start_time"])
    await message.answer(text, parse_mode="HTML", reply_markup=await get_main_menu_keyboard(session, message.from_user.id))

    # Уведомление мастеру с кнопкой "Написать клиенту"
    if master.telegram_id:
        try:
            kb = InlineKeyboardBuilder()
            kb.button(text="💬 Написать клиенту", url=f"tg://user?id={message.from_user.id}")
            await message.bot.send_message(
                master.telegram_id,
                f"Новая запись!\nУслуга: {service.name}\nКлиент: {escape(data['client_name'])}\n"
                f"Дата: {format_datetime_ru(data['start_time'])}",
                reply_markup=kb.as_markup()
            )
        except Exception:
            pass

    # Оповещаем администраторов (кроме самого мастера, если он админ)
    for admin_id in ADMINS:
        if admin_id == master.telegram_id:
            continue
        try:
            kb = InlineKeyboardBuilder()
            kb.button(text="💬 Написать клиенту", url=f"tg://user?id={message.from_user.id}")
            await message.bot.send_message(
                admin_id,
                f"🆕 Новая запись!\n"
                f"🛠 {service.name}\n"
                f"👤 Клиент: {escape(data['client_name'])}\n"
                f"👤 Мастер: {master.name}\n"
                f"📅 {format_datetime_ru(data['start_time'])}",
                reply_markup=kb.as_markup()
            )
        except Exception:
            pass
        # Логируем запись с красивым именем
    user_name = get_user_display(message.from_user)
    await add_log(session, message.from_user.id, user_name,
              'client_booked', f"{service.name} к {master.name} на {format_datetime_ru(data['start_time'])}")
    await state.clear()


# ======================== ОТМЕНА ЗАПИСИ ========================
@router.callback_query(F.data.startswith("cancel_app_"))
async def cancel_appointment_handler(callback: CallbackQuery, session: AsyncSession):
    app_id = int(callback.data.split("_")[2])
    appointment = await get_appointment_by_id(session, app_id)
    if not appointment or appointment.client_id != callback.from_user.id:
        await callback.answer("Запись не найдена.", show_alert=True)
        return
    if appointment.status != 'confirmed':
        await callback.answer("Эту запись уже нельзя отменить.", show_alert=True)
        return
    success = await cancel_appointment(session, app_id)
    if success:
        await callback.message.edit_text(
            callback.message.text + "\n\n❌ Запись отменена.",
            parse_mode="HTML",
        )

        # Уведомляем мастера с кнопкой "Написать клиенту"
        if appointment and appointment.master.telegram_id:
            try:
                kb = InlineKeyboardBuilder()
                kb.button(text="💬 Написать клиенту", url=f"tg://user?id={appointment.client_id}")
                await callback.bot.send_message(
                    appointment.master.telegram_id,
                    f"❌ Клиент отменил запись:\n"
                    f"🛠 {appointment.service.name}\n"
                    f"👤 {escape(appointment.client_name)}\n"
                    f"📅 {format_datetime_ru(appointment.start_time)}",
                    reply_markup=kb.as_markup()
                )
            except Exception:
                pass

        # Оповещаем администраторов, кроме мастера (если он админ)
        master_tg = appointment.master.telegram_id
        for admin_id in ADMINS:
            if admin_id == master_tg:
                continue
            try:
                kb = InlineKeyboardBuilder()
                kb.button(text="💬 Написать клиенту", url=f"tg://user?id={appointment.client_id}")
                await callback.bot.send_message(
                    admin_id,
                    f"❌ Клиент отменил запись:\n"
                    f"🛠 {appointment.service.name}\n"
                    f"👤 Клиент: {escape(appointment.client_name)}\n"
                    f"👤 Мастер: {appointment.master.name}\n"
                    f"📅 {format_datetime_ru(appointment.start_time)}",
                    reply_markup=kb.as_markup()
                )
            except Exception:
                pass

        # Логируем отмену
        user_name = get_user_display(callback.from_user)
        await add_log(session, callback.from_user.id, user_name,
                      'client_cancelled', f"Запись №{app_id} ({appointment.service.name}) отменена клиентом")

        await callback.answer("Запись отменена.", show_alert=False)
    else:
        await callback.answer("Не удалось отменить запись.", show_alert=True)


# ======================== ПЕРЕНОС ЗАПИСИ ========================
@router.callback_query(F.data.startswith("reschedule_app_"))
async def reschedule_start(callback: CallbackQuery, state: FSMContext, session: AsyncSession):
    app_id = int(callback.data.split("_")[2])
    appointment = await get_appointment_by_id(session, app_id)
    if (not appointment
            or appointment.client_id != callback.from_user.id
            or appointment.status != 'confirmed'):
        await callback.answer("Запись не найдена или уже отменена.", show_alert=True)
        return
    await state.update_data(
        old_appointment_id=app_id,
        old_service_id=appointment.service_id,
        old_client_name=appointment.client_name,
        old_client_phone=appointment.client_phone,
    )
    calendar = SimpleCalendar()
    await callback.message.answer("Выберите новую дату:", reply_markup=await calendar.start_calendar())
    await state.set_state(RescheduleStates.waiting_for_new_date)
    await callback.answer()


@router.callback_query(RescheduleStates.waiting_for_new_date, SimpleCalendarCallback.filter())
async def reschedule_date_chosen(
    callback: CallbackQuery,
    callback_data: SimpleCalendarCallback,
    state: FSMContext,
    session: AsyncSession,
):
    calendar = SimpleCalendar()
    selected, date = await calendar.process_selection(callback, callback_data)
    if selected:
        await state.update_data(new_date=date)
        data = await state.get_data()
        service = await get_service_by_id(session, data["old_service_id"])
        slots = generate_all_start_times(date, min_start=datetime.now())
        available = []
        for start in slots:
            masters = await get_available_masters(session, service.id, start, service.duration)
            if masters:
                available.append(start)
        if not available:
            await callback.message.answer("На эту дату свободного времени нет. Выберите другую.")
            await callback.message.answer("Выберите дату:", reply_markup=await calendar.start_calendar())
            return
        await callback.message.answer("Выберите новое время:", reply_markup=times_keyboard(available))
        await state.set_state(RescheduleStates.waiting_for_new_time)


@router.callback_query(RescheduleStates.waiting_for_new_time, F.data.startswith("time_"))
async def reschedule_time_chosen(callback: CallbackQuery, state: FSMContext, session: AsyncSession):
    start_str = callback.data.split("_", 1)[1]
    new_start = datetime.fromisoformat(start_str)
    if new_start < datetime.now():
        await callback.answer("Нельзя перенести на прошедшее время.", show_alert=True)
        return

    data = await state.get_data()
    old_app_id = data["old_appointment_id"]
    service = await get_service_by_id(session, data["old_service_id"])

    old_app = await get_appointment_by_id(session, old_app_id)
    if not old_app:
        await callback.answer("Старая запись не найдена.", show_alert=True)
        await state.clear()
        return

    old_start = old_app.start_time
    old_master_name = old_app.master.name

    masters = await get_available_masters(session, service.id, new_start, service.duration)
    if not masters:
        await callback.message.answer("На это время больше нет свободных мастеров.")
        await state.clear()
        return
    master = masters[0]

    # Отменяем старую запись
    await cancel_appointment(session, old_app_id)

    end_time = new_start + timedelta(minutes=service.duration)
    await create_appointment(
        session,
        client_id=callback.from_user.id,
        master_id=master.id,
        service_id=service.id,
        start=new_start,
        end=end_time,
        client_name=data.get("old_client_name", ""),
        client_phone=data.get("old_client_phone", ""),
        client_username=callback.from_user.username,
    )

    text = format_confirmation(service, master, new_start)
    await callback.message.answer(
        "✅ Запись успешно перенесена!\n\n" + text,
        parse_mode="HTML",
        reply_markup=await get_main_menu_keyboard(session, callback.from_user.id),
    )

    # Уведомление новому мастеру с кнопкой "Написать клиенту"
    if master.telegram_id:
        try:
            kb = InlineKeyboardBuilder()
            kb.button(text="💬 Написать клиенту", url=f"tg://user?id={callback.from_user.id}")
            await callback.message.bot.send_message(
                master.telegram_id,
                f"Перенос записи!\nУслуга: {service.name}\nКлиент: {escape(data['old_client_name'])}\n"
                f"Новая дата: {format_datetime_ru(new_start)}",
                reply_markup=kb.as_markup()
            )
        except Exception:
            pass

    # Оповещаем администраторов, кроме нового мастера (если он админ)
    new_master_tg = master.telegram_id
    for admin_id in ADMINS:
        if admin_id == new_master_tg:
            continue
        try:
            kb = InlineKeyboardBuilder()
            kb.button(text="💬 Написать клиенту", url=f"tg://user?id={callback.from_user.id}")
            await callback.message.bot.send_message(
                admin_id,
                f"🔄 Клиент перенёс запись:\n"
                f"🛠 {service.name}\n"
                f"👤 Клиент: {escape(data['old_client_name'])}\n"
                f"👤 Старый мастер: {old_master_name}\n"
                f"📅 Старая дата: {format_datetime_ru(old_start)}\n"
                f"👤 Новый мастер: {master.name}\n"
                f"📅 Новая дата: {format_datetime_ru(new_start)}",
                reply_markup=kb.as_markup()
            )
        except Exception:
            pass
    user_name = get_user_display(callback.from_user)
    await add_log(session, callback.from_user.id, user_name,
              'client_rescheduled', f"{service.name} с {format_datetime_ru(old_start)} на {format_datetime_ru(new_start)} (мастер {master.name})")        

    await state.clear()
    await callback.answer()