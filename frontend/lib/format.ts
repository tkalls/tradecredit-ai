import type { Field } from "./api.ts";

/** "USD 48,000.00". Works on the text, because a JavaScript number would lose cents. */
export function money(amount: string, currency: string): string {
  const [whole = "0", cents = ""] = amount.split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${currency} ${grouped}.${cents.padEnd(2, "0")}`;
}

/** How much more `a` is than `b`, to the cent. */
export function difference(a: string, b: string): string {
  const cents = (amount: string) => {
    const [whole = "0", rest = ""] = amount.split(".");
    return BigInt(whole + rest.padEnd(2, "0"));
  };
  const left = (cents(a) - cents(b)).toString().padStart(3, "0");
  return `${left.slice(0, -2)}.${left.slice(-2)}`;
}

/** "12 May 2016" from "2016-05-12". The words on the page if it isn't a date after all. */
export function day(value: string): string {
  const date = new Date(`${value}T00:00:00Z`);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
}

/** "22 Dec 2026, 09:01" in the reader's own time zone. */
export function moment(value: string): string {
  return new Date(value).toLocaleString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** What a field says, the way a banker would write it. */
export function fact(field: Pick<Field, "kind" | "value" | "currency">): string {
  if (field.value === null) return "Not in the pack";
  if (field.kind === "money") return money(field.value, field.currency ?? "");
  if (field.kind === "date") return day(field.value);
  return field.value;
}

/** Every invented name ends in "(synthetic)". Split it off so a screen can print it quietly. */
export function splitTag(name: string): [string, string] {
  const tag = " (synthetic)";
  return name.endsWith(tag) ? [name.slice(0, -tag.length), tag] : [name, ""];
}
