"use client";

import { createContext, type ReactNode, useContext, useState } from "react";
import { toast } from "sonner";
import { BookingDetails } from "@/components/patient/booking-details";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { useVoiceCall } from "@/hooks/use-voice-call";
import { openFresh } from "@/lib/client-api";
import type { SavedBooking } from "@/lib/voice-call";

/** Asks for the mobile number and PIN first, unless this browser is already logged in. */
export const MY_APPOINTMENTS = "/login";
const GOODBYE_MS = 300; // Lets the "end" message reach the server

type Call = Omit<ReturnType<typeof useVoiceCall>, "isActive"> & {
  /** Open another page in this tab. Asks first if that would end a call. */
  leaveFor: (path: string) => void;
};

const CallContext = createContext<Call | null>(null);

export function useCall() {
  const call = useContext(CallContext);
  if (!call) throw new Error("useCall needs a CallProvider");
  return call;
}

/** Shares one call between the header, the call panel and the pop-ups. */
export function CallProvider({ children }: { children: ReactNode }) {
  const [leavingFor, setLeavingFor] = useState<string | null>(null);
  const { isActive, ...call } = useVoiceCall(showBooking);

  function leaveFor(path: string) {
    if (isActive()) setLeavingFor(path);
    else openFresh(path);
  }

  function showBooking(booking: SavedBooking) {
    toast.success("Booking confirmed", {
      id: booking.id,
      duration: Infinity,
      closeButton: true,
      description: (
        <div className="flex flex-col items-start gap-3">
          <BookingDetails booking={booking} />
          <Button
            size="lg"
            onClick={() => {
              toast.dismiss(booking.id);
              leaveFor(MY_APPOINTMENTS);
            }}
          >
            View my appointments
          </Button>
        </div>
      ),
    });
  }

  function endAndLeave() {
    const path = leavingFor;
    setLeavingFor(null);
    call.end();
    if (path) window.setTimeout(() => openFresh(path), GOODBYE_MS);
  }

  return (
    <CallContext value={{ ...call, leaveFor }}>
      {children}
      <AlertDialog
        open={leavingFor !== null}
        onOpenChange={(open) => !open && setLeavingFor(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {leavingFor === MY_APPOINTMENTS
                ? "End the call and view your appointments?"
                : "End the call and leave this page?"}
            </AlertDialogTitle>
            <AlertDialogDescription>
              Your call is still going on. Anything already confirmed stays booked.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Stay on the call</AlertDialogCancel>
            <AlertDialogAction onClick={endAndLeave}>End call</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </CallContext>
  );
}
