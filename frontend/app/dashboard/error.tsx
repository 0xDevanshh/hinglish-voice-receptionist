"use client";

import { TriangleAlert } from "lucide-react";
import { EmptyState } from "@/components/dashboard/empty-state";
import { Button } from "@/components/ui/button";

export default function DashboardError({ retry }: { retry: () => void }) {
  return (
    <div role="alert" className="flex flex-col items-center">
      <EmptyState
        icon={TriangleAlert}
        title="This page could not be loaded"
        text="The server did not answer. Nothing was changed. Please try again in a moment."
      />
      <Button onClick={() => retry()}>Try again</Button>
    </div>
  );
}
