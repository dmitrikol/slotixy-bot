# keyboards/inline.py
from aiogram.utils.keyboard import InlineKeyboardBuilder

def services_keyboard(services):
    builder = InlineKeyboardBuilder()
    for s in services:
        builder.button(text=f"{s.name} ({s.duration} мин.)", callback_data=f"service_{s.id}")
    builder.adjust(1)
    return builder.as_markup()

def times_keyboard(slots):
    builder = InlineKeyboardBuilder()
    for slot in slots:
        builder.button(text=slot.strftime("%H:%M"), callback_data=f"time_{slot.isoformat()}")
    builder.adjust(4)
    return builder.as_markup()

def my_appointments_keyboard(appointment_id: int):
    builder = InlineKeyboardBuilder()
    builder.button(text="❌ Отменить", callback_data=f"cancel_app_{appointment_id}")
    builder.button(text="🔄 Перенести", callback_data=f"reschedule_app_{appointment_id}")
    builder.adjust(2)
    return builder.as_markup()

# ========== АДМИН-КЛАВИАТУРЫ ==========
def admin_main_menu():
    builder = InlineKeyboardBuilder()
    builder.button(text="📋 Список услуг", callback_data="admin_list_services")
    builder.button(text="👥 Список мастеров", callback_data="admin_list_masters")
    builder.button(text="➕ Добавить услугу", callback_data="admin_add_service")
    builder.button(text="➕ Добавить мастера", callback_data="admin_add_master")
    builder.button(text="🔗 Управление связями", callback_data="admin_link")
    builder.button(text="⚙️ Настройки", callback_data="admin_settings")
    builder.button(text="📊 Статистика", callback_data="admin_stats")
    builder.button(text="📥 Экспорт в Excel", callback_data="admin_export")
    builder.button(text="📋 Журнал действий", callback_data="admin_logs")
    builder.button(text="🗓 Расписание", callback_data="admin_schedule_list")
    builder.adjust(2)
    return builder.as_markup()

def admin_services_list(services, page=0, per_page=5):
    builder = InlineKeyboardBuilder()
    start = page * per_page
    end = start + per_page
    for s in services[start:end]:
        builder.button(text=f"❌ {s.name}", callback_data=f"admin_del_service_{s.id}")
    # навигация
    if page > 0:
        builder.button(text="◀️ Назад", callback_data=f"admin_services_page_{page-1}")
    if end < len(services):
        builder.button(text="▶️ Вперёд", callback_data=f"admin_services_page_{page+1}")
    builder.button(text="↩️ В админ-меню", callback_data="admin_back")
    builder.adjust(1)
    return builder.as_markup()

def admin_masters_list(masters, page=0, per_page=5):
    builder = InlineKeyboardBuilder()
    start = page * per_page
    end = start + per_page
    for m in masters[start:end]:
        builder.button(text=f"❌ {m.name}", callback_data=f"admin_del_master_{m.id}")
    if page > 0:
        builder.button(text="◀️ Назад", callback_data=f"admin_masters_page_{page-1}")
    if end < len(masters):
        builder.button(text="▶️ Вперёд", callback_data=f"admin_masters_page_{page+1}")
    builder.button(text="↩️ В админ-меню", callback_data="admin_back")
    builder.adjust(1)
    return builder.as_markup()