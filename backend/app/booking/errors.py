"""Booking problems that the voice agent can explain to a patient.

Messages must never contain patient names or phone numbers.
"""


class BookingError(Exception):
    code = "booking_error"
    message = "The booking request could not be completed."

    def __init__(self) -> None:
        super().__init__(self.message)


class DoctorNotFound(BookingError):
    code = "doctor_not_found"
    message = "This doctor was not found."


class DoctorInactive(BookingError):
    code = "doctor_inactive"
    message = "This doctor is not taking appointments."


class AppointmentNotFound(BookingError):
    code = "appointment_not_found"
    message = "No appointment was found for these details."


class AppointmentNotActive(BookingError):
    code = "appointment_not_active"
    message = "This appointment is already cancelled or its time has passed."


class SlotUnavailable(BookingError):
    code = "slot_unavailable"
    message = "This slot is already booked. Please choose another time."


class PastTime(BookingError):
    code = "past_time"
    message = "This time has already passed."


class OutsideSchedule(BookingError):
    code = "outside_schedule"
    message = "The doctor does not see patients at this time."


class InvalidSlotTime(BookingError):
    code = "invalid_slot_time"
    message = "Appointments start on the hour or half hour, and need a time zone."


class InvalidPhoneNumber(BookingError):
    code = "invalid_phone_number"
    message = "Please give a valid 10-digit Indian mobile number."


class InvalidPatientName(BookingError):
    code = "invalid_patient_name"
    message = "Please give a patient name of 1 to 100 characters."


class PatientAlreadyExists(BookingError):
    """Another call registered this number after we checked it. Its PIN must be checked first."""

    code = "pin_needed_again"
    message = "Please give the PIN for this mobile number again."


class SameTime(BookingError):
    code = "same_time"
    message = "The appointment is already at this time."
