import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { ClinicLogo } from "@/components/patient/clinic-logo";
import { LogOutButton } from "@/components/patient/log-out-button";
import { Button } from "@/components/ui/button";
import { Toaster } from "@/components/ui/sonner";
import { CALL_PANEL } from "@/lib/login";
import { formatPhone } from "@/lib/format";
import { findPatient } from "@/lib/server/backend";

export const metadata: Metadata = { title: "My appointments" };

export default function PatientLayout({ children }: LayoutProps<"/patient">) {
  return (
    <>
      <header className="border-b bg-card">
        <div className="mx-auto flex max-w-4xl flex-wrap items-center justify-between gap-x-4 gap-y-3 px-4 py-3.5 sm:px-6">
          <Link href="/" aria-label="Home page" className="rounded-xl">
            <ClinicLogo />
          </Link>
          <div className="flex min-w-0 items-center gap-3">
            <Suspense>
              <PatientPhone />
            </Suspense>
            <LogOutButton />
          </div>
        </div>
      </header>
      <main className="mx-auto flex max-w-4xl flex-col gap-6 px-4 py-6 sm:px-6 sm:py-10">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h1 className="text-2xl font-semibold">My appointments</h1>
          <Button asChild size="lg">
            <Link href={CALL_PANEL}>Book another appointment</Link>
          </Button>
        </div>
        {children}
      </main>
      <Toaster position="bottom-right" />
    </>
  );
}

async function PatientPhone() {
  // The page does the real check and shows the error.
  const patient = await findPatient().catch(() => null);
  if (!patient) return null;
  return (
    <span className="text-sm text-muted-foreground tabular-nums">
      {formatPhone(patient.phone)}
    </span>
  );
}
