import assert from "node:assert/strict";
import test from "node:test";
import type { Detail, State } from "../lib/api.ts";
import { STATES, documentName, headline, historyLine, whyFlagged } from "../lib/words.ts";
import { refer, review } from "./examples.ts";

const said = (detail: Detail) => {
  const { word, sentence } = headline(detail);
  return `${word}. ${sentence}`;
};

test("a Refer says who has to act and why", () => {
  const detail = refer();
  assert.equal(said(detail), "Refer. The system leaves this one to a credit officer.");
  detail.score!.hard_stops = [];
  assert.match(said(detail), /officer\. The form asks for .+ out of 100\.$/, "no rule to show below");
});

test("a Decline only blames a rule that declines", () => {
  const detail = refer();
  detail.state = "DECIDED";
  detail.decision!.proposed = detail.decision!.final = detail.score!.outcome = "DECLINE";
  assert.match(said(detail), /out of 100\.$/, "the broken rule only asked for a person");
  detail.score!.hard_stops[0]!.outcome = "DECLINE";
  assert.match(said(detail), /rules declines it/);
});

test("a Refer with a high score doesn't lead with the number", () => {
  const detail = refer();
  detail.score!.score = 92;
  assert.doesNotMatch(said(detail), /92|score/, "the rule under it is the reason, not the points");
});

test("an officer's call leads, with the system's answer behind it", () => {
  const detail = refer();
  detail.state = "DECIDED";
  detail.decision!.final = "DECLINE";
  detail.decision!.override = {
    outcome: "DECLINE",
    actor: "Amina O.",
    reason: "They couldn't explain the gap",
    at: "2026-12-22T10:00:00Z",
  };
  assert.equal(
    said(detail),
    "Decline. Decided by Amina O., after the system referred it. “They couldn't explain the gap”",
  );
});

test("a decision the system made alone gives its first reason and the score", () => {
  const detail = refer();
  detail.state = "DECIDED";
  detail.decision = { ...detail.decision!, proposed: "FUND", final: "FUND" };
  detail.score!.hard_stops = [];
  assert.match(said(detail), /^Fund\. .+ It scored 71 out of 100\.$/);
});

test("a review counts the facts to check", () => {
  assert.match(said(review()), /^Check what was read\. A person has to check 1 fact against/);
  const noteOnly = review();
  for (const field of noteOnly.fields) field.needs_review = false;
  assert.match(said(noteOnly), /look at this pack/, "a planted note alone flags no field");
});

test("no screen shows a state, a check or a file by its code name", () => {
  const code = /[A-Z]{2,}_|_|null|undefined/;
  for (const state of Object.keys(STATES) as State[]) {
    const detail = { ...refer(), state };
    assert.doesNotMatch(said(detail), code, state);
    for (const entry of [...detail.history, { ...detail.history[0]!, to: state }]) {
      const { who, did } = historyLine(entry, detail);
      assert.doesNotMatch(`${who} ${did}`, code, state);
    }
  }
  assert.doesNotMatch(whyFlagged("A_CHECK_ADDED_NEXT_WEEK"), code);
  assert.equal(documentName("proforma_invoice.pdf"), "Proforma invoice");
  assert.equal(documentName("scan-of_letter.PDF"), "Scan of letter");
});

test("history keeps a worker's job notes out and an officer's reason in", () => {
  const detail = review();
  const machine = historyLine(detail.history.at(-1)!, detail);
  assert.equal(machine.who, "The system");
  assert.equal(machine.said, null, "job ids and check names stay in the audit log");

  const tax = detail.fields.find((field) => field.name === "tax_id")!;
  tax.corrected = { actor: "Amina O.", reason: "Read it off the certificate", at: "2026-12-22T10:00:00Z" };
  const person = historyLine(
    { from: "NEEDS_REVIEW_EXTRACTION", to: "SCORING", actor: "Amina O.", reason: "tax_id confirmed", at: "2026-12-22T10:00:00Z" },
    detail,
  );
  assert.deepEqual(person, {
    who: "Amina O.",
    did: "checked what was read. Tax ID: SYN-TIN-418-227-Q",
    said: "Read it off the certificate",
  });
});
