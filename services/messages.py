def format_confirmation(service, master, start_time):
    text = (
        "✅ <b>Запись подтверждена!</b>\n\n"
        f"🛠 Услуга: {service.name}\n"
        f"👤 Мастер: {master.name}\n"
        f"📅 Дата: {format_date_ru(start_time)}\n"
        f"⏰ Время: {start_time.strftime('%H:%M')} (длительность {service.duration} мин.)\n"
    )
    if service.price:
        text += f"💰 Стоимость: {service.price} ₽\n"
    text += "\nСпасибо за доверие! Ждём вас."
    return text

MONTHS = {
    1: 'января', 2: 'февраля', 3: 'марта', 4: 'апреля',
    5: 'мая', 6: 'июня', 7: 'июля', 8: 'августа',
    9: 'сентября', 10: 'октября', 11: 'ноября', 12: 'декабря'
}

def format_date_ru(date_obj, with_year=True):
    """Возвращает дату в формате '21 июля 2026' или '21 июля'."""
    day = date_obj.day
    month = MONTHS[date_obj.month]
    if with_year:
        return f"{day} {month} {date_obj.year}"
    return f"{day} {month}"

def format_datetime_ru(dt):
    """Возвращает дату и время: '21 июля 2026, 14:30'."""
    return f"{format_date_ru(dt)}, {dt.strftime('%H:%M')}" 
    
NOMINATIVE_MONTHS = {
    1: 'Январь', 2: 'Февраль', 3: 'Март', 4: 'Апрель',
    5: 'Май', 6: 'Июнь', 7: 'Июль', 8: 'Август',
    9: 'Сентябрь', 10: 'Октябрь', 11: 'Ноябрь', 12: 'Декабрь'
}       