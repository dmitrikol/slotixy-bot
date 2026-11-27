# services/excel_export.py
import tempfile
import os
from datetime import datetime, timedelta
from openpyxl import Workbook
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from database.models import Appointment
from database.crud import get_revenue_stats, get_master_load_stats, get_master_revenue_stats, get_logs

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

async def get_appointments_for_export(session: AsyncSession, start: datetime, end: datetime):
    """Все записи за период с подгруженными связями."""
    stmt = (
        select(Appointment)
        .where(Appointment.start_time >= start, Appointment.start_time < end)
        .order_by(Appointment.start_time)
        .options(selectinload(Appointment.service), selectinload(Appointment.master))
    )
    res = await session.execute(stmt)
    return res.scalars().all()


def create_appointments_excel(appointments) -> str:
    """Создаёт Excel-файл со списком записей и возвращает путь к нему."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Записи"
    headers = [
        "Дата и время", "Услуга", "Мастер", "Клиент (имя)",
        "Никнейм Telegram", "Телефон", "Статус", "Стоимость"
    ]
    ws.append(headers)

    # Словарь перевода статусов
    status_ru = {
        'confirmed': 'Ожидается',
        'completed': 'Выполнена',
        'cancelled': 'Отменена'
    }

    for app in appointments:
        ws.append([
            app.start_time.strftime("%d.%m.%Y %H:%M"),
            app.service.name,
            app.master.name,
            app.client_name,
            app.client_username or "",
            app.client_phone,
            status_ru.get(app.status, app.status),   # <-- здесь замена
            app.service.price
        ])
    # Автоширина столбцов
    for col in ws.columns:
        max_len = 0
        for cell in col:
            try:
                if len(str(cell.value)) > max_len:
                    max_len = len(str(cell.value))
            except:
                pass
        ws.column_dimensions[col[0].column_letter].width = (max_len + 2) * 1.2
    temp_file = tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx")
    wb.save(temp_file.name)
    return temp_file.name


def create_stats_excel(revenue, load, master_revenue, period_name) -> str:
    """Excel со статистикой."""
    wb = Workbook()
    ws = wb.active
    ws.title = f"Статистика {period_name}"
    # шапка
    ws.append(["Показатель", "Значение"])
    ws.append(["Период", period_name])
    total_rev = sum(r[1] for r in revenue) if revenue else 0
    ws.append(["Общая выручка", f"{total_rev} ₽"])
    ws.append([])
    ws.append(["Выручка по услугам", ""])
    if revenue:
        for svc, amount in revenue:
            ws.append([svc, f"{amount} ₽"])
    else:
        ws.append(["Нет данных", ""])
    ws.append([])
    ws.append(["Загрузка мастеров", ""])
    if load:
        for master_name, cnt, minutes in load:
            hours = minutes // 60
            mins = minutes % 60
            rev = next((r[1] for r in master_revenue if r[0] == master_name), 0)
            ws.append([master_name, f"{cnt} зап., {hours} ч {mins} мин, выручка {rev} ₽"])
    else:
        ws.append(["Нет данных", ""])
    for col in ws.columns:
        max_len = 0
        for cell in col:
            try:
                if len(str(cell.value)) > max_len:
                    max_len = len(str(cell.value))
            except:
                pass
        ws.column_dimensions[col[0].column_letter].width = (max_len + 2) * 1.2
    temp_file = tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx")
    wb.save(temp_file.name)
    return temp_file.name


def create_logs_excel(logs) -> str:
    """Excel с журналом действий."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Журнал действий"
    headers = ["Дата и время", "Действие", "Пользователь", "Подробности"]
    ws.append(headers)
    for log in logs:
        ws.append([
            log.timestamp.strftime("%d.%m.%Y %H:%M"),
            ACTION_NAMES.get(log.action, log.action),
            log.user_name or str(log.user_id),
            log.details
        ])
    for col in ws.columns:
        max_len = 0
        for cell in col:
            try:
                if len(str(cell.value)) > max_len:
                    max_len = len(str(cell.value))
            except:
                pass
        ws.column_dimensions[col[0].column_letter].width = (max_len + 2) * 1.2
    temp_file = tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx")
    wb.save(temp_file.name)
    return temp_file.name