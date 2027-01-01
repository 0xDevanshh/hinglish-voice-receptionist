import {
  CalendarDays,
  History,
  LayoutDashboard,
  Stethoscope,
} from "lucide-react";

export const NAVIGATION = [
  { href: "/dashboard", label: "Overview", icon: LayoutDashboard },
  { href: "/dashboard/appointments", label: "Appointments", icon: CalendarDays },
  { href: "/dashboard/doctors", label: "Doctors", icon: Stethoscope },
  { href: "/dashboard/activity", label: "Activity", icon: History },
] as const;
