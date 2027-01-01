"use client";

import { useState } from "react";
import { toast } from "sonner";
import {
  ApiError,
  type ApiRequest,
  announceChange,
  callApi,
  errorMessage,
} from "@/lib/client-api";

/**
 * Saves one change, says what happened, and refreshes the lists either way.
 * `onSlotTaken` runs when someone else booked the slot first.
 */
export function useSave(onSaved: () => void, onSlotTaken?: () => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save(request: ApiRequest, success: string) {
    setBusy(true);
    setError(null);
    try {
      await callApi(request);
      toast.success(success);
      onSaved();
    } catch (problem) {
      const code = problem instanceof ApiError ? problem.code : "no_answer";
      if (code === "slot_unavailable") onSlotTaken?.();
      setError(
        code === "slot_unavailable"
          ? "Someone just took this slot. The list is up to date again, so please choose another one."
          : errorMessage(problem),
      );
    } finally {
      setBusy(false);
      announceChange();
    }
  }

  return { busy, error, save };
}
