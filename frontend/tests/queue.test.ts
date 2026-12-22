import assert from "node:assert/strict";
import test from "node:test";
import type { State, Summary } from "../lib/api.ts";
import { groupQueue } from "../lib/queue.ts";
import { queue } from "./examples.ts";

const row = (id: string, state: State, minute: number | null): Summary => ({
  id,
  state,
  applicant_name: null,
  requested: null,
  outcome: null,
  updated_at: minute === null ? null : `2026-12-22T09:${String(minute).padStart(2, "0")}:00Z`,
});
const ids = (items: Summary[]) => items.map((item) => item.id);

test("the example queue puts both reviews in front of the pack still being read", () => {
  const groups = groupQueue(queue());
  assert.deepEqual(ids(groups.person), ["app-review", "app-refer"], "longest wait first");
  assert.deepEqual(ids(groups.working), ["app-new"]);
  assert.deepEqual(ids(groups.finished), []);
});

test("a failed pack waits for a person, after the ones an officer can decide", () => {
  const groups = groupQueue([
    row("failed", "FAILED", 1),
    row("refer", "NEEDS_REVIEW_DECISION", 9),
    row("check", "NEEDS_REVIEW_EXTRACTION", 5),
  ]);
  assert.deepEqual(ids(groups.person), ["check", "refer", "failed"]);
});

test("finished work shows the latest first, and a missing time doesn't break the order", () => {
  const groups = groupQueue([
    row("old", "DECIDED", 1),
    row("unknown", "DECIDED", null),
    row("new", "DECIDED", 8),
  ]);
  assert.deepEqual(ids(groups.finished), ["new", "old", "unknown"]);
});
