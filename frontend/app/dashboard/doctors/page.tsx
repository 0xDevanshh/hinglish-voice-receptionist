import type { Metadata } from "next";
import { Doctors } from "@/components/dashboard/doctors";
import { getFromBackend, requireUser } from "@/lib/server/backend";
import type { DoctorOverview } from "@/lib/types";

export const metadata: Metadata = { title: "Doctors" };

export default async function DoctorsPage() {
  await requireUser();
  return (
    <Doctors initial={await getFromBackend<DoctorOverview[]>("/dashboard/doctors")} />
  );
}
