import {
  CircleCheck,
  CircleHelp,
  CircleX,
  MessageSquareText,
  Mic,
  UserRound,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import type { Source, Status } from "@/lib/types";

export const SOURCES = {
  voice: { label: "Voice", icon: Mic },
  chat: { label: "Chat", icon: MessageSquareText },
  staff: { label: "Staff", icon: UserRound },
  unknown: { label: "Unknown", icon: CircleHelp },
} satisfies Record<Source, { label: string; icon: typeof Mic }>;

/** An icon and a word, so the status never depends on colour alone. */
export function StatusBadge({ status }: { status: Status }) {
  return status === "booked" ? (
    <Badge className="bg-emerald-50 text-emerald-800 ring-1 ring-emerald-200">
      <CircleCheck aria-hidden /> Booked
    </Badge>
  ) : (
    <Badge className="bg-slate-100 text-slate-700 ring-1 ring-slate-200">
      <CircleX aria-hidden /> Cancelled
    </Badge>
  );
}

export function SourceLabel({ source }: { source: Source }) {
  const { label, icon: Icon } = SOURCES[source];
  return (
    <span className="inline-flex items-center gap-1.5 text-muted-foreground">
      <Icon aria-hidden className="size-4" />
      {label}
    </span>
  );
}
