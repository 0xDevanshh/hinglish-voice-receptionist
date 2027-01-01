/** What the backend sends. Viewers can look at everything but change nothing. */
export type User = { email: string; role: "staff" | "viewer" };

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

export type DoctorOverview = Doctor & {
  schedule: { weekday: number; start_time: string; end_time: string }[];
  free_slots_today: string[];
};

export type ActivityEvent = {
  id: number;
  action: "booked" | "rescheduled" | "cancelled";
  actor: Source;
  staff_email: string | null;
  patient_name: string;
  doctor_name: string;
  old_start_time: string | null;
  new_start_time: string | null;
  created_at: string;
};

export type FreeSlots = { doctor_id: number; date: string; slots: string[] };
