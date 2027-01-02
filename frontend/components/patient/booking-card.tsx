"use client";

import { CalendarCheck } from "lucide-react";
import { BookingDetails } from "@/components/patient/booking-details";
import { MY_APPOINTMENTS, useCall } from "@/components/patient/call-provider";
import { Button } from "@/components/ui/button";

/** Stays on the page after the pop-up is closed. */
export function BookingCards() {
  const { bookings, leaveFor } = useCall();
  return bookings.map((booking) => (
    <section
      key={booking.id}
      aria-label="Confirmed booking"
      className="flex flex-wrap items-center gap-x-4 gap-y-3 rounded-2xl border border-emerald-200 bg-emerald-50 p-4"
    >
      <span className="flex size-10 shrink-0 items-center justify-center rounded-full bg-emerald-100 text-emerald-800">
        <CalendarCheck aria-hidden className="size-5" />
      </span>
      <div className="min-w-0 flex-1 basis-48">
        <h3 className="text-sm font-semibold text-emerald-900">Booking confirmed</h3>
        <BookingDetails booking={booking} />
        <p className="mt-1 text-xs text-emerald-900">
          To see it later, log in with your mobile number and PIN.
        </p>
      </div>
      <Button
        size="lg"
        variant="outline"
        onClick={() => leaveFor(MY_APPOINTMENTS)}
      >
        View my appointments
      </Button>
    </section>
  ));
}
