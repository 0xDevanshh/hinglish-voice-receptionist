"use client";

import { LogOut, UserRound } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { callApi, errorMessage, openFresh } from "@/lib/client-api";
import { loginUrl } from "@/lib/login";
import type { User } from "@/lib/types";

const ROLES = {
  staff: "Staff: can manage appointments",
  viewer: "Viewer: can only look",
};

export function UserMenu({ user }: { user: User }) {
  async function logOut() {
    try {
      await callApi({ path: "/auth/logout", method: "POST" });
      openFresh(loginUrl("staff"));
    } catch (error) {
      toast.error(errorMessage(error));
    }
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" size="icon" className="size-9 rounded-full">
          <UserRound aria-hidden />
          <span className="sr-only">Your account</span>
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-64">
        <DropdownMenuLabel>
          <span className="block truncate text-sm font-medium text-foreground">
            {user.email}
          </span>
          <span className="block font-normal">{ROLES[user.role]}</span>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => void logOut()}>
          <LogOut aria-hidden />
          Log out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
