import type { State, Summary } from "./api.ts";

export type Group = "person" | "working" | "finished";

const GROUPS: Record<State, Group> = {
  NEEDS_REVIEW_DECISION: "person",
  NEEDS_REVIEW_EXTRACTION: "person",
  FAILED: "person",
  RECEIVED: "working",
  PARSING: "working",
  EXTRACTING: "working",
  SCORING: "working",
  DECIDING: "working",
  DECIDED: "finished",
};

export const groupOf = (state: State): Group => GROUPS[state];

/** The queue in the order to work it: what needs a person first, longest wait at the top. */
export function groupQueue(items: Summary[]): Record<Group, Summary[]> {
  const groups: Record<Group, Summary[]> = { person: [], working: [], finished: [] };
  for (const item of items) groups[groupOf(item.state)].push(item);
  const oldest = (a: Summary, b: Summary) => time(a) - time(b);
  // A failed pack can't be decided by an officer, so it comes after the ones that can.
  groups.person.sort(
    (a, b) => Number(a.state === "FAILED") - Number(b.state === "FAILED") || oldest(a, b),
  );
  groups.working.sort(oldest);
  groups.finished.sort((a, b) => oldest(b, a));
  return groups;
}

const time = (item: Summary) => (item.updated_at ? Date.parse(item.updated_at) : 0);
