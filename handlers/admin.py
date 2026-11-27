# handlers/admin.py
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery, FSInputFile
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from aiogram.utils.keyboard import InlineKeyboardBuilder  
from datetime import datetime, timedelta

import os
from services.excel_export import (
    get_appointments_for_export,
    create_appointments_excel,
    create_stats_excel,
    create_logs_excel
)

from database.models import Service, Master, Appointment
from database.crud import (
    add_log,
    get_services, get_masters,
    delete_service, delete_master,
    get_setting, set_setting,           # добавлено
    set_master_schedule,                # добавлено (будет использоваться)
    get_master_schedule,
    get_master_with_services,
    get_services_not_for_master,
    link_master_service,
    unlink_master_service,
    get_revenue_stats,
    get_master_load_stats,
    get_master_revenue_stats,
    get_logs,
)
from filters import IsAdmin
from keyboards.inline import (
    admin_main_menu,
    admin_services_list,
    admin_masters_list,
)

def get_user_display(user) -> str:
    """Красивое имя: full_name + (@username)"""
    name = user.full_name or "Пользователь"
    if user.username:
        name += f" (@{user.username})"
    return name

ACTION_NAMES = {
    'client_booked': '📅 Новая запись',
    'client_cancelled': '❌ Отмена клиентом',
    'client_rescheduled': '🔄 Перенос клиентом',
    'master_completed': '✅ Выполнено мастером',
    'master_cancelled': '❌ Отмена мастером',
    'admin_add_service': '➕ Добавлена услуга',
    'admin_delete_service': '🗑 Удалена услуга',
    'admin_add_master': '👤 Добавлен мастер',
    'admin_delete_master': '🗑 Удалён мастер',
    'admin_update_schedule': '🗓 Изменено расписание',
    'admin_link': '🔗 Привязана услуга',
    'admin_unlink': '🔗 Отвязана услуга',
}

class AdminLinkState(StatesGroup):
    choosing_master = State()
    showing_master_services = State()

router = Router()
router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())

# Состояния для добавления через диалог
class AdminAddService(StatesGroup):
    waiting_for_name = State()
    waiting_for_duration = State()
    waiting_for_price = State()

class AdminAddMaster(StatesGroup):
    waiting_for_name = State()
    waiting_for_telegram_id = State()

class AdminEditSettings(StatesGroup):
    waiting_for_about = State()
    waiting_for_contacts = State()
    waiting_for_address = State()
class AdminScheduleStates(StatesGroup):
    entering_intervals = State()

class AdminStatsStates(StatesGroup):
    choosing_period = State()    

class AdminLogStates(StatesGroup):
    choosing_period = State()
    viewing = State()

class AdminExportStates(StatesGroup):
    choosing_period = State()
    choosing_type = State()    

# =================== ГЛАВНАЯ АДМИН-ПАНЕЛЬ ===================
@router.message(Command("admin"))
async def admin_start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("🛠 Панель администратора:", reply_markup=admin_main_menu())

@router.message(F.text == "🔧 Админ-панель")
async def admin_panel_button(message: Message, state: FSMContext):
    await admin_start(message, state)

@router.callback_query(F.data == "admin_back")
async def admin_back(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text("🛠 Панель администратора:", reply_markup=admin_main_menu())
    await callback.answer()


# =================== ПРОСМОТР УСЛУГ ===================
@router.callback_query(F.data.startswith("admin_list_services"))
@router.callback_query(F.data.startswith("admin_services_page_"))
async def admin_show_services(callback: CallbackQuery, session: AsyncSession):
    page = 0
    if "page_" in callback.data:
        page = int(callback.data.split("_")[-1])
    services = await get_services(session)
    if not services:
        await callback.message.edit_text("Нет услуг.", reply_markup=admin_main_menu())
        await callback.answer()
        return
    await callback.message.edit_text(
        "🗑 Выберите услугу для удаления (нажмите на название):",
        reply_markup=admin_services_list(services, page)
    )
    await callback.answer()

@router.callback_query(F.data.startswith("admin_del_service_"))
async def admin_delete_service(callback: CallbackQuery, session: AsyncSession):
    service_id = int(callback.data.split("_")[-1])
    service = await session.get(Service, service_id)
    if not service:
        await callback.answer("Услуга не найдена.", show_alert=True)
        return

    # Нельзя удалять услугу, на которую есть записи — иначе останутся «сироты»
    has_appointments = await session.execute(
        select(Appointment.id).where(Appointment.service_id == service_id).limit(1)
    )
    if has_appointments.first():
        await callback.answer(
            "Нельзя удалить услугу: на неё есть записи (в т.ч. архивные).",
            show_alert=True,
        )
        return

    service_name = service.name
    ok = await delete_service(session, service_id)
    if ok:
        await callback.answer("Услуга удалена.", show_alert=False)
        services = await get_services(session)
        await callback.message.edit_text(
            "🗑 Выберите услугу для удаления:",
            reply_markup=admin_services_list(services, 0)
        )
        user_name = get_user_display(callback.from_user)
        await add_log(session, callback.from_user.id, user_name,
                      'admin_delete_service', f"Удалена услуга: {service_name}")
    else:
        await callback.answer("Ошибка при удалении.", show_alert=True)


# =================== ПРОСМОТР МАСТЕРОВ ===================
@router.callback_query(F.data.startswith("admin_list_masters"))
@router.callback_query(F.data.startswith("admin_masters_page_"))
async def admin_show_masters(callback: CallbackQuery, session: AsyncSession):
    page = 0
    if "page_" in callback.data:
        page = int(callback.data.split("_")[-1])
    masters = await get_masters(session)
    if not masters:
        await callback.message.edit_text("Нет мастеров.", reply_markup=admin_main_menu())
        await callback.answer()
        return
    await callback.message.edit_text(
        "🗑 Выберите мастера для удаления:",
        reply_markup=admin_masters_list(masters, page)
    )
    await callback.answer()

@router.callback_query(F.data.startswith("admin_del_master_"))
async def admin_delete_master(callback: CallbackQuery, session: AsyncSession):
    master_id = int(callback.data.split("_")[-1])
    master = await session.get(Master, master_id)
    if not master:
        await callback.answer("Мастер не найден.", show_alert=True)
        return

    has_appointments = await session.execute(
        select(Appointment.id).where(Appointment.master_id == master_id).limit(1)
    )
    if has_appointments.first():
        await callback.answer(
            "Нельзя удалить мастера: за ним есть записи (в т.ч. архивные).",
            show_alert=True,
        )
        return

    master_name = master.name
    ok = await delete_master(session, master_id)
    if ok:
        await callback.answer("Мастер удалён.", show_alert=False)
        masters = await get_masters(session)
        await callback.message.edit_text(
            "🗑 Выберите мастера для удаления:",
            reply_markup=admin_masters_list(masters, 0)
        )
        user_name = get_user_display(callback.from_user)
        await add_log(session, callback.from_user.id, user_name,
                      'admin_delete_master', f"Удалён мастер: {master_name}")
    else:
        await callback.answer("Ошибка при удалении.", show_alert=True)


# =================== ДОБАВЛЕНИЕ УСЛУГИ ЧЕРЕЗ ДИАЛОГ ===================
@router.callback_query(F.data == "admin_add_service")
async def add_service_start(callback: CallbackQuery, state: FSMContext):
    await callback.message.answer("Введите название услуги:")
    await state.set_state(AdminAddService.waiting_for_name)
    await callback.answer()

@router.message(AdminAddService.waiting_for_name)
async def add_service_name(message: Message, state: FSMContext):
    await state.update_data(name=message.text)
    await message.answer("Введите длительность (в минутах):")
    await state.set_state(AdminAddService.waiting_for_duration)

@router.message(AdminAddService.waiting_for_duration)
async def add_service_duration(message: Message, state: FSMContext):
    try:
        duration = int(message.text)
    except ValueError:
        await message.answer("Введите число (минуты).")
        return
    await state.update_data(duration=duration)
    await message.answer("Введите цену (или 0, если бесплатно):")
    await state.set_state(AdminAddService.waiting_for_price)

@router.message(AdminAddService.waiting_for_price)
async def add_service_price(message: Message, state: FSMContext, session: AsyncSession):
    try:
        price = int(message.text)
    except ValueError:
        await message.answer("Введите число.")
        return
    data = await state.get_data()
    service = Service(name=data['name'], duration=data['duration'], price=price)
    session.add(service)
    await session.commit()
    await message.answer(f"✅ Услуга '{service.name}' добавлена (ID {service.id}).", reply_markup=admin_main_menu())
    user_name = get_user_display(message.from_user)
    await add_log(session, message.from_user.id, user_name,
              'admin_add_service', f"Добавлена услуга: {service.name}")
    await state.clear()


# =================== ДОБАВЛЕНИЕ МАСТЕРА ЧЕРЕЗ ДИАЛОГ ===================
@router.callback_query(F.data == "admin_add_master")
async def add_master_start(callback: CallbackQuery, state: FSMContext):
    await callback.message.answer("Введите имя мастера:")
    await state.set_state(AdminAddMaster.waiting_for_name)
    await callback.answer()

@router.message(AdminAddMaster.waiting_for_name)
async def add_master_name(message: Message, state: FSMContext):
    await state.update_data(name=message.text)
    await message.answer("Введите Telegram ID мастера (число):")
    await state.set_state(AdminAddMaster.waiting_for_telegram_id)

@router.message(AdminAddMaster.waiting_for_telegram_id)
async def add_master_tgid(message: Message, state: FSMContext, session: AsyncSession):
    try:
        tg_id = int(message.text)
    except ValueError:
        await message.answer("Telegram ID должен быть числом.")
        return
    data = await state.get_data()
    master = Master(name=data['name'], telegram_id=tg_id)
    session.add(master)
    await session.commit()

    # Устанавливаем дефолтное расписание (пн-пт 9-18)
    default_schedule = {
        0: [('09:00', '18:00')],
        1: [('09:00', '18:00')],
        2: [('09:00', '18:00')],
        3: [('09:00', '18:00')],
        4: [('09:00', '18:00')],
    }
    await set_master_schedule(session, master.id, default_schedule)

    await message.answer(f"✅ Мастер '{master.name}' добавлен (ID {master.id}).\n"
                         f"Установлено стандартное расписание: ПН-ПТ 09:00-18:00.",
                         reply_markup=admin_main_menu())
    user_name = get_user_display(message.from_user)
    await add_log(session, message.from_user.id, user_name,
              'admin_add_master', f"Добавлен мастер: {master.name}")
    await state.clear()


# =================== УПРАВЛЕНИЕ СВЯЗЯМИ ===================
@router.callback_query(F.data == "admin_link")
async def admin_link_start(callback: CallbackQuery, state: FSMContext, session: AsyncSession):
    """Показывает список мастеров для выбора."""
    masters = await get_masters(session)
    if not masters:
        await callback.message.edit_text("Нет мастеров.", reply_markup=admin_main_menu())
        await callback.answer()
        return
    builder = InlineKeyboardBuilder()
    for m in masters:
        builder.button(text=m.name, callback_data=f"link_master_{m.id}")
    builder.button(text="↩️ Назад", callback_data="admin_back")
    builder.adjust(1)
    await state.set_state(AdminLinkState.choosing_master)
    await callback.message.edit_text("Выберите мастера:", reply_markup=builder.as_markup())
    await callback.answer()

@router.callback_query(AdminLinkState.choosing_master, F.data.startswith("link_master_"))
async def link_show_master_services(callback: CallbackQuery, state: FSMContext, session: AsyncSession):
    master_id = int(callback.data.split("_")[-1])
    await state.update_data(link_master_id=master_id)

    master = await get_master_with_services(session, master_id)
    if not master:
        await callback.answer("Мастер не найден.", show_alert=True)
        return

    all_services = await get_services(session)
    linked_ids = {s.id for s in master.services}

    text = f"🛠 Управление услугами мастера <b>{master.name}</b>\n"
    if not all_services:
        text += "В системе пока нет услуг."
    else:
        text += "Нажмите на услугу, чтобы добавить или удалить:"

    builder = InlineKeyboardBuilder()
    for service in all_services:
        if service.id in linked_ids:
            builder.button(text=f"❌ {service.name}", callback_data=f"unlink_{master_id}_{service.id}")
        else:
            builder.button(text=f"➕ {service.name}", callback_data=f"do_link_{master_id}_{service.id}")
    builder.button(text="↩️ Назад", callback_data="admin_link")
    builder.adjust(1)

    await state.set_state(AdminLinkState.showing_master_services)
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=builder.as_markup())
    await callback.answer()
           
@router.callback_query(AdminLinkState.showing_master_services, F.data.startswith("unlink_"))
async def link_unlink_service(callback: CallbackQuery, state: FSMContext, session: AsyncSession):
    _, master_id_str, service_id_str = callback.data.split("_")
    master_id = int(master_id_str)
    service_id = int(service_id_str)

    ok = await unlink_master_service(session, master_id, service_id)
    if ok:
        await callback.answer("Связь удалена.")
    else:
        await callback.answer("Не удалось удалить связь.", show_alert=True)

    # Обновляем сообщение
    master = await get_master_with_services(session, master_id)
    all_services = await get_services(session)
    linked_ids = {s.id for s in master.services}
    builder = InlineKeyboardBuilder()
    for service in all_services:
        if service.id in linked_ids:
            builder.button(text=f"❌ {service.name}", callback_data=f"unlink_{master_id}_{service.id}")
        else:
            builder.button(text=f"➕ {service.name}", callback_data=f"do_link_{master_id}_{service.id}")
    builder.button(text="↩️ Назад", callback_data="admin_link")
    builder.adjust(1)
    await callback.message.edit_text(
        f"🛠 Управление услугами мастера <b>{master.name}</b>\n"
        "Нажмите на услугу, чтобы добавить или удалить:",
        parse_mode="HTML",
        reply_markup=builder.as_markup()
    )
    user_name = get_user_display(callback.from_user)
    service = await session.get(Service, service_id)
    unlink_details = f"Мастер {master.name} отвязан от услуги {service.name if service else '?'}"
    await add_log(session, callback.from_user.id, user_name,
              'admin_unlink', unlink_details)

@router.callback_query(AdminLinkState.showing_master_services, F.data.startswith("do_link_"))
async def link_do_link(callback: CallbackQuery, state: FSMContext, session: AsyncSession):
    parts = callback.data.split("_")[2:]
    master_id = int(parts[0])
    service_id = int(parts[1])

    ok = await link_master_service(session, master_id, service_id)
    if ok:
        await callback.answer("Связь добавлена.")
    else:
        await callback.answer("Не удалось добавить связь.", show_alert=True)

    # Обновляем это же сообщение с актуальным списком
    master = await get_master_with_services(session, master_id)
    all_services = await get_services(session)
    linked_ids = {s.id for s in master.services}
    builder = InlineKeyboardBuilder()
    for service in all_services:
        if service.id in linked_ids:
            builder.button(text=f"❌ {service.name}", callback_data=f"unlink_{master_id}_{service.id}")
        else:
            builder.button(text=f"➕ {service.name}", callback_data=f"do_link_{master_id}_{service.id}")
    builder.button(text="↩️ Назад", callback_data="admin_link")
    builder.adjust(1)
    await callback.message.edit_text(
        f"🛠 Управление услугами мастера <b>{master.name}</b>\n"
        "Нажмите на услугу, чтобы добавить или удалить:",
        parse_mode="HTML",
        reply_markup=builder.as_markup()
    )

    # Логирование с именами (используем Service напрямую)
    service_obj = await session.get(Service, service_id)
    link_details = f"Мастер {master.name} <-> Услуга {service_obj.name if service_obj else '?'}"
    user_name = get_user_display(callback.from_user)
    await add_log(session, callback.from_user.id, user_name,
                  'admin_link', link_details)

# =================== НАСТРОЙКИ САЛОНА ===================
@router.callback_query(F.data == "admin_settings")
async def admin_settings_menu(callback: CallbackQuery, session: AsyncSession):
    about = await get_setting(session, "about_text", "Не задано")
    contacts = await get_setting(session, "contacts_text", "Не задано")
    address = await get_setting(session, "salon_address", "Не задано")
    text = (
        "⚙️ <b>Текущие настройки</b>\n\n"
        f"<b>О салоне:</b>\n{about[:200]}...\n\n"
        f"<b>Контакты:</b>\n{contacts[:200]}...\n\n"
        f"<b>Адрес:</b> {address}\n\n"
        "Выберите действие:"
    )
    builder = InlineKeyboardBuilder()
    builder.button(text="✏️ Изменить «О салоне»", callback_data="admin_edit_about")
    builder.button(text="✏️ Изменить «Контакты»", callback_data="admin_edit_contacts")
    builder.button(text="✏️ Изменить адрес", callback_data="admin_edit_address")  # новая
    builder.button(text="↩️ Назад", callback_data="admin_back")
    builder.adjust(1)
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=builder.as_markup())
    await callback.answer()

@router.callback_query(F.data == "admin_edit_address")
async def edit_address_start(callback: CallbackQuery, state: FSMContext):
    await callback.message.answer("Введите новый адрес салона:")
    await state.set_state(AdminEditSettings.waiting_for_address)
    await callback.answer()

@router.message(AdminEditSettings.waiting_for_address)
async def edit_address_save(message: Message, state: FSMContext, session: AsyncSession):
    await set_setting(session, "salon_address", message.text)
    await message.answer("✅ Адрес салона обновлён.", reply_markup=admin_main_menu())
    await state.clear()    

@router.callback_query(F.data == "admin_edit_about")
async def edit_about_start(callback: CallbackQuery, state: FSMContext):
    await callback.message.answer("Введите новый текст для раздела «О салоне»:")
    await state.set_state(AdminEditSettings.waiting_for_about)
    await callback.answer()

@router.message(AdminEditSettings.waiting_for_about)
async def edit_about_save(message: Message, state: FSMContext, session: AsyncSession):
    await set_setting(session, "about_text", message.text)
    await message.answer("✅ Текст «О салоне» обновлён.", reply_markup=admin_main_menu())
    await state.clear()

@router.callback_query(F.data == "admin_edit_contacts")
async def edit_contacts_start(callback: CallbackQuery, state: FSMContext):
    await callback.message.answer("Введите новый текст для раздела «Контакты»:")
    await state.set_state(AdminEditSettings.waiting_for_contacts)
    await callback.answer()

@router.message(AdminEditSettings.waiting_for_contacts)
async def edit_contacts_save(message: Message, state: FSMContext, session: AsyncSession):
    await set_setting(session, "contacts_text", message.text)
    await message.answer("✅ Текст «Контакты» обновлён.", reply_markup=admin_main_menu())
    await state.clear()


# =================== РАСПИСАНИЕ МАСТЕРОВ ===================
@router.callback_query(F.data == "admin_schedule_list")
async def admin_schedule_list_masters(callback: CallbackQuery, session: AsyncSession):
    masters = await get_masters(session)
    if not masters:
        await callback.message.edit_text("Нет мастеров.", reply_markup=admin_main_menu())
        await callback.answer()
        return
    builder = InlineKeyboardBuilder()
    for m in masters:
        builder.button(text=m.name, callback_data=f"schedule_master_{m.id}")
    builder.button(text="↩️ Назад", callback_data="admin_back")
    builder.adjust(1)
    await callback.message.edit_text("Выберите мастера для просмотра/изменения расписания:", reply_markup=builder.as_markup())
    await callback.answer()

@router.callback_query(F.data.startswith("schedule_master_"))
async def schedule_show_days(callback: CallbackQuery, state: FSMContext, session: AsyncSession):
    master_id = int(callback.data.split("_")[-1])
    await state.update_data(schedule_master_id=master_id)
    schedule = await get_master_schedule(session, master_id)
    days = ["ПН", "ВТ", "СР", "ЧТ", "ПТ", "СБ", "ВС"]
    text = f"🗓 Расписание мастера (ID {master_id}):\n"
    for i, day in enumerate(days):
        intervals = schedule.get(i, [])
        if not intervals:
            text += f"{day}: выходной\n"
        else:
            times = ", ".join(f"{s.strftime('%H:%M')}-{e.strftime('%H:%M')}" for s, e in intervals)
            text += f"{day}: {times}\n"
    text += "\nВыберите день для изменения:"
    builder = InlineKeyboardBuilder()
    for i, day in enumerate(days):
        builder.button(text=day, callback_data=f"schedule_day_{i}")
    builder.button(text="↩️ Назад", callback_data="admin_schedule_list")
    builder.adjust(4)
    await callback.message.edit_text(text, reply_markup=builder.as_markup())
    await callback.answer()

@router.callback_query(F.data.startswith("schedule_day_"))
async def schedule_day_chosen(callback: CallbackQuery, state: FSMContext):
    day = int(callback.data.split("_")[-1])
    await state.update_data(schedule_day=day)
    await callback.message.answer(
        "Введите рабочие интервалы через запятую (например: 09:00-13:00, 14:00-18:00)\n"
        "Или напишите «выходной» чтобы сделать день нерабочим."
    )
    await state.set_state(AdminScheduleStates.entering_intervals)
    await callback.answer()

@router.message(AdminScheduleStates.entering_intervals)
async def schedule_intervals_entered(message: Message, state: FSMContext, session: AsyncSession):
    data = await state.get_data()
    master_id = data['schedule_master_id']
    day = data['schedule_day']
    text = message.text.strip().lower()

    schedule = await get_master_schedule(session, master_id)

    if text == 'выходной':
        if day in schedule:
            del schedule[day]
        await set_master_schedule(session, master_id, schedule)
        await message.answer("✅ День отмечен как выходной.", reply_markup=admin_main_menu())
        user_name = get_user_display(message.from_user)
        await add_log(session, message.from_user.id, user_name,
                      'admin_update_schedule', f"Выходной для мастера ID {master_id}, день {day}")
        await state.clear()
        return

    new_intervals = []
    parts = text.split(',')
    for part in parts:
        part = part.strip()
        if not part:
            continue
        try:
            start_str, end_str = part.split('-')
            start_time = datetime.strptime(start_str.strip(), '%H:%M').time()
            end_time = datetime.strptime(end_str.strip(), '%H:%M').time()
            if start_time >= end_time:
                raise ValueError
            new_intervals.append((start_str.strip(), end_str.strip()))
        except:
            await message.answer(f"Неверный формат интервала: {part}. Используйте ЧЧ:ММ-ЧЧ:ММ.")
            return

    schedule[day] = new_intervals
    await set_master_schedule(session, master_id, schedule)
    await message.answer("✅ Расписание обновлено.", reply_markup=admin_main_menu())
    user_name = get_user_display(message.from_user)
    await add_log(session, message.from_user.id, user_name,
                  'admin_update_schedule', f"Обновлено расписание мастера ID {master_id}")
    await state.clear()

@router.callback_query(F.data == "admin_stats")
async def admin_stats_start(callback: CallbackQuery, state: FSMContext):
    builder = InlineKeyboardBuilder()
    builder.button(text="Сегодня", callback_data="stats_today")
    builder.button(text="Неделя", callback_data="stats_week")
    builder.button(text="Месяц", callback_data="stats_month")
    builder.button(text="↩️ Назад", callback_data="admin_back")
    builder.adjust(1)
    await state.set_state(AdminStatsStates.choosing_period)
    await callback.message.edit_text("📊 Выберите период для статистики:", reply_markup=builder.as_markup())
    await callback.answer()

@router.callback_query(AdminStatsStates.choosing_period, F.data.startswith("stats_"))
async def admin_stats_show(callback: CallbackQuery, state: FSMContext, session: AsyncSession):
    now = datetime.now()
    period = callback.data.split("_")[1]
    if period == "today":
        start = datetime(now.year, now.month, now.day)
        end = start + timedelta(days=1)
        period_name = "Сегодня"
    elif period == "week":
        start = now - timedelta(days=now.weekday())
        start = datetime(start.year, start.month, start.day)
        end = now
        period_name = "Текущая неделя"
    elif period == "month":
        start = datetime(now.year, now.month, 1)
        end = now
        period_name = "Текущий месяц"
    else:
        await callback.answer("Неизвестный период", show_alert=True)
        return

    # Общая выручка по услугам
    revenue = await get_revenue_stats(session, start, end)
    total_revenue = sum(r[1] for r in revenue) if revenue else 0

    # Загрузка мастеров (кол-во записей и время)
    load = await get_master_load_stats(session, start, end)

    # Выручка по мастерам
    master_revenue = await get_master_revenue_stats(session, start, end)
    # Преобразуем в словарь для быстрого доступа
    revenue_by_master = {name: rev for name, rev in master_revenue}

    # Формируем отчёт
    lines = [f"📊 <b>Статистика за период: {period_name}</b>\n"]
    lines.append(f"💰 <b>Общая выручка:</b> {total_revenue} ₽\n")

    if revenue:
        lines.append("<u>По услугам:</u>")
        for svc_name, amount in revenue:
            lines.append(f"  • {svc_name}: {amount} ₽")
    else:
        lines.append("Нет выполненных записей.")

    lines.append("")
    lines.append("👥 <b>Загрузка мастеров:</b>")
    if load:
        for master_name, cnt, minutes in load:
            hours = minutes // 60
            mins = minutes % 60
            rev = revenue_by_master.get(master_name, 0)
            lines.append(
                f"  • <b>{master_name}</b>: {cnt} зап., {hours} ч {mins} мин, выручка <b>{rev} ₽</b>"
            )
    else:
        lines.append("Нет данных.")

    text = "\n".join(lines)
    builder = InlineKeyboardBuilder()
    builder.button(text="↩️ Назад", callback_data="admin_stats")
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=builder.as_markup())
    await state.clear()
    await callback.answer()        

# =================== ЭКСПОРТ В EXCEL ===================
@router.callback_query(F.data == "admin_export")
async def admin_export_start(callback: CallbackQuery, state: FSMContext):
    builder = InlineKeyboardBuilder()
    builder.button(text="Сегодня", callback_data="export_today")
    builder.button(text="Неделя", callback_data="export_week")
    builder.button(text="Месяц", callback_data="export_month")
    builder.button(text="↩️ Назад", callback_data="admin_back")
    builder.adjust(1)
    await state.set_state(AdminExportStates.choosing_period)
    await callback.message.edit_text("📥 Выберите период для экспорта:", reply_markup=builder.as_markup())
    await callback.answer()

@router.callback_query(AdminExportStates.choosing_period, F.data.startswith("export_"))
async def admin_export_period_chosen(callback: CallbackQuery, state: FSMContext):
    period_key = callback.data.split("_")[1]  # today, week, month
    await state.update_data(export_period=period_key)
    builder = InlineKeyboardBuilder()
    builder.button(text="📋 Записи", callback_data="export_type_appointments")
    builder.button(text="📊 Статистика", callback_data="export_type_stats")
    builder.button(text="📜 Журнал действий", callback_data="export_type_logs")
    builder.button(text="↩️ Назад", callback_data="admin_export")
    builder.adjust(1)
    await state.set_state(AdminExportStates.choosing_type)
    await callback.message.edit_text("📥 Что выгружаем?", reply_markup=builder.as_markup())
    await callback.answer()

@router.callback_query(AdminExportStates.choosing_type, F.data.startswith("export_type_"))
async def admin_export_generate(callback: CallbackQuery, state: FSMContext, session: AsyncSession):
    export_type = callback.data.split("_")[2]  # appointments, stats, logs
    data = await state.get_data()
    period_key = data['export_period']
    now = datetime.now()
    if period_key == "today":
        start = datetime(now.year, now.month, now.day)
        end = now
    elif period_key == "week":
        start = now - timedelta(days=now.weekday())
        start = datetime(start.year, start.month, start.day)
        end = now
    elif period_key == "month":
        start = datetime(now.year, now.month, 1)
        end = now
    else:
        await callback.answer("Некорректный период", show_alert=True)
        return

    # Красивое имя периода
    period_name = {"today": "Сегодня", "week": "Неделя", "month": "Месяц"}[period_key]
    now_str = datetime.now().strftime("%Y%m%d_%H%M%S")

    file_path = None
    filename = None
    try:
        if export_type == "appointments":
            apps = await get_appointments_for_export(session, start, end)
            if not apps:
                await callback.answer("Нет записей за выбранный период", show_alert=True)
                await state.clear()
                return
            file_path = create_appointments_excel(apps)
            filename = f"Записи_{period_name}_{now_str}.xlsx"
            caption = "📋 Записи за период"
        elif export_type == "stats":
            revenue = await get_revenue_stats(session, start, end)
            load = await get_master_load_stats(session, start, end)
            master_rev = await get_master_revenue_stats(session, start, end)
            if not revenue and not load:
                await callback.answer("Нет статистики за период", show_alert=True)
                await state.clear()
                return
            file_path = create_stats_excel(revenue, load, master_rev, period_name)
            filename = f"Статистика_{period_name}_{now_str}.xlsx"
            caption = "📊 Статистика за период"
        elif export_type == "logs":
            _, logs = await get_logs(session, start, end, limit=1000)
            if not logs:
                await callback.answer("Журнал действий пуст за период", show_alert=True)
                await state.clear()
                return
            file_path = create_logs_excel(logs)
            filename = f"Журнал_{period_name}_{now_str}.xlsx"
            caption = "📜 Журнал действий за период"
        else:
            await callback.answer("Неизвестный тип данных", show_alert=True)
            return

        await callback.bot.send_document(
            chat_id=callback.from_user.id,
            document=FSInputFile(file_path, filename=filename),
            caption=caption
        )
        await callback.message.edit_text("✅ Экспорт выполнен.", reply_markup=admin_main_menu())
    except Exception as e:
        await callback.answer(f"Ошибка экспорта: {str(e)[:200]}", show_alert=True)
    finally:
        if file_path and os.path.exists(file_path):
            os.unlink(file_path)
    await state.clear()
    await callback.answer()



# =================== Обработчик нажатия на кнопку «Журнал действий» ===================
@router.callback_query(F.data == "admin_logs")
async def admin_logs_start(callback: CallbackQuery, state: FSMContext):
    builder = InlineKeyboardBuilder()
    builder.button(text="Сегодня", callback_data="logs_period_today")
    builder.button(text="Неделя", callback_data="logs_period_week")
    builder.button(text="Месяц", callback_data="logs_period_month")
    builder.button(text="↩️ Назад", callback_data="admin_back")
    builder.adjust(1)
    await state.set_state(AdminLogStates.choosing_period)
    await callback.message.edit_text("📋 Выберите период для журнала действий:", reply_markup=builder.as_markup())
    await callback.answer()

@router.callback_query(AdminLogStates.choosing_period, F.data.startswith("logs_period_"))
async def admin_logs_period_chosen(callback: CallbackQuery, state: FSMContext, session: AsyncSession):
    period = callback.data.split("_")[2]   # today, week, month
    await state.update_data(log_period=period, log_page=0)
    await state.set_state(AdminLogStates.viewing)
    await show_logs_page(callback, state, session)
    await callback.answer()    

async def show_logs_page(callback: CallbackQuery, state: FSMContext, session: AsyncSession):
    data = await state.get_data()
    period = data.get('log_period', 'today')
    page = data.get('log_page', 0)
    per_page = 10
    now = datetime.now()
    if period == "today":
        start = datetime(now.year, now.month, now.day)
        end = now
    elif period == "week":
        start = now - timedelta(days=now.weekday())
        start = datetime(start.year, start.month, start.day)
        end = now
    elif period == "month":
        start = datetime(now.year, now.month, 1)
        end = now
    else:
        await callback.answer("Некорректный период", show_alert=True)
        return

    total, logs = await get_logs(session, start, end, limit=per_page, offset=page * per_page)
    if total == 0:
        text = "📋 Журнал действий пуст за выбранный период."
        builder = InlineKeyboardBuilder()
        builder.button(text="↩️ Назад", callback_data="admin_logs")
        await callback.message.edit_text(text, reply_markup=builder.as_markup())
        return

    lines = [f"📋 Журнал действий ({total} записей, стр. {page+1}/{((total-1)//per_page)+1})"]
    for log in logs:
        time_str = log.timestamp.strftime('%d.%m.%Y %H:%M')
        action_display = ACTION_NAMES.get(log.action, log.action)
        lines.append(
            f"• {time_str} | {action_display} | {log.user_name or log.user_id} | {log.details[:100]}"
        )
    text = "\n".join(lines)

    builder = InlineKeyboardBuilder()
    if page > 0:
        builder.button(text="⬅️ Назад", callback_data="log_page_prev")
    if (page + 1) * per_page < total:
        builder.button(text="➡️ Вперёд", callback_data="log_page_next")
    builder.button(text="↩️ К выбору периода", callback_data="admin_logs")
    builder.adjust(2)
    await callback.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode=None)
    await state.update_data(log_page=page)

@router.callback_query(AdminLogStates.viewing, F.data == "log_page_prev")
async def log_page_prev(callback: CallbackQuery, state: FSMContext, session: AsyncSession):
    data = await state.get_data()
    page = data.get('log_page', 0)
    await state.update_data(log_page=page - 1)
    await show_logs_page(callback, state, session)
    await callback.answer()

@router.callback_query(AdminLogStates.viewing, F.data == "log_page_next")
async def log_page_next(callback: CallbackQuery, state: FSMContext, session: AsyncSession):
    data = await state.get_data()
    page = data.get('log_page', 0)
    await state.update_data(log_page=page + 1)
    await show_logs_page(callback, state, session)
    await callback.answer()
