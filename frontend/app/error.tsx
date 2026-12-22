"use client";

import Link from "next/link";
import { SyntheticMark, Wordmark } from "@/components/Bar";

/** What shows if a screen breaks while it's being drawn, like when a response has the wrong shape. */
export default function Broken({ retry }: { retry: () => void }) {
  return (
    <main className="desk min-h-dvh px-5 py-3">
      <header className="flex items-center justify-between">
        <Wordmark />
        <SyntheticMark />
      </header>
      <h1 className="mt-16 text-4xl font-semibold tracking-tight">This screen couldn&apos;t be shown</h1>
      <p className="mt-2 text-lg text-foam">The application is safe. Only the page showing it broke.</p>
      <p className="mt-6 flex flex-wrap items-center gap-5">
        <button type="button" onClick={retry} className="button-light">
          Try again
        </button>
        <Link href="/" className="turn">
          All applications
        </Link>
      </p>
    </main>
  );
}
