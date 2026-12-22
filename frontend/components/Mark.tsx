import type { Outcome } from "@/lib/api";

const SHAPES = {
  FUND: { colour: "text-fund", path: <path d="M7 12.5l3.5 3.5L17.5 8.5" /> },
  DECLINE: { colour: "text-decline", path: <path d="M8 8l8 8M16 8l-8 8" /> },
} as const;

/** The outcome as a shape as well as a colour. A Refer is a person, because it waits for one. */
export function Mark({ outcome, className = "size-6" }: { outcome: Outcome; className?: string }) {
  if (outcome === "REFER") {
    return (
      <svg viewBox="0 0 24 24" aria-hidden className={`${className} shrink-0`}>
        <circle cx="12" cy="12" r="12" className="fill-amber" />
        <circle cx="12" cy="9" r="3.4" className="fill-ink" />
        <path d="M5.6 18.4a6.6 6.6 0 0 1 12.8 0z" className="fill-ink" />
      </svg>
    );
  }
  const { colour, path } = SHAPES[outcome];
  return (
    <svg viewBox="0 0 24 24" aria-hidden className={`${className} ${colour} shrink-0`}>
      <circle cx="12" cy="12" r="12" fill="currentColor" />
      <g fill="none" stroke="#fff" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
        {path}
      </g>
    </svg>
  );
}
