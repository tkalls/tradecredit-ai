import type { Detail } from "@/lib/api";
import { moment } from "@/lib/format";
import { historyLine } from "@/lib/words";

export function History({ detail }: { detail: Detail }) {
  if (detail.history.length === 0) return null;
  return (
    <section aria-labelledby="history" className="mt-8">
      <h2 id="history" className="mb-2 font-semibold">
        History
      </h2>
      <ol className="grid gap-3">
        {detail.history.map((entry, index) => {
          const { who, did, said } = historyLine(entry, detail);
          return (
            <li key={index} className="grid gap-x-4 sm:grid-cols-[9.5rem_1fr]">
              <time dateTime={entry.at} className="text-slate">
                {moment(entry.at)}
              </time>
              <span>
                <span className="font-medium">{who}</span> {did}
                {said && <span className="block text-slate">“{said}”</span>}
              </span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
