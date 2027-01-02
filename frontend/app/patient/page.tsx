import { Info } from "lucide-react";
import Link from "next/link";
import { MyAppointments } from "@/components/patient/my-appointments";
import { CALL_PANEL } from "@/lib/login";
import { getFromBackend, requirePatient } from "@/lib/server/backend";
import type { MyAppointments as Appointments } from "@/lib/types";

export default async function PatientPage() {
  await requirePatient();
  const appointments = await getFromBackend<Appointments>(
    "/patient/appointments",
    "patient",
  );
  return (
    <>
      <p className="flex items-start gap-2.5 rounded-2xl bg-accent px-4 py-3 text-sm">
        <Info aria-hidden className="mt-0.5 size-4 shrink-0 text-primary" />
        <span>
          To change or cancel an appointment,{" "}
          <Link href={CALL_PANEL} className="font-medium text-primary underline underline-offset-4">
            call the receptionist
          </Link>{" "}
          and give your mobile number and PIN. If a booking is missing, please ask the clinic’s
          staff.
        </span>
      </p>
      <MyAppointments {...appointments} />
    </>
  );
}
