import { CalendarClock, History } from "lucide-react";
import { StatusBadge } from "@/components/dashboard/badges";
import { EmptyState } from "@/components/dashboard/empty-state";
import { Badge } from "@/components/ui/badge";
import { formatDay, formatPhone, formatTime } from "@/lib/format";
import type { MyAppointments as Appointments, MyBooking } from "@/lib/types";

export function MyAppointments({ upcoming, past, cancelled }: Appointments) {
  return (
    <div className="flex flex-col gap-8">
      <Section title="Upcoming" bookings={upcoming}>
        <div className="rounded-2xl border bg-card">
          <EmptyState
            icon={CalendarClock}
            title="No upcoming appointments"
            text="Talk to the receptionist, and your new booking will appear here."
          />
        </div>
      </Section>
      <Section title="Past" bookings={past} past />
      <Section title="Cancelled" bookings={cancelled} />
    </div>
  );
}

function Section({
  title,
  bookings,
  past = false,
  children,
}: {
  title: string;
  bookings: MyBooking[];
  past?: boolean;
  children?: React.ReactNode;
}) {
  return (
    <section aria-label={`${title} appointments`}>
      <h2 className="mb-3 font-semibold">
        {title} ({bookings.length})
      </h2>
      {bookings.length > 0 ? (
        <ul className="grid gap-3 md:grid-cols-2">
          {bookings.map((booking, index) => (
            <BookingItem key={`${booking.start_time}-${index}`} booking={booking} past={past} />
          ))}
        </ul>
      ) : (
        (children ?? (
          <p className="text-sm text-muted-foreground">
            No {title.toLowerCase()} appointments.
          </p>
        ))
      )}
    </section>
  );
}

function BookingItem({ booking, past }: { booking: MyBooking; past: boolean }) {
  return (
    <li className="flex min-w-0 flex-col gap-3 rounded-2xl border bg-card p-4">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="font-medium">{booking.doctor_name}</h3>
          <p className="text-sm text-muted-foreground">{booking.speciality}</p>
          <p className="text-sm">
            {booking.department}, {booking.hospital}
          </p>
        </div>
        {past ? (
          <Badge variant="outline">
            <History aria-hidden /> Past
          </Badge>
        ) : (
          <StatusBadge status={booking.status} />
        )}
      </div>
      <p className="font-medium">
        {formatDay(booking.start_time)} at {formatTime(booking.start_time)}
      </p>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
        <dt className="text-muted-foreground">Patient</dt>
        <dd className="min-w-0 break-words">{booking.patient_name}</dd>
        <dt className="text-muted-foreground">Phone</dt>
        <dd>{formatPhone(booking.patient_phone)}</dd>
      </dl>
    </li>
  );
}
