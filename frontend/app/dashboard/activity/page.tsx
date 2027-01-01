import type { Metadata } from "next";
import { Activity } from "@/components/dashboard/activity";
import { getFromBackend, requireUser } from "@/lib/server/backend";
import type { ActivityEvent, Page } from "@/lib/types";

export const metadata: Metadata = { title: "Activity" };

export default async function ActivityPage() {
  await requireUser();
  return (
    <Activity
      initial={await getFromBackend<Page<ActivityEvent>>("/dashboard/activity?page=1")}
    />
  );
}
