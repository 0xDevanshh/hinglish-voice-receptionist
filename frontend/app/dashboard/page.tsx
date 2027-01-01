import type { Metadata } from "next";
import { Overview } from "@/components/dashboard/overview";
import { getFromBackend, requireUser } from "@/lib/server/backend";
import type { Summary } from "@/lib/types";

export const metadata: Metadata = { title: "Overview" };

export default async function OverviewPage() {
  await requireUser();
  return <Overview initial={await getFromBackend<Summary>("/dashboard/summary")} />;
}
