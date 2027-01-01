import type { Metadata } from "next";
import { Appointments } from "@/components/dashboard/appointments";
import { readFilters, toQuery } from "@/lib/filters";
import { clinicDate } from "@/lib/format";
import { getFromBackend, requireUser } from "@/lib/server/backend";
import type { Appointment, Doctor, Page } from "@/lib/types";

export const metadata: Metadata = { title: "Appointments" };

export default async function AppointmentsPage({
  searchParams,
}: PageProps<"/dashboard/appointments">) {
  const user = await requireUser();
  const today = clinicDate(new Date());
  const filters = readFilters(await searchParams, today);
  const [appointments, doctors] = await Promise.all([
    getFromBackend<Page<Appointment>>(`/appointments?${toQuery(filters)}`),
    getFromBackend<Doctor[]>("/doctors"),
  ]);
  return (
    <Appointments
      initial={appointments}
      initialFilters={filters}
      doctors={doctors}
      today={today}
      canManage={user.role === "staff"}
    />
  );
}
