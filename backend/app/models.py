import uuid
from datetime import datetime, time
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# PostgreSQL reports this name when two bookings want the same slot.
BOOKED_SLOT_INDEX = "uq_appointments_doctor_start_booked"


class AppointmentStatus(StrEnum):
    BOOKED = "booked"
    CANCELLED = "cancelled"


class Base(DeclarativeBase):
    pass


class Doctor(Base):
    __tablename__ = "doctors"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    speciality: Mapped[str] = mapped_column(String(100))
    active: Mapped[bool] = mapped_column(server_default=text("true"))


class DoctorSchedule(Base):
    """One working period. A lunch break is the gap between two periods."""

    __tablename__ = "doctor_schedules"
    __table_args__ = (
        UniqueConstraint("doctor_id", "weekday", "start_time", name="uq_doctor_schedules_period"),
        CheckConstraint("weekday BETWEEN 0 AND 6", name="ck_doctor_schedules_weekday"),
        CheckConstraint("start_time < end_time", name="ck_doctor_schedules_order"),
        CheckConstraint(
            "extract(epoch FROM start_time) % 1800 = 0 AND extract(epoch FROM end_time) % 1800 = 0",
            name="ck_doctor_schedules_half_hour",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"))
    weekday: Mapped[int] = mapped_column(SmallInteger)  # 0 = Monday, 6 = Sunday
    start_time: Mapped[time]  # Clinic time (Asia/Kolkata)
    end_time: Mapped[time]


class Appointment(Base):
    __tablename__ = "appointments"
    __table_args__ = (
        # One doctor cannot have two booked appointments at the same time. Cancelled
        # rows are not in the index, so a cancelled slot can be booked again.
        Index(
            BOOKED_SLOT_INDEX,
            "doctor_id",
            "start_time",
            unique=True,
            postgresql_where=text("status = 'booked'"),
        ),
        Index("ix_appointments_patient_phone", "patient_phone", "start_time"),
        CheckConstraint("status IN ('booked', 'cancelled')", name="ck_appointments_status"),
        # Without this, 10:00 and 10:15 could overlap and still pass the unique index.
        CheckConstraint(
            "extract(epoch FROM start_time) % 1800 = 0", name="ck_appointments_half_hour"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"))
    patient_name: Mapped[str] = mapped_column(String(100))
    patient_phone: Mapped[str] = mapped_column(String(13))
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(10), server_default=text("'booked'"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    doctor: Mapped[Doctor] = relationship(lazy="joined", innerjoin=True)

    # Read database-generated values, such as updated_at, as part of each write.
    __mapper_args__ = {"eager_defaults": True}
