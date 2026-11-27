# database/models.py
from sqlalchemy import (
    Column, Integer, String, Text, DateTime, Time, Boolean,
    ForeignKey, Table, CheckConstraint
)
from sqlalchemy.orm import relationship, declarative_base
from datetime import datetime

Base = declarative_base()

# ... далее остальной код без изменений (Master, Service, Appointment, Setting, Schedule)

# Таблица-связка мастер-услуга (многие ко многим)
master_services = Table(
    'master_services',
    Base.metadata,
    Column('master_id', ForeignKey('masters.id'), primary_key=True),
    Column('service_id', ForeignKey('services.id'), primary_key=True)
)

class Master(Base):
    __tablename__ = 'masters'
    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    telegram_id = Column(Integer, unique=True)  # для уведомлений мастеру

    services = relationship('Service', secondary=master_services, back_populates='masters')
    appointments = relationship('Appointment', back_populates='master')

class Service(Base):
    __tablename__ = 'services'
    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    duration = Column(Integer, nullable=False)  # в минутах
    price = Column(Integer, default=0)

    masters = relationship('Master', secondary=master_services, back_populates='services')
    appointments = relationship('Appointment', back_populates='service')

class Appointment(Base):
    __tablename__ = 'appointments'
    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, nullable=False)
    client_name = Column(String, default='')
    client_phone = Column(String, default='')
    client_username = Column(String, nullable=True, default=None)   # ← новое
    master_id = Column(Integer, ForeignKey('masters.id'))
    service_id = Column(Integer, ForeignKey('services.id'))
    start_time = Column(DateTime, nullable=False)
    end_time = Column(DateTime, nullable=False)
    status = Column(String, default='confirmed')
    reminder_24h_sent = Column(Boolean, default=False)
    reminder_1h_sent = Column(Boolean, default=False)

    master = relationship('Master', back_populates='appointments')
    service = relationship('Service', back_populates='appointments')

class Setting(Base):
    __tablename__ = 'settings'
    key = Column(String, primary_key=True)
    value = Column(Text, default='')

class Schedule(Base):
    __tablename__ = 'schedule'
    id = Column(Integer, primary_key=True)
    master_id = Column(Integer, ForeignKey('masters.id'), nullable=False)
    day_of_week = Column(Integer, nullable=False)
    start_time = Column(Time, nullable=False)
    end_time = Column(Time, nullable=False)

    __table_args__ = (
        CheckConstraint('day_of_week BETWEEN 0 AND 6', name='check_day_of_week'),
    )

class AuditLog(Base):
    __tablename__ = 'audit_log'
    id = Column(Integer, primary_key=True)
    timestamp = Column(DateTime, default=datetime.now)
    user_id = Column(Integer)              # Telegram ID пользователя (0 = система)
    user_name = Column(String, default='')  # Имя или username (опционально)
    action = Column(String, nullable=False) # Тип действия
    details = Column(Text, default='')      # Подробности    