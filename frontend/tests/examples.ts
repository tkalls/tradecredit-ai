import { readFileSync } from "node:fs";
import type { Detail, Summary } from "../lib/api.ts";

const read = (name: string) =>
  JSON.parse(
    readFileSync(new URL(`../../backend/tests/examples/${name}.json`, import.meta.url), "utf8"),
  );

export const refer = (): Detail => read("application_refer");
export const review = (): Detail => read("application_review");
export const queue = (): Summary[] => read("applications").items;
