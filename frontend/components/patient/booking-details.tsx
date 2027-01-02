import { formatDay, formatTime } from "@/lib/format";
import type { SavedBooking } from "@/lib/voice-call";

export function BookingDetails({ booking }: { booking: SavedBooking }) {
  return (
    <p className="text-sm text-foreground">
      <span className="block font-medium">{booking.doctor}</span>
      <span className="block">
        {booking.department}, {booking.hospital}
      </span>
      {formatDay(booking.start_time)} at {formatTime(booking.start_time)}
    </p>
  );
}
