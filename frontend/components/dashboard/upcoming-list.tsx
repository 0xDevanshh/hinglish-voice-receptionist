import { CalendarClock } from "lucide-react";
import Link from "next/link";
import { SourceLabel } from "@/components/dashboard/badges";
import { EmptyState } from "@/components/dashboard/empty-state";
import { Card, CardAction, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { formatDay, formatTime } from "@/lib/format";
import type { Appointment } from "@/lib/types";

export function UpcomingList({ appointments }: { appointments: Appointment[] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Next appointments</CardTitle>
        <CardAction>
          <Link
            href="/dashboard/appointments"
            className="text-sm font-medium text-primary underline-offset-4 hover:underline"
          >
            See all
          </Link>
        </CardAction>
      </CardHeader>
      <CardContent>
        {appointments.length === 0 ? (
          <EmptyState
            icon={CalendarClock}
            title="No upcoming appointments"
            text="Appointments booked by voice, chat or staff will appear here."
          />
        ) : (
          <ul className="divide-y">
            {appointments.map((appointment) => (
              <li
                key={appointment.id}
                className="grid grid-cols-[7rem_1fr] items-center gap-x-4 gap-y-1 py-3 sm:grid-cols-[9rem_1fr_auto]"
              >
                <div>
                  <p className="font-medium">{formatTime(appointment.start_time)}</p>
                  <p className="text-xs text-muted-foreground">
                    {formatDay(appointment.start_time)}
                  </p>
                </div>
                <div className="min-w-0">
                  <p className="truncate font-medium">{appointment.patient_name}</p>
                  <p className="truncate text-xs text-muted-foreground">
                    {appointment.doctor.name}
                  </p>
                </div>
                <div className="col-start-2 text-xs sm:col-start-3 sm:text-sm">
                  <SourceLabel source={appointment.source} />
                </div>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
