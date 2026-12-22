import type { State } from "@/lib/api";
import { STAGES, STATES } from "@/lib/words";

/** The stages a pack goes through by itself, and the one it's in. */
export function Progress({ state }: { state: State }) {
  const now = STAGES.indexOf(state);
  return (
    <ol className="grid gap-4 text-lg">
      {STAGES.map((stage, index) => (
        <li
          key={stage}
          aria-current={index === now ? "step" : undefined}
          className={`flex items-center gap-3 ${index === now ? "font-semibold" : "text-slate"}`}
        >
          <span
            aria-hidden
            className={`size-4 rounded-full border-2 border-petrol ${
              index < now ? "bg-petrol" : index === now ? "animate-pulse bg-aqua" : ""
            }`}
          />
          {STATES[stage]}
          {index < now && <span className="text-base">Done</span>}
        </li>
      ))}
    </ol>
  );
}
