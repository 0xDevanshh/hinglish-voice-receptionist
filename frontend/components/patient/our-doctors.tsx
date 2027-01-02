import { Stethoscope } from "lucide-react";
import { Skeleton } from "@/components/ui/skeleton";
import { describeSchedule } from "@/lib/schedule";
import { getPublicDoctors } from "@/lib/server/backend";

const GRID = "mt-5 grid gap-4 sm:grid-cols-2 lg:grid-cols-3";

export async function OurDoctors() {
  const doctors = await getPublicDoctors();
  if (!doctors?.length) {
    return (
      <p className="mt-5 rounded-2xl border bg-card p-5 text-sm text-muted-foreground">
        {doctors
          ? "No doctors are taking appointments right now."
          : "We could not load the doctors right now. Please refresh the page in a moment."}
      </p>
    );
  }
  return (
    <ul className={GRID}>
      {doctors.map((doctor) => (
        <li key={doctor.name} className="flex flex-col gap-4 rounded-2xl border bg-card p-5">
          <div className="flex items-center gap-3">
            <span className="flex size-10 shrink-0 items-center justify-center rounded-full bg-accent text-accent-foreground">
              <Stethoscope aria-hidden className="size-5" />
            </span>
            <div className="min-w-0">
              <h3 className="font-medium">{doctor.name}</h3>
              <p className="text-sm text-muted-foreground">{doctor.speciality}</p>
            </div>
          </div>
          <dl className="flex flex-col gap-2 text-sm">
            {describeSchedule(doctor.schedule).map(({ days, hours }) => (
              <div key={days}>
                <dt className="font-medium">{days}</dt>
                <dd className="text-muted-foreground">{hours}</dd>
              </div>
            ))}
          </dl>
        </li>
      ))}
    </ul>
  );
}

export function DoctorsLoading() {
  return (
    <div className={GRID} aria-hidden>
      {[1, 2, 3].map((card) => (
        <Skeleton key={card} className="h-36 rounded-2xl" />
      ))}
    </div>
  );
}
