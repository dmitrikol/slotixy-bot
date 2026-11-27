# handlers/master.py
import calendar
from datetime import date, datetime
from html import escape
from aiogram_calendar import SimpleCalendar
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from sqlalchemy.ext.asyncio import AsyncSession
from aiogram.utils.keyboard import InlineKeyboardBuilder
from handlers.admin import get_user_display
from sqlalchemy.orm import selectinload
from services.messages import format_datetime_ru, NOMINATIVE_MONTHS
from database.models import Appointment
from config import ADMINS
from database.crud import (
    add_log,
    get_master_by_telegram_id,
    get_master_appointments,
    complete_appointment,
    cancel_appointment,
    get_master_busy_dates,
    get_master_appointments_by_date,
    get_appointment_by_id,
    get_master_schedule,
    is_master,
)

router = Router()


class MasterCabinetStates(StatesGroup):
    main = State()

class MasterCalendarStates(StatesGroup):
    viewing_calendar = State()    


# ---------------------- ВХОД В КАБИНЕТ ----------------------
@router.message(F.text == "🔑 Кабинет мастера")
async def master_cabinet(message: Message, state: FSMContext, session: AsyncSession):
    if not await is_master(session, message.from_user.id):
        await message.answer("У вас нет доступа к кабинету мастера.")
        return

    await state.clear()
    builder = InlineKeyboardBuilder()
    builder.button(text="📋 Мои записи", callback_data="master_appointments")
    builder.button(text="🗓 Моё расписание", callback_data="master_schedule")
    builder.button(text="📅 График (календарь)", callback_data="master_calendar")
    builder.adjust(1)
    await message.answer("🔑 Кабинет мастера", reply_markup=builder.as_markup())
    await state.set_state(MasterCabinetStates.main)


# ---------------------- ПРОСМОТР ЗАПИСЕЙ ----------------------
@router.callback_query(MasterCabinetStates.main, F.data == "master_appointments")
async def show_master_appointments(callback: CallbackQuery, session: AsyncSession):
    master = await get_master_by_telegram_id(session, callback.from_user.id)
    if not master:
        await callback.answer("Мастер не найден.", show_alert=True)
        return

    appointments = await get_master_appointments(session, master.id, only_confirmed=True)
    if not appointments:
        builder = InlineKeyboardBuilder()
        builder.button(text="↩️ Назад", callback_data="back_to_master_main")
        await callback.message.edit_text("Нет предстоящих записей.", reply_markup=builder.as_markup())
        await callback.answer()
        return

    # Заголовок
    builder = InlineKeyboardBuilder()
    builder.button(text="↩️ Назад", callback_data="back_to_master_main")
    await callback.message.edit_text("📅 <b>Предстоящие записи:</b>", reply_markup=builder.as_markup(), parse_mode="HTML")

    # Карточки записей
    for app in appointments:
        text = (
            f"🕒 {format_datetime_ru(app.start_time)}\n"
            f"🛠 {app.service.name}\n"
            f"👤 Клиент: {escape(app.client_name)}\n"
            f"📞 {escape(app.client_phone)}\n"
        )
        kb = InlineKeyboardBuilder()
        kb.button(text="✅ Выполнить", callback_data=f"complete_{app.id}")
        kb.button(text="❌ Отменить", callback_data=f"cancel_{app.id}")
        # Кнопка для связи с клиентом (открывает диалог в Telegram)
        kb.button(text="💬 Написать", url=f"tg://user?id={app.client_id}")
        kb.adjust(3)  # три кнопки в ряд
        await callback.message.answer(text, reply_markup=kb.as_markup(), parse_mode="HTML")

    await callback.answer()


# ---------------------- ВЫПОЛНЕНИЕ ЗАПИСИ ----------------------
@router.callback_query(F.data.startswith("complete_"))
async def complete_appointment_handler(callback: CallbackQuery, session: AsyncSession):
    app_id = int(callback.data.split("_")[1])
    app = await get_appointment_by_id(session, app_id)
    if (not app or not app.master
            or app.master.telegram_id != callback.from_user.id):
        await callback.answer("Запись не найдена.", show_alert=True)
        return
    success = await complete_appointment(session, app_id)
    if success:
        new_text = callback.message.text + "\n✅ <b>Выполнено</b>"
        await callback.message.edit_text(new_text, parse_mode="HTML")

        # Оповещаем администраторов, кроме мастера, выполнившего запись
        app = await get_appointment_by_id(session, app_id)
        if app:
            master_tg = app.master.telegram_id
            for admin_id in ADMINS:
                if admin_id == master_tg:
                    continue
                try:
                    kb = InlineKeyboardBuilder()
                    kb.button(text="💬 Написать клиенту", url=f"tg://user?id={app.client_id}")
                    await callback.bot.send_message(
                        admin_id,
                        f"✅ Мастер выполнил запись:\n"
                        f"🛠 {app.service.name}\n"
                        f"👤 Клиент: {escape(app.client_name)}\n"
                        f"👤 Мастер: {app.master.name}\n"
                        f"📅 {format_datetime_ru(app.start_time)}",
                        reply_markup=kb.as_markup()
                    )
                except Exception:
                    pass

        user_name = get_user_display(callback.from_user)
        await add_log(session, callback.from_user.id, user_name,
              'master_completed', f"Запись №{app_id} ({app.service.name}) выполнена")

        await callback.answer("Запись отмечена как выполненная.")
        
    else:
        await callback.answer("Не удалось завершить запись.", show_alert=True)


# ---------------------- ОТМЕНА ЗАПИСИ МАСТЕРОМ ----------------------
@router.callback_query(F.data.startswith("cancel_"))
async def cancel_appointment_by_master_handler(callback: CallbackQuery, session: AsyncSession):
    app_id = int(callback.data.split("_")[1])

    appointment = await session.get(
        Appointment,
        app_id,
        options=[selectinload(Appointment.service), selectinload(Appointment.master)]
    )
    if not appointment:
        await callback.answer("Запись не найдена.", show_alert=True)
        return
    if not appointment.master or appointment.master.telegram_id != callback.from_user.id:
        await callback.answer("Запись не найдена.", show_alert=True)
        return

    client_id = appointment.client_id
    service_name = appointment.service.name
    start_time = appointment.start_time

    success = await cancel_appointment(session, app_id)
    if success:
        new_text = callback.message.text + "\n❌ <b>Отменена</b>"
        await callback.message.edit_text(new_text, parse_mode="HTML")

        # Уведомляем клиента с кнопкой "Написать мастеру", если у мастера есть telegram_id
        master_tg = appointment.master.telegram_id
        try:
            kb = InlineKeyboardBuilder()
            if master_tg:
                kb.button(text="💬 Написать мастеру", url=f"tg://user?id={master_tg}")
            await callback.bot.send_message(
                client_id,
                f"❌ Мастер отменил вашу запись:\n"
                f"🛠 {service_name}\n"
                f"📅 {format_datetime_ru(start_time)}\n"
                f"Пожалуйста, запишитесь заново.",
                reply_markup=kb.as_markup() if master_tg else None
            )
        except Exception:
            pass

        # Оповещаем администраторов, кроме мастера, выполнившего отмену
        for admin_id in ADMINS:
            if admin_id == master_tg:
                continue
            try:
                kb = InlineKeyboardBuilder()
                kb.button(text="💬 Написать клиенту", url=f"tg://user?id={client_id}")
                await callback.bot.send_message(
                    admin_id,
                    f"❌ Мастер отменил запись:\n"
                    f"🛠 {service_name}\n"
                    f"👤 Клиент: {escape(appointment.client_name)}\n"
                    f"👤 Мастер: {appointment.master.name}\n"
                    f"📅 {format_datetime_ru(start_time)}",
                    reply_markup=kb.as_markup()
                )
            except Exception:
                pass
        user_name = get_user_display(callback.from_user)
        await add_log(session, callback.from_user.id, user_name,
              'master_cancelled', f"Запись №{app_id} ({service_name}) отменена мастером")        

        await callback.answer("Запись отменена, клиент уведомлён.")

    else:
        await callback.answer("Не удалось отменить запись.", show_alert=True)


# ---------------------- ПРОСМОТР РАСПИСАНИЯ ----------------------
@router.callback_query(MasterCabinetStates.main, F.data == "master_schedule")
async def show_master_schedule(callback: CallbackQuery, session: AsyncSession):
    master = await get_master_by_telegram_id(session, callback.from_user.id)
    if not master:
        await callback.answer("Мастер не найден.", show_alert=True)
        return

    schedule = await get_master_schedule(session, master.id)
    days = ["ПН", "ВТ", "СР", "ЧТ", "ПТ", "СБ", "ВС"]
    lines = ["🗓 <b>Ваше расписание:</b>"]
    for i, day in enumerate(days):
        intervals = schedule.get(i, [])
        if not intervals:
            lines.append(f"{day}: выходной")
        else:
            times = ", ".join(f"{s.strftime('%H:%M')}-{e.strftime('%H:%M')}" for s, e in intervals)
            lines.append(f"{day}: {times}")

    builder = InlineKeyboardBuilder()
    builder.button(text="↩️ Назад", callback_data="back_to_master_main")
    await callback.message.edit_text("\n".join(lines), reply_markup=builder.as_markup(), parse_mode="HTML")
    await callback.answer()


# ---------------------- ВОЗВРАТ В ГЛАВНОЕ МЕНЮ КАБИНЕТА ----------------------
@router.callback_query(MasterCabinetStates.main, F.data == "back_to_master_main")
async def back_to_master_main(callback: CallbackQuery, state: FSMContext, session: AsyncSession):
    await state.clear()
    builder = InlineKeyboardBuilder()
    builder.button(text="📋 Мои записи", callback_data="master_appointments")
    builder.button(text="🗓 Моё расписание", callback_data="master_schedule")
    builder.button(text="📅 График (календарь)", callback_data="master_calendar")   # ← добавлена
    builder.adjust(1)
    await callback.message.edit_text("🔑 Кабинет мастера", reply_markup=builder.as_markup())
    await state.set_state(MasterCabinetStates.main)
    await callback.answer()

# ---------------------- Обработчик нажатия на «График (календарь)» ----------------------
@router.callback_query(MasterCabinetStates.main, F.data == "master_calendar")
async def master_calendar_start(callback: CallbackQuery, state: FSMContext, session: AsyncSession):
    now = datetime.now()
    await state.update_data(cal_year=now.year, cal_month=now.month)
    await state.set_state(MasterCalendarStates.viewing_calendar)
    await show_calendar_grid(callback, state, session, now.year, now.month)
    await callback.answer()    

async def show_calendar_grid(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    year: int,
    month: int
):
    master = await get_master_by_telegram_id(session, callback.from_user.id)
    if not master:
        await callback.answer("Мастер не найден", show_alert=True)
        return

    busy_dates = await get_master_busy_dates(session, master.id, year, month)
    # busy_dates содержит строки "YYYY-MM-DD", преобразуем в set дней (int)
    busy_days = {int(d.split("-")[2]) for d in busy_dates if d.startswith(f"{year}-{month:02d}")}

    cal = calendar.Calendar(firstweekday=0)  # ПН = 0
    month_days = cal.monthdayscalendar(year, month)

    month_name = NOMINATIVE_MONTHS[month]
    text = f"📅 График на <b>{month_name} {year}</b>"

    builder = InlineKeyboardBuilder()
    # Дни недели
    days_headers = ["ПН", "ВТ", "СР", "ЧТ", "ПТ", "СБ", "ВС"]
    for day in days_headers:
        builder.add(InlineKeyboardButton(text=day, callback_data="ignore"))
    builder.adjust(7)  # 7 кнопок в ряд

    # Недели
    for week in month_days:
        row = []
        for day in week:
            if day == 0:
                row.append(InlineKeyboardButton(text=" ", callback_data="ignore"))
            else:
                day_str = str(day)
                if day in busy_days:
                    btn_text = f"📅{day_str}"
                else:
                    btn_text = day_str
                row.append(InlineKeyboardButton(
                    text=btn_text,
                    callback_data=f"calday_{year}_{month}_{day}"
                ))
        builder.row(*row)

    # Навигация по месяцам
    prev_month = month - 1
    prev_year = year
    if prev_month < 1:
        prev_month = 12
        prev_year -= 1
    next_month = month + 1
    next_year = year
    if next_month > 12:
        next_month = 1
        next_year += 1

    builder.row(
        InlineKeyboardButton(text="◀️", callback_data=f"cal_nav_{prev_year}_{prev_month}"),
        InlineKeyboardButton(text="▶️", callback_data=f"cal_nav_{next_year}_{next_month}")
    )
    builder.row(InlineKeyboardButton(text="↩️ Назад", callback_data="back_to_master_main"))

    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=builder.as_markup())
    await state.set_state(MasterCalendarStates.viewing_calendar)
    await callback.answer()

@router.callback_query(MasterCalendarStates.viewing_calendar, F.data == "back_to_master_main")
async def back_to_master_main_from_calendar(callback: CallbackQuery, state: FSMContext, session: AsyncSession):
    await state.clear()
    builder = InlineKeyboardBuilder()
    builder.button(text="📋 Мои записи", callback_data="master_appointments")
    builder.button(text="🗓 Моё расписание", callback_data="master_schedule")
    builder.button(text="📅 График (календарь)", callback_data="master_calendar")
    builder.adjust(1)
    await callback.message.edit_text("🔑 Кабинет мастера", reply_markup=builder.as_markup())
    await state.set_state(MasterCabinetStates.main)
    await callback.answer()    


@router.callback_query(MasterCalendarStates.viewing_calendar, F.data.startswith("calday_"))
async def calendar_day_click(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession
):
    parts = callback.data.split("_")[1:]
    year, month, day = int(parts[0]), int(parts[1]), int(parts[2])
    date_obj = date(year, month, day)

    master = await get_master_by_telegram_id(session, callback.from_user.id)
    if not master:
        await callback.answer("Мастер не найден", show_alert=True)
        return

    appointments = await get_master_appointments_by_date(session, master.id, date_obj)
    if not appointments:
        await callback.answer(f"На {day}.{month}.{year} записей нет", show_alert=True)
        return

    for app in appointments:
        text = (
            f"🕒 {app.start_time.strftime('%H:%M')}\n"
            f"🛠 {app.service.name}\n"
            f"👤 Клиент: {escape(app.client_name)}\n"
            f"📞 {escape(app.client_phone)}\n"
        )
        kb = InlineKeyboardBuilder()
        kb.button(text="✅ Выполнить", callback_data=f"complete_{app.id}")
        kb.button(text="❌ Отменить", callback_data=f"cancel_{app.id}")
        kb.button(text="💬 Написать", url=f"tg://user?id={app.client_id}")
        kb.adjust(3)
        await callback.message.answer(text, reply_markup=kb.as_markup(), parse_mode="HTML")

    await callback.answer()


@router.callback_query(MasterCalendarStates.viewing_calendar, F.data.startswith("cal_nav_"))
async def calendar_nav(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession
):
    parts = callback.data.split("_")[2:]
    year, month = int(parts[0]), int(parts[1])
    await state.update_data(cal_year=year, cal_month=month)
    await show_calendar_grid(callback, state, session, year, month)
    await callback.answer()


@router.callback_query(F.data == "ignore")
async def ignore_callback(callback: CallbackQuery):
    await callback.answer()
