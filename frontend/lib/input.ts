import type { Correction, Kind } from "./api.ts";

// The same limits as backend/app/domain/documents.py, so a bad file is caught before it's sent.
const MAX_FILES = 10;
const MAX_BYTES = 20 * 1024 * 1024;
const SAFE_NAME = /^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$/;
export const FILE_TYPES = [".pdf", ".json", ".csv", ".txt"];

/** What's wrong with these files in words, or null if they can go. */
export function fileProblem(files: { name: string; size: number }[]): string | null {
  if (files.length > MAX_FILES) return `A pack is up to ${MAX_FILES} files. This is ${files.length}.`;
  const names = new Set<string>();
  for (const { name, size } of files) {
    if (!FILE_TYPES.some((type) => name.toLowerCase().endsWith(type))) {
      return `${name} isn't a PDF, JSON, CSV or text file.`;
    }
    if (!SAFE_NAME.test(name) || name.includes("..")) {
      return `Rename ${name} first. Names can use letters, numbers, dots, dashes and underscores, with no spaces.`;
    }
    if (size > MAX_BYTES) return `${name} is over 20 MB.`;
    if (names.has(name)) return `There are two files called ${name}.`;
    names.add(name);
  }
  return null;
}

/** What an officer typed as the API wants it, or a sentence saying what to fix. */
export function readAnswer(
  field: string,
  kind: Kind,
  typed: string,
  currency: string,
): Correction | string {
  const text = typed.trim();
  if (!text) return "Type what the page says.";
  if (kind === "money") {
    const amount = text.replace(/[,\s]/g, "");
    const code = currency.trim().toUpperCase();
    if (!/^-?\d+(\.\d{1,2})?$/.test(amount)) return "Write the amount like 48,000.00.";
    if (!/^[A-Z]{3}$/.test(code)) return "Give the currency as three letters, like USD.";
    return { field, value: amount, currency: code };
  }
  if (kind === "int" && !/^\d+$/.test(text)) return "Write a whole number, like 90.";
  if (kind === "date" && !/^\d{4}-\d{2}-\d{2}$/.test(text)) return "Pick a date.";
  return { field, value: text, currency: null };
}

export const BAD_NAME =
  "That name can't be used. Write it in the “Acting as” box with Latin letters, numbers, spaces and . ' @ _ - only.";

/** The same rule as backend/app/api/officer.py. An HTTP header can only carry Latin letters. */
export function officerProblem(name: string): string | null {
  if (!name.trim()) return "Say who you are first, in the “Acting as” box at the top.";
  return /^[\w\xc0-\xd6\xd8-\xf6\xf8-\xff][\w\xc0-\xd6\xd8-\xf6\xf8-\xff .'@-]*$/.test(name.trim()) ? null : BAD_NAME;
}
