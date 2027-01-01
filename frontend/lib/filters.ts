import { isDate } from "@/lib/format";
import type { Status } from "@/lib/types";

/** Filters for the appointments page. A phone number is never part of them or of the URL. */
export type Filters = {
  day: string;
  doctorId: number | null;
  status: Status | null;
  page: number;
};

type SearchParams = Record<string, string | string[] | undefined>;

const wholeNumber = (value: unknown) =>
  typeof value === "string" && /^[1-9]\d{0,3}$/.test(value)
    ? Number(value)
    : null;

/** Read filters from the page's URL, ignoring anything that is not valid. */
export function readFilters(params: SearchParams, today: string): Filters {
  const { status } = params;
  return {
    day: isDate(params.day) ? params.day : today,
    doctorId: wholeNumber(params.doctor_id),
    status: status === "booked" || status === "cancelled" ? status : null,
    page: wholeNumber(params.page) ?? 1,
  };
}

export function toQuery({ day, doctorId, status, page }: Filters) {
  const query = new URLSearchParams({ day });
  if (doctorId) query.set("doctor_id", String(doctorId));
  if (status) query.set("status", status);
  if (page > 1) query.set("page", String(page));
  return query.toString();
}
