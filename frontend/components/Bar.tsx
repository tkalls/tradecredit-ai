"use client";

import Link from "next/link";
import { useOfficer } from "@/lib/officer";

export function Wordmark() {
  return (
    <Link href="/" className="rounded-sm text-base font-semibold tracking-tight">
      TradeCredit AI
    </Link>
  );
}

export function SyntheticMark() {
  return (
    <span className="rounded-full border border-dashed border-current px-3 py-0.5 text-sm whitespace-nowrap opacity-80">
      Synthetic data
    </span>
  );
}

export const OFFICER_BOX = "acting-as";

export function ActingAs() {
  const [name, setName] = useOfficer();
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <label htmlFor={OFFICER_BOX}>Acting as</label>
      <input
        id={OFFICER_BOX}
        value={name}
        onChange={(event) => setName(event.target.value)}
        maxLength={60}
        placeholder="Your name"
        autoComplete="off"
        aria-describedby="acting-as-note"
        className="w-36 border-b border-current bg-transparent px-1 py-1 placeholder:text-current placeholder:opacity-70"
      />
      <span id="acting-as-note" className="opacity-80">
        Demo stand-in for a login
      </span>
    </div>
  );
}
