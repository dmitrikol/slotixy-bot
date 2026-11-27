from datetime import datetime, timedelta

def generate_all_start_times(date: datetime.date, start_hour=9, end_hour=18, step_min=30, min_start: datetime = None):
    """
    Генерирует список возможных начал записи на заданную дату.
    min_start — минимально допустимое время (обычно datetime.now()).
    Слоты, которые раньше этого времени, отбрасываются.
    """
    slots = []
    current = datetime(date.year, date.month, date.day, start_hour, 0)
    end = datetime(date.year, date.month, date.day, end_hour, 0)
    while current < end:
        slots.append(current)
        current += timedelta(minutes=step_min)

    # Фильтруем прошедшие слоты, если передан min_start
    if min_start:
        slots = [s for s in slots if s >= min_start]
    return slots