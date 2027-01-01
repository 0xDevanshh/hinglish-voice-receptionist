"use client";

import { Search, X } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

/** The number is sent in the request body, so it never appears in a URL. */
export function PhoneSearch({
  active,
  onSearch,
}: {
  active: boolean;
  onSearch: (phone: string | null) => void;
}) {
  const [phone, setPhone] = useState("");

  function search(event: FormEvent) {
    event.preventDefault();
    if (phone.trim()) onSearch(phone.trim());
  }

  return (
    <form method="post" onSubmit={search} className="flex flex-col gap-2">
      <Label htmlFor="phone-search">Find by phone number</Label>
      <div className="flex gap-1">
        <Input
          id="phone-search"
          type="tel"
          inputMode="tel"
          autoComplete="off"
          maxLength={20}
          placeholder="Full mobile number"
          className="w-44"
          value={phone}
          onChange={(event) => setPhone(event.target.value)}
        />
        <Button type="submit" variant="outline" size="icon">
          <Search aria-hidden />
          <span className="sr-only">Search</span>
        </Button>
        {active && (
          <Button
            type="button"
            variant="ghost"
            onClick={() => {
              setPhone("");
              onSearch(null);
            }}
          >
            <X aria-hidden /> Clear
          </Button>
        )}
      </div>
    </form>
  );
}
