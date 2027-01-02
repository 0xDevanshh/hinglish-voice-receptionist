import uuid
from datetime import date, datetime, time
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


class AppointmentSource(StrEnum):
    """Who made an appointment, or a change to it."""

    VOICE = "voice"
    CHAT = "chat"  # Patients could type until January 2027. Old appointments keep this.
    STAFF = "staff"
    UNKNOWN = "unknown"  # Made before we recorded this


class AppointmentAction(StrEnum):
    BOOKED = "booked"
    RESCHEDULED = "rescheduled"
    CANCELLED = "cancelled"
    PIN_RESET = "pin_reset"  # Staff could do this until January 2027. Old entries keep it.


class StaffRole(StrEnum):
    STAFF = "staff"  # Can view and manage appointments
    VIEWER = "viewer"  # Can look at everything, patient details included, but change nothing


class Base(DeclarativeBase):
    pass


class Hospital(Base):
    __tablename__ = "hospitals"
    __table_args__ = (UniqueConstraint("name", name="uq_hospitals_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))


class Department(Base):
    """A department of one hospital. Another hospital may have one with the same name."""

    __tablename__ = "departments"
    __table_args__ = (
        UniqueConstraint("hospital_id", "name", name="uq_departments_hospital_id_name"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id"))
    name: Mapped[str] = mapped_column(String(100))

    hospital: Mapped[Hospital] = relationship(lazy="joined", innerjoin=True)


class Doctor(Base):
    __tablename__ = "doctors"
    __table_args__ = (Index("ix_doctors_department_id", "department_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"))
    name: Mapped[str] = mapped_column(String(100))
    speciality: Mapped[str] = mapped_column(String(100))
    active: Mapped[bool] = mapped_column(server_default=text("true"))

    department: Mapped[Department] = relationship(lazy="joined", innerjoin=True)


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
        Index("ix_appointments_start_time", "start_time"),
        Index("ix_appointments_patient_id", "patient_id", "start_time"),
        Index("ix_appointments_created_at", "created_at"),
        CheckConstraint(
            "source IN ('voice', 'chat', 'staff', 'unknown')", name="ck_appointments_source"
        ),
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
    source: Mapped[str] = mapped_column(String(10), server_default=text("'unknown'"))
    # The patient who may see and change this appointment with their PIN. None for older and
    # staff bookings, which only staff can see.
    patient_id: Mapped[int | None] = mapped_column(ForeignKey("patients.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    doctor: Mapped[Doctor] = relationship(lazy="joined", innerjoin=True)

    # Read database-generated values, such as updated_at, as part of each write.
    __mapper_args__ = {"eager_defaults": True}


class StaffUser(Base):
    __tablename__ = "staff_users"
    __table_args__ = (
        # Emails are stored in lower case, so the unique rule ignores capital letters.
        UniqueConstraint("email", name="uq_staff_users_email"),
        CheckConstraint("email = lower(email)", name="ck_staff_users_email_lower"),
        CheckConstraint("role IN ('staff', 'viewer')", name="ck_staff_users_role"),
        Index("ix_staff_users_department_id", "department_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str | None] = mapped_column(String(100))  # None only before they are assigned
    # The only department whose data they can see. Without one, they cannot log in.
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"))
    email: Mapped[str] = mapped_column(String(254))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(10))
    active: Mapped[bool] = mapped_column(server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    department: Mapped[Department | None] = relationship(lazy="joined")


class StaffSession(Base):
    """A login. Only a hash of the cookie is stored, so this table cannot be used to log in."""

    __tablename__ = "staff_sessions"
    __table_args__ = (Index("ix_staff_sessions_user_id", "user_id"),)

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("staff_users.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Patient(Base):
    """A patient, known by mobile number and PIN. Separate from staff, so it can never become one.

    Created in the same transaction as the first booking. Nobody has proved that they own the
    number: a real clinic should check it with a one-time code.
    """

    __tablename__ = "patients"
    __table_args__ = (UniqueConstraint("phone", name="uq_patients_phone"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    phone: Mapped[str] = mapped_column(String(13))
    pin_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PatientSession(Base):
    """A patient's login in one browser. Only a hash of the cookie is stored."""

    __tablename__ = "patient_logins"
    __table_args__ = (Index("ix_patient_logins_user_id", "user_id"),)

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PinAttempts(Base):
    """Recent wrong PINs for one mobile number or one IP address, by voice and on the website."""

    __tablename__ = "pin_attempts"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)  # A keyed hash, not the number
    failures: Mapped[int]
    last_failed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CallCount(Base):
    """Voice calls started on one day by one IP address, or by all visitors together."""

    __tablename__ = "call_counts"

    day: Mapped[date] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(64), primary_key=True)  # A keyed hash, or "all"
    calls: Mapped[int]


class AppointmentEvent(Base):
    """One change to an appointment. Saved in the same transaction as the change itself."""

    __tablename__ = "appointment_events"
    __table_args__ = (
        Index("ix_appointment_events_created_at", "created_at"),
        Index("ix_appointment_events_appointment_id", "appointment_id"),
        CheckConstraint(
            "action IN ('booked', 'rescheduled', 'cancelled', 'pin_reset')",
            name="ck_appointment_events_action",
        ),
        CheckConstraint(
            "actor IN ('voice', 'chat', 'staff', 'unknown')", name="ck_appointment_events_actor"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    appointment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("appointments.id"))
    action: Mapped[str] = mapped_column(String(12))
    actor: Mapped[str] = mapped_column(String(10))
    staff_user_id: Mapped[int | None] = mapped_column(ForeignKey("staff_users.id"))
    old_start_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    new_start_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    appointment: Mapped[Appointment] = relationship()
    staff_user: Mapped[StaffUser | None] = relationship()
