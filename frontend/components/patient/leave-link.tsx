"use client";

import Link from "next/link";
import type { ComponentProps } from "react";
import { useCall } from "@/components/patient/call-provider";

/** A normal link that asks first if it would end a call. */
export function LeaveLink({ href, ...props }: ComponentProps<typeof Link> & { href: string }) {
  const { phase, leaveFor } = useCall();
  return (
    <Link
      href={href}
      onClick={(event) => {
        // Opening a new tab does not end the call.
        if (phase !== "active" || event.metaKey || event.ctrlKey || event.shiftKey) return;
        event.preventDefault();
        leaveFor(href);
      }}
      {...props}
    />
  );
}
