# database/crud.py
from config import ADMINS
from sqlalchemy import select, and_, delete
from sqlalchemy.orm import selectinload
from datetime import datetime, timedelta, date
from sqlalchemy import func, extract, select, and_
from .models import (
    Service, Master, Appointment, Setting, Schedule, AuditLog,
    master_services
)

def is_admin(user_id: int) -> bool:
    return user_id in ADMINS

# =================== УСЛУГИ ===================
async def get_services(session):
    result = await session.execute(select(Service))
    return result.scalars().all()

async def get_service_by_id(session, service_id: int):
    return await session.get(Service, service_id)

async def delete_service(session, service_id: int) -> bool:
    service = await session.get(Service, service_id)
    if not service:
        return False
    # Нельзя удалять услугу с записями
    has = await session.execute(
        select(Appointment.id).where(Appointment.service_id == service_id).limit(1)
    )
    if has.first():
        return False
    # Чистим связку мастер-услуга, чтобы не нарушать внешние ключи
    await session.execute(
        delete(master_services).where(master_services.c.service_id == service_id)
    )
    await session.delete(service)
    await session.commit()
    return True


# =================== МАСТЕРА ===================
async def get_masters(session):
    result = await session.execute(select(Master))
    return result.scalars().all()

async def delete_master(session, master_id: int) -> bool:
    master = await session.get(Master, master_id)
    if not master:
        return False
    # Нельзя удалять мастера с записями
    has = await session.execute(
        select(Appointment.id).where(Appointment.master_id == master_id).limit(1)
    )
    if has.first():
        return False
    # Сначала чистим связки и расписание, чтобы не оставлять «сирот»
    await session.execute(
        delete(master_services).where(master_services.c.master_id == master_id)
    )
    await session.execute(delete(Schedule).where(Schedule.master_id == master_id))
    await session.delete(master)
    await session.commit()
    return True

# В начало файла, если ещё нет
from sqlalchemy.orm import selectinload

async def get_master_by_telegram_id(session, telegram_id: int):
    """Возвращает мастера по его Telegram ID."""
    stmt = select(Master).where(Master.telegram_id == telegram_id)
    result = await session.execute(stmt)
    return result.scalars().first()

async def is_master(session, telegram_id: int) -> bool:
    return await get_master_by_telegram_id(session, telegram_id) is not None

async def get_master_appointments(session, master_id: int, only_confirmed: bool = True):
    """Записи мастера: будущие подтверждённые (и выполненные/отменённые при need_all)."""
    stmt = select(Appointment).where(Appointment.master_id == master_id)
    if only_confirmed:
        stmt = stmt.where(Appointment.status == 'confirmed')
    stmt = stmt.order_by(Appointment.start_time).options(
        selectinload(Appointment.service),
        selectinload(Appointment.master)
    )
    result = await session.execute(stmt)
    return result.scalars().all()

async def complete_appointment(session, appointment_id: int) -> bool:
    app = await session.get(Appointment, appointment_id)
    if not app or app.status != 'confirmed':
        return False
    app.status = 'completed'
    await session.commit()
    return True
    


# =================== ЗАПИСИ ===================
async def create_appointment(
    session, client_id: int, master_id: int, service_id: int,
    start: datetime, end: datetime,
    client_name: str = '', client_phone: str = '',
    client_username: str = None   # <-- добавить
):
    app = Appointment(
        client_id=client_id,
        master_id=master_id,
        service_id=service_id,
        start_time=start,
        end_time=end,
        client_name=client_name,
        client_phone=client_phone,
        client_username=client_username,   # <-- сохраняем
        status='confirmed'
    )
    session.add(app)
    await session.commit()
    return app

async def get_available_masters(
    session, service_id: int, start: datetime, duration_min: int
):
    """Возвращает мастеров, которые:
    - оказывают услугу,
    - не имеют подтверждённых записей на это время,
    - и работают в эти часы согласно расписанию.
    """
    end = start + timedelta(minutes=duration_min)

    # Мастера, оказывающие услугу
    capable_subq = select(master_services.c.master_id).where(
        master_services.c.service_id == service_id
    )

    # Занятые в этом слоте мастера
    busy_subq = select(Appointment.master_id).where(
        and_(
            Appointment.status == 'confirmed',
            Appointment.start_time < end,
            Appointment.end_time > start
        )
    )

    # Все мастера, которые могут и не заняты (без учёта расписания)
    stmt = select(Master).where(
        Master.id.in_(capable_subq),
        Master.id.notin_(busy_subq)
    )
    result = await session.execute(stmt)
    candidates = result.scalars().all()

    # Дополнительная проверка по расписанию
    available = []
    for master in candidates:
        if await is_master_available_for_slot(session, master.id, start, duration_min):
            available.append(master)
    return available

async def get_client_appointments(session, client_id: int):
    """Подтверждённые записи клиента с подгруженными мастером и услугой."""
    stmt = (
        select(Appointment)
        .where(
            Appointment.client_id == client_id,
            Appointment.status == 'confirmed'
        )
        .order_by(Appointment.start_time)
        .options(
            selectinload(Appointment.service),
            selectinload(Appointment.master)
        )
    )
    result = await session.execute(stmt)
    return result.scalars().all()

async def get_client_all_appointments(session, client_id: int, limit: int = 30):
    """Возвращает ВСЕ записи клиента (любые статусы)."""
    stmt = (
        select(Appointment)
        .where(Appointment.client_id == client_id)
        .order_by(Appointment.start_time.desc())
        .limit(limit)
        .options(
            selectinload(Appointment.service),
            selectinload(Appointment.master)
        )
    )
    result = await session.execute(stmt)
    return result.scalars().all()

async def cancel_appointment(session, appointment_id: int) -> bool:
    app = await session.get(Appointment, appointment_id)
    if not app:
        return False
    app.status = 'cancelled'
    await session.commit()
    return True

async def get_appointment_by_id(session, appointment_id: int):
    return await session.get(
        Appointment,
        appointment_id,
        options=[selectinload(Appointment.service), selectinload(Appointment.master)]
    )


# =================== НАСТРОЙКИ ===================
async def get_setting(session, key: str, default: str = '') -> str:
    setting = await session.get(Setting, key)
    return setting.value if setting else default

async def set_setting(session, key: str, value: str):
    setting = await session.get(Setting, key)
    if setting:
        setting.value = value
    else:
        setting = Setting(key=key, value=value)
        session.add(setting)
    await session.commit()


# =================== РАСПИСАНИЕ ===================
# ... в начале файла
from sqlalchemy import select, and_, delete

async def get_master_schedule(session, master_id: int) -> dict:
    """
    Возвращает расписание мастера в виде:
    { day_of_week: [(time_start, time_end), ...], ... }
    Для дней без записей ключ отсутствует.
    """
    stmt = select(Schedule).where(Schedule.master_id == master_id).order_by(Schedule.day_of_week, Schedule.start_time)
    result = await session.execute(stmt)
    rows = result.scalars().all()
    schedule = {}
    for row in rows:
        schedule.setdefault(row.day_of_week, []).append((row.start_time, row.end_time))
    return schedule

async def set_master_schedule(session, master_id: int, schedule_data: dict):
    """
    schedule_data = {
        0: [('09:00', '13:00'), ('14:00', '18:00')],
        1: [('10:00', '18:00')],
        ...
    }
    Полностью заменяет расписание мастера.
    """
    # Удаляем старые записи
    await session.execute(delete(Schedule).where(Schedule.master_id == master_id))
    # Вставляем новые
    for day, intervals in schedule_data.items():
        for start_str, end_str in intervals:
            start_time = datetime.strptime(start_str, '%H:%M').time()
            end_time = datetime.strptime(end_str, '%H:%M').time()
            session.add(Schedule(
                master_id=master_id,
                day_of_week=day,
                start_time=start_time,
                end_time=end_time
            ))
    await session.commit()

async def is_master_available_for_slot(session, master_id: int, start: datetime, duration_min: int) -> bool:
    """Проверяет, что весь слот [start, start+duration) укладывается хотя бы в один рабочий интервал дня."""
    end = start + timedelta(minutes=duration_min)
    schedule = await get_master_schedule(session, master_id)
    day = start.weekday()  # 0 = ПН
    if day not in schedule:
        return False
    # Проверяем, что слот полностью входит в один из интервалов
    for work_start, work_end in schedule[day]:
        work_start_dt = datetime.combine(start.date(), work_start)
        work_end_dt = datetime.combine(start.date(), work_end)
        if start >= work_start_dt and end <= work_end_dt:
            return True
    return False


# =================== СВЯЗИ МАСТЕР-УСЛУГА ===================
async def unlink_master_service(session, master_id: int, service_id: int) -> bool:
    result = await session.execute(
        delete(master_services).where(
            master_services.c.master_id == master_id,
            master_services.c.service_id == service_id,
        )
    )
    await session.commit()
    return bool(result.rowcount)

async def get_appointments_for_reminder(session, hours_before: int, reminder_field: str):
    """
    Возвращает подтверждённые записи, которые должны получить напоминание,
    но ещё не получили.
    hours_before: за сколько часов до начала отправлять
    reminder_field: имя столбца ('reminder_24h_sent' или 'reminder_1h_sent')
    """
    now = datetime.now()
    target_start = now + timedelta(hours=hours_before)
    # Окно в 5 минут, чтобы избежать повторной отправки при частых проверках
    window_start = target_start - timedelta(minutes=5)
    window_end = target_start + timedelta(minutes=5)

    field = getattr(Appointment, reminder_field)
    stmt = select(Appointment).where(
        and_(
            Appointment.status == 'confirmed',
            Appointment.start_time >= window_start,
            Appointment.start_time <= window_end,
            field == False
        )
    ).options(
        selectinload(Appointment.master),
        selectinload(Appointment.service)
    )
    result = await session.execute(stmt)
    return result.scalars().all()

async def mark_reminder_sent(session, appointment_id: int, reminder_field: str):
    """Отмечает, что напоминание отправлено."""
    app = await session.get(Appointment, appointment_id)
    if app:
        setattr(app, reminder_field, True)
        await session.commit()

async def get_master_with_services(session, master_id: int):
    """Возвращает мастера с подгруженными услугами."""
    stmt = (
        select(Master)
        .where(Master.id == master_id)
        .options(selectinload(Master.services))
    )
    result = await session.execute(stmt)
    return result.scalars().first()

async def get_services_not_for_master(session, master_id: int):
    """Возвращает услуги, которые НЕ привязаны к данному мастеру."""
    # ID услуг, которые уже есть у мастера
    sub = select(master_services.c.service_id).where(master_services.c.master_id == master_id)
    stmt = select(Service).where(Service.id.notin_(sub))
    result = await session.execute(stmt)
    return result.scalars().all()

async def link_master_service(session, master_id: int, service_id: int) -> bool:
    """Добавляет связь мастер-услуга. Возвращает True, если успешно."""
    master = await session.get(Master, master_id)
    service = await session.get(Service, service_id)
    if not master or not service:
        return False
    exists = await session.execute(
        select(master_services.c.master_id).where(
            master_services.c.master_id == master_id,
            master_services.c.service_id == service_id,
        )
    )
    if exists.first():
        return False  # уже существует
    await session.execute(
        master_services.insert().values(master_id=master_id, service_id=service_id)
    )
    await session.commit()
    return True        

async def get_revenue_stats(session, start_date: datetime, end_date: datetime):
    """Выручка по услугам за период [start_date, end_date) (только выполненные записи)."""
    stmt = (
        select(Service.name, func.sum(Service.price).label('total'))
        .join(Appointment.service)
        .where(
            Appointment.status == 'completed',
            Appointment.start_time >= start_date,
            Appointment.start_time < end_date
        )
        .group_by(Service.name)
        .order_by(func.sum(Service.price).desc())
    )
    result = await session.execute(stmt)
    return result.all()  # список кортежей (service_name, total)

async def get_master_load_stats(session, start_date: datetime, end_date: datetime):
    stmt = (
        select(
            Master.name,
            func.count(Appointment.id).label('cnt'),
            func.coalesce(func.sum(Service.duration), 0).label('total_minutes')
        )
        .join(Appointment.master)
        .join(Appointment.service)
        .where(
            Appointment.status.in_(['completed', 'confirmed']),
            Appointment.start_time >= start_date,
            Appointment.start_time < end_date
        )
        .group_by(Master.name)
        .order_by(func.count(Appointment.id).desc())
    )
    result = await session.execute(stmt)
    return result.all()

async def get_master_revenue_stats(session, start_date: datetime, end_date: datetime):
    """Выручка по мастерам (только выполненные записи)."""
    stmt = (
        select(
            Master.name,
            func.coalesce(func.sum(Service.price), 0).label('revenue')
        )
        .join(Appointment.master)
        .join(Appointment.service)
        .where(
            Appointment.status == 'completed',
            Appointment.start_time >= start_date,
            Appointment.start_time < end_date
        )
        .group_by(Master.name)
        .order_by(func.sum(Service.price).desc())
    )
    result = await session.execute(stmt)
    return result.all()    

async def add_log(session, user_id: int, user_name: str, action: str, details: str = ''):
    log = AuditLog(
        user_id=user_id,
        user_name=user_name,
        action=action,
        details=details
    )
    session.add(log)
    await session.commit()

async def get_logs(session, start_date: datetime, end_date: datetime, limit: int = 10, offset: int = 0):
    count_stmt = select(func.count()).select_from(AuditLog).where(
        and_(AuditLog.timestamp >= start_date, AuditLog.timestamp < end_date)
    )
    total = (await session.execute(count_stmt)).scalar()

    stmt = (
        select(AuditLog)
        .where(and_(AuditLog.timestamp >= start_date, AuditLog.timestamp < end_date))
        .order_by(AuditLog.timestamp.desc())
        .limit(limit)
        .offset(offset)
    )
    result = await session.execute(stmt)
    return total, result.scalars().all() 

async def get_master_busy_dates(session, master_id: int, year: int, month: int):
    """Возвращает set из дней (чисел), на которые есть подтверждённые записи."""
    start = datetime(year, month, 1)
    if month == 12:
        end = datetime(year + 1, 1, 1)
    else:
        end = datetime(year, month + 1, 1)

    stmt = (
        select(func.date(Appointment.start_time))
        .where(
            Appointment.master_id == master_id,
            Appointment.status == 'confirmed',
            Appointment.start_time >= start,
            Appointment.start_time < end
        )
        .distinct()
    )
    result = await session.execute(stmt)
    return {row[0] for row in result}  # вернёт set из строк вида "2026-07-22"    

async def get_master_appointments_by_date(session, master_id: int, date_obj: date):
    start_dt = datetime(date_obj.year, date_obj.month, date_obj.day)
    end_dt = start_dt + timedelta(days=1)
    stmt = (
        select(Appointment)
        .where(
            Appointment.master_id == master_id,
            Appointment.status == 'confirmed',
            Appointment.start_time >= start_dt,
            Appointment.start_time < end_dt
        )
        .order_by(Appointment.start_time)
        .options(selectinload(Appointment.service), selectinload(Appointment.master))
    )
    result = await session.execute(stmt)
    return result.scalars().all()    