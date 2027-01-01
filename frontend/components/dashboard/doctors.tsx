"use client";

import { Stethoscope } from "lucide-react";
import { EmptyState } from "@/components/dashboard/empty-state";
import { LiveStatus } from "@/components/dashboard/live-status";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { useLiveData } from "@/hooks/use-live-data";
import { formatTime, plural } from "@/lib/format";
import type { DoctorOverview } from "@/lib/types";

const REQUEST = { path: "/dashboard/doctors" };
const WEEKDAYS = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
];

export function Doctors({ initial }: { initial: DoctorOverview[] }) {
  const live = useLiveData<DoctorOverview[]>(REQUEST, initial);
  const doctors = live.data ?? initial;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between gap-2">
        <h2 className="font-medium">{plural(doctors.length, "doctor")}</h2>
        <LiveStatus {...live} onRefresh={() => void live.refresh()} />
      </div>
      {doctors.length === 0 ? (
        <Card>
          <EmptyState
            icon={Stethoscope}
            title="No doctors yet"
            text="Add the demo doctors with the seed command in README.md."
          />
        </Card>
      ) : (
        <div className="grid items-start gap-4 md:grid-cols-2 2xl:grid-cols-3">
          {doctors.map((doctor) => (
            <DoctorCard key={doctor.id} doctor={doctor} />
          ))}
        </div>
      )}
    </div>
  );
}

function DoctorCard({ doctor }: { doctor: DoctorOverview }) {
  const free = doctor.free_slots_today;
  return (
    <Card>
      <CardHeader>
        <CardTitle>{doctor.name}</CardTitle>
        <CardDescription>{doctor.speciality}</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        <section>
          <h3 className="mb-2 text-sm font-medium">Free today ({free.length})</h3>
          {free.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              No more free slots today.
            </p>
          ) : (
            <ul className="flex flex-wrap gap-1.5">
              {free.map((slot) => (
                <li
                  key={slot}
                  className="rounded-md bg-accent px-2 py-1 text-xs text-accent-foreground"
                >
                  {formatTime(slot)}
                </li>
              ))}
            </ul>
          )}
        </section>
        <section>
          <h3 className="mb-2 text-sm font-medium">Weekly schedule</h3>
          <dl className="divide-y text-sm">
            {WEEKDAYS.map((name, weekday) => {
              const periods = doctor.schedule.filter(
                (period) => period.weekday === weekday,
              );
              return (
                <div key={name} className="flex justify-between gap-2 py-1.5">
                  <dt>{name}</dt>
                  <dd className="text-right text-muted-foreground">
                    {periods.length === 0
                      ? "Closed"
                      : periods.map((period) => (
                          <span key={period.start_time} className="block whitespace-nowrap">
                            {clock(period.start_time)} to {clock(period.end_time)}
                          </span>
                        ))}
                  </dd>
                </div>
              );
            })}
          </dl>
        </section>
      </CardContent>
    </Card>
  );
}

/** "14:00:00" in clinic time becomes "2:00 pm". */
function clock(value: string) {
  return formatTime(`2027-01-01T${value}+05:30`);
}
