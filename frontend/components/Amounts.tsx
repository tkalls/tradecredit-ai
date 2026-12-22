import type { Field } from "@/lib/api";
import { difference, fact, money } from "@/lib/format";

/** The one rule that compares its two amounts directly. In the others the gap would mislead. */
export const GAP_RULE = "request_above_invoice";

/**
 * The amounts a reason read, drawn from one baseline so a gap can be seen before it's worked out.
 * Amounts in different currencies share no scale, so they aren't drawn.
 */
export function Amounts({ fields, gap }: { fields: Field[]; gap: "person" | "settled" | null }) {
  const amounts = fields.filter((field) => field.kind === "money" && field.value !== null);
  const [first, second] = amounts;
  if (!first || !second) return null;
  if (amounts.some((field) => field.currency !== first.currency)) return null;
  const most = Math.max(...amounts.map((field) => Number(field.value)), 1);
  const share = (field: Field) => Math.max(0, (100 * Number(field.value)) / most);

  if (amounts.length > 3) {
    const read = (field: Field) => `${field.label}: ${fact(field)}`;
    const last = amounts[amounts.length - 1]!;
    return (
      <div className="mt-3">
        <ul className="flex h-20 items-end gap-1">
          {amounts.map((field) => (
            <li key={field.name} className="flex h-full flex-1 items-end" title={read(field)}>
              <span className="sr-only">{read(field)}</span>
              <span aria-hidden className="w-full bg-petrol" style={{ height: `${share(field)}%` }} />
            </li>
          ))}
        </ul>
        <p aria-hidden className="mt-1 flex justify-between gap-4 text-sm">
          <span>{first.label}</span>
          <span>{last.label}</span>
        </p>
      </div>
    );
  }
  const apart = gap !== null && amounts.length === 2 && share(first) !== share(second);
  const smaller = Math.min(share(first), share(second));
  const more = share(first) > share(second);
  return (
    <ul className="mt-3 grid gap-2">
      {amounts.map((field) => (
        <li key={field.name}>
          <span className="flex justify-between gap-4 text-sm">
            <span>{field.label}</span>
            <span className="font-semibold">{fact(field)}</span>
          </span>
          <span aria-hidden className="mt-0.5 flex h-4">
            <span className="bg-petrol" style={{ width: `${apart ? smaller : share(field)}%` }} />
            {apart && (
              <span
                className={`draw ${gap === "person" ? "bg-amber" : "bg-aqua"}`}
                style={{ width: `${share(field) - smaller}%` }}
              />
            )}
          </span>
        </li>
      ))}
      {apart && (
        <li className="text-sm font-semibold">
          {more
            ? `${money(difference(first.value!, second.value!), first.currency!)} more than the `
            : `${money(difference(second.value!, first.value!), first.currency!)} less than the `}
          {second.label.toLowerCase()}
        </li>
      )}
    </ul>
  );
}
