import { Suspense } from "react";
import { ClinicLogo } from "@/components/patient/clinic-logo";
import { LeaveLink } from "@/components/patient/leave-link";
import { Button } from "@/components/ui/button";
import { findPatient } from "@/lib/server/backend";

export function HomeHeader() {
  return (
    <header className="border-b bg-card">
      <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-2 px-4 sm:px-6">
        <ClinicLogo />
        <nav aria-label="Your account" className="flex items-center gap-1 sm:gap-2">
          <Button asChild variant="ghost" size="lg">
            <LeaveLink href="/login">My appointments</LeaveLink>
          </Button>
          <Suspense>
            <LoginLink />
          </Suspense>
        </nav>
      </div>
    </header>
  );
}

async function LoginLink() {
  if (await findPatient().catch(() => null)) return null;
  return (
    <Button asChild variant="outline" size="lg">
      <LeaveLink href="/login">Login</LeaveLink>
    </Button>
  );
}
