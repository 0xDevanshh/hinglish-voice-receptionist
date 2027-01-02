/** What the backend sends. Viewers change nothing, and get masked patient details. */
export type User = {
  name: string;
  email: string;
  role: "staff" | "viewer";
  /** Everything they see belongs to this one department. The backend enforces it. */
  hospital: string;
  department: string;
};

/** A patient who logged in with this mobile number and a PIN. */
export type PatientUser = { phone: string };

export type Status = "booked" | "cancelled";
export type Source = "voice" | "chat" | "staff" | "unknown";

export type Doctor = { id: number; name: string; speciality: string };

export type Appointment = {
  id: string;
  doctor: Doctor;
  patient_name: string;
  patient_phone: string;
  start_time: string;
  status: Status;
  source: Source;
  can_change: boolean;
};

export type Page<T> = {
  items: T[];
  total: number;
  page: number;
  page_size: number;
};

export type Summary = {
  today: string;
  booked_today: number;
  cancelled_today: number;
  free_slots_today: number;
  ai_bookings_today: number;
  bookings_by_day: { day: string; count: number }[];
  bookings_by_source: { source: Source; count: number }[];
  upcoming: Appointment[];
};

/** Weekday 0 is Monday. Times are clinic times, such as "14:00:00". */
export type Period = { weekday: number; start_time: string; end_time: string };

export type DoctorOverview = Doctor & {
  schedule: Period[];
  free_slots_today: string[];
};

export type ActivityEvent = {
  id: number;
  action: "booked" | "rescheduled" | "cancelled" | "pin_reset";
  actor: Source;
  staff_email: string | null;
  patient_name: string;
  doctor_name: string;
  old_start_time: string | null;
  new_start_time: string | null;
  created_at: string;
};

/** What anyone may see on the home page. */
export type PublicDoctor = { name: string; speciality: string; schedule: Period[] };

export type PublicHospital = {
  id: number;
  name: string;
  departments: { id: number; name: string; doctors: PublicDoctor[] }[];
};

/** One of the patient's own appointments. */
export type MyBooking = {
  hospital: string;
  department: string;
  doctor_name: string;
  speciality: string;
  start_time: string;
  patient_name: string;
  patient_phone: string;
  status: Status;
};

export type MyAppointments = {
  upcoming: MyBooking[];
  past: MyBooking[];
  cancelled: MyBooking[];
};

export type FreeSlots = { doctor_id: number; date: string; slots: string[] };
