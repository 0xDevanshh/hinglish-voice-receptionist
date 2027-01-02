/** Every time is shown in the clinic's time zone, wherever the browser is. */
const TIME_ZONE = "Asia/Kolkata";

const time = new Intl.DateTimeFormat("en-IN", {
  timeZone: TIME_ZONE,
  hour: "numeric",
  minute: "2-digit",
});
const day = new Intl.DateTimeFormat("en-IN", {
  timeZone: TIME_ZONE,
  weekday: "short",
  day: "numeric",
  month: "short",
  year: "numeric",
});
const longDay = new Intl.DateTimeFormat("en-IN", {
  timeZone: TIME_ZONE,
  weekday: "long",
  day: "numeric",
  month: "long",
  year: "numeric",
});
const shortDay = new Intl.DateTimeFormat("en-IN", {
  timeZone: TIME_ZONE,
  weekday: "short",
  day: "numeric",
});
// Sweden writes dates as YYYY-MM-DD, which is what date inputs and the backend use.
const isoDay = new Intl.DateTimeFormat("sv-SE", { timeZone: TIME_ZONE });

/** A date without a time, such as "2027-01-04", read as noon at the clinic. */
function atNoon(date: string) {
  return new Date(`${date}T12:00:00+05:30`);
}

export const formatTime = (value: string | Date) => time.format(new Date(value));
export const formatDay = (value: string) => day.format(new Date(value));
export const formatDate = (date: string) => longDay.format(atNoon(date));
export const formatShortDate = (date: string) => shortDay.format(atNoon(date));
export const formatDateTime = (value: string) =>
  `${formatDay(value)}, ${formatTime(value)}`;
/** "14:00:00" in clinic time becomes "2:00 pm". */
export const formatClock = (value: string) =>
  formatTime(`2027-01-01T${value}+05:30`);
export const clinicDate = (value: Date) => isoDay.format(value);

export function addDays(date: string, days: number) {
  return clinicDate(new Date(atNoon(date).getTime() + days * 86_400_000));
}

export function isDate(value: unknown): value is string {
  return (
    typeof value === "string" &&
    /^\d{4}-\d{2}-\d{2}$/.test(value) &&
    !Number.isNaN(atNoon(value).getTime())
  );
}

/** "+919876543210" becomes "98765 43210". */
export function formatPhone(phone: string) {
  const match = /^\+91(\d{5})(\d{5})$/.exec(phone);
  return match ? `${match[1]} ${match[2]}` : phone;
}

export function plural(count: number, one: string, many = `${one}s`) {
  return `${count} ${count === 1 ? one : many}`;
}
