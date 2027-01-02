import { formatClock } from "@/lib/format";
import type { Period } from "@/lib/types";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

/** Puts days with the same hours together, such as "Mon to Sat" and "9:00 am to 1:00 pm". */
export function describeSchedule(schedule: Period[]) {
  const daysByHours = new Map<string, number[]>();
  DAYS.forEach((_, weekday) => {
    const hours = schedule
      .filter((period) => period.weekday === weekday)
      .map(
        (period) =>
          `${formatClock(period.start_time)} to ${formatClock(period.end_time)}`,
      )
      .join(", ");
    if (hours) daysByHours.set(hours, [...(daysByHours.get(hours) ?? []), weekday]);
  });
  return [...daysByHours].map(([hours, days]) => ({ days: nameDays(days), hours }));
}

function nameDays(days: number[]) {
  const first = days[0];
  const last = days[days.length - 1];
  const inARow = last - first === days.length - 1;
  return inARow && days.length > 2
    ? `${DAYS[first]} to ${DAYS[last]}`
    : days.map((day) => DAYS[day]).join(", ");
}
