"use client";

import { usePathname } from "next/navigation";
import { NAVIGATION } from "@/components/dashboard/navigation";

export function PageTitle() {
  const path = usePathname();
  const page = NAVIGATION.find(({ href }) => href === path);
  return (
    <h1 className="truncate text-base font-semibold sm:text-lg">
      {page?.label ?? "Dashboard"}
    </h1>
  );
}
