"use client";

import { LogOut } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { callApi, errorMessage, openFresh } from "@/lib/client-api";

export function LogOutButton() {
  async function logOut() {
    try {
      await callApi({ path: "/patient/auth/logout", method: "POST" });
      openFresh("/");
    } catch (error) {
      toast.error(errorMessage(error));
    }
  }

  return (
    <Button variant="outline" size="lg" onClick={() => void logOut()}>
      <LogOut aria-hidden />
      Log out
    </Button>
  );
}
