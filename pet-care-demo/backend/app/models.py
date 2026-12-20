from __future__ import annotations

from datetime import datetime, time
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import JSON, CheckConstraint, Enum, ForeignKey, Numeric, String, UniqueConstraint, text
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class VoiceModels(Base):
    __tablename__ = "voice_models"

    id: Mapped[int] = mapped_column(primary_key=True)
    stt: Mapped[str] = mapped_column(String(128))
    llm: Mapped[str] = mapped_column(String(128))
    tts: Mapped[str] = mapped_column(String(128))
    voices: Mapped[list[str]] = mapped_column(JSON)


class AppointmentStatus(StrEnum):
    pending = "pending"
    confirmed = "confirmed"
    completed = "completed"
    cancelled = "cancelled"


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email", name="uq_users_email"),
        UniqueConstraint("username", name="uq_users_username"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    username: Mapped[str | None] = mapped_column(String(64, collation="utf8mb4_0900_as_ci"))
    email: Mapped[str | None] = mapped_column(String(254))
    phone: Mapped[str | None] = mapped_column(String(16))
    gender: Mapped[str] = mapped_column(Enum("男", "女", name="user_gender"))
    password_hash: Mapped[str | None] = mapped_column(String(255))
    pets: Mapped[list[Pet]] = relationship(back_populates="owner")


class Pet(Base):
    __tablename__ = "pets"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    deleted: Mapped[bool] = mapped_column(server_default=text("0"))
    species: Mapped[str | None] = mapped_column(String(40))
    breed: Mapped[str | None] = mapped_column(String(80))
    age_years: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    owner: Mapped[User] = relationship(back_populates="pets")
    appointments: Mapped[list[Appointment]] = relationship(back_populates="pet")


class Service(Base):
    __tablename__ = "services"
    __table_args__ = (
        CheckConstraint("price >= 0", name="ck_services_price"),
        CheckConstraint("duration_minutes > 0", name="ck_services_duration"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    duration_minutes: Mapped[int]
    appointments: Mapped[list[Appointment]] = relationship(back_populates="service")


class WorkingHours(Base):
    __tablename__ = "working_hours"
    __table_args__ = (
        CheckConstraint("weekday BETWEEN 0 AND 6", name="ck_working_hours_weekday"),
        CheckConstraint("opens_at < closes_at", name="ck_working_hours_interval"),
    )

    weekday: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    opens_at: Mapped[time]
    closes_at: Mapped[time]


class Appointment(Base):
    __tablename__ = "appointments"

    id: Mapped[int] = mapped_column(primary_key=True)
    pet_id: Mapped[int] = mapped_column(ForeignKey("pets.id"), index=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id"), index=True)
    # MySQL DATETIME stores the UTC wall-clock value without a timezone offset.
    appointment_time: Mapped[datetime] = mapped_column(DATETIME(fsp=6))
    status: Mapped[AppointmentStatus] = mapped_column(
        Enum(AppointmentStatus), server_default=text("'pending'")
    )
    pet: Mapped[Pet] = relationship(back_populates="appointments")
    service: Mapped[Service] = relationship(back_populates="appointments")

class CallRating(Base):
    __tablename__ = "call_ratings"
    __table_args__ = (CheckConstraint("stars BETWEEN 1 AND 5", name="ck_call_rating_stars"),)

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    call_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    stars: Mapped[int]
    tags: Mapped[list[str] | None] = mapped_column(JSON)
    comment: Mapped[str | None] = mapped_column(String(300))

