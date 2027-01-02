import { HeartPulse } from "lucide-react";
import { CLINIC_NAME } from "@/lib/clinic";

export function ClinicLogo() {
  return (
    <span className="flex items-center gap-2.5 font-semibold">
      <span className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-primary text-primary-foreground">
        <HeartPulse aria-hidden className="size-5" />
      </span>
      <span className="truncate">{CLINIC_NAME}</span>
    </span>
  );
}
