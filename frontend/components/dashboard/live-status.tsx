"use client";

import { RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { formatTime } from "@/lib/format";

/** Says how fresh the data is, and when a refresh failed. */
export function LiveStatus({
  updatedAt,
  error,
  onRefresh,
}: {
  updatedAt?: number;
  error?: string;
  onRefresh: () => void;
}) {
  return (
    <div className="flex items-center gap-1 text-xs text-muted-foreground">
      {error ? (
        <span role="status" className="text-destructive">
          Could not refresh, so this may be out of date.
        </span>
      ) : (
        <span>
          {updatedAt
            ? `Updated ${formatTime(new Date(updatedAt))}`
            : "Updates every 15 seconds"}
        </span>
      )}
      <Button variant="ghost" size="icon" onClick={onRefresh}>
        <RefreshCw aria-hidden />
        <span className="sr-only">Refresh now</span>
      </Button>
    </div>
  );
}
