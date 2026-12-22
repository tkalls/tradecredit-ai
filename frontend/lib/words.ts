import type { Detail, Field, Outcome, Score, State, Transition } from "./api.ts";
import { fact } from "./format.ts";

const DOCUMENTS: Record<string, string> = {
  application_form: "Application form",
  bank_statement: "Bank statement",
  financial_summary: "Financials",
  proforma_invoice: "Proforma invoice",
  registration: "Registration",
};

export function documentName(file: string): string {
  const stem = file.replace(/\.[a-z]+$/i, "");
  if (DOCUMENTS[stem]) return DOCUMENTS[stem];
  const words = stem.replace(/[_-]+/g, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export const OUTCOMES: Record<Outcome, string> = {
  FUND: "Fund",
  REFER: "Refer",
  DECLINE: "Decline",
};

/** Where an application is, as one line of the queue. */
export const STATES: Record<State, string> = {
  RECEIVED: "Waiting to be read",
  PARSING: "Reading the pages",
  EXTRACTING: "Picking out the figures",
  NEEDS_REVIEW_EXTRACTION: "Check what was read",
  SCORING: "Scoring",
  DECIDING: "Writing the decision",
  NEEDS_REVIEW_DECISION: "Make the decision",
  DECIDED: "Decided",
  FAILED: "Couldn't be finished",
};

/** The stages a pack goes through on its own, in order. */
export const STAGES: State[] = ["RECEIVED", "PARSING", "EXTRACTING", "SCORING", "DECIDING"];

const VERDICTS: Record<string, string> = {
  ABSENT: "The pack doesn't seem to state this.",
  QUOTE_NOT_FOUND: "The line this was read from isn't on the page.",
  VALUE_NOT_IN_QUOTE: "The line is on the page, but it doesn't say this.",
  STITCHED: "This was pieced together from separate lines.",
  SHARED_QUOTE: "The same line was used for two different facts.",
  AMBIGUOUS_QUOTE: "This is printed more than once on the page.",
  WRONG_SIGN: "The page and the reading disagree on whether this is a loss.",
  WRONG_LABEL: "On the page, this figure stands beside a different label.",
  WRONG_CURRENCY: "The page prints a different currency.",
  MISSED: "A page seems to state this, but it wasn't read.",
  MISSING_MONTH: "The bank statement prints this month, but it wasn't read.",
};

/** Why a person is being asked. New checks get a plain answer until they have their own words. */
export const whyFlagged = (verdict: string): string =>
  VERDICTS[verdict] ?? "This didn't pass a check, so a person has to look.";

export const flagged = (fields: Field[]): Field[] => fields.filter((field) => field.needs_review);

/** The answer in one plain sentence, under the one word that sums it up. */
export function headline(detail: Detail): { word: string; sentence: string } {
  const { state, score, decision } = detail;
  if (state === "FAILED") {
    return {
      word: "Couldn't be finished",
      sentence: "Nothing was decided. Check the files, then upload the pack again.",
    };
  }
  if (state === "NEEDS_REVIEW_EXTRACTION") {
    const count = flagged(detail.fields).length;
    const facts = count === 1 ? "1 fact" : `${count} facts`;
    return {
      word: "Check what was read",
      sentence: count
        ? `A person has to check ${facts} against the page before this is scored.`
        : "A person has to look at this pack before it is scored.",
    };
  }
  if (!decision || (state !== "DECIDED" && state !== "NEEDS_REVIEW_DECISION")) {
    return { word: STATES[state], sentence: "Nobody has to do anything yet." };
  }
  if (decision.override) {
    const { outcome, actor, reason } = decision.override;
    return {
      word: OUTCOMES[outcome],
      sentence: `Decided by ${actor}, after the system referred it. “${reason}”`,
    };
  }
  // A hard stop is spelled out right under this, so the sentence doesn't say it twice.
  const stopped = score !== null && score.hard_stops.length > 0;
  const total = score ? `It scored ${score.score} out of 100.` : "";
  const why = [decision.reasons[0]?.text, total].filter(Boolean).join(" ");
  if (state === "NEEDS_REVIEW_DECISION") {
    const refer = "The system leaves this one to a credit officer.";
    return { word: "Refer", sentence: stopped ? refer : `${refer} ${why}` };
  }
  return {
    word: OUTCOMES[decision.final ?? decision.proposed],
    sentence:
      score && settledByRule(score)
        ? "One of the bank's rules declines it, whatever the points say."
        : why,
  };
}

/** Low points can decline a loan whose broken rule only asked for a person. That isn't the rule's doing. */
export const settledByRule = ({ outcome, hard_stops }: Score) =>
  hard_stops.some((stop) => stop.outcome === outcome);

const MACHINES = new Set(["worker", "sweeper", "api", "system"]);

/** One entry of the history: who, what they did, and what they said if they are a person. */
export function historyLine(
  { from, to, actor, reason }: Transition,
  detail: Pick<Detail, "fields" | "decision">,
): { who: string; did: string; said: string | null } {
  const person = !MACHINES.has(actor);
  const who = person ? actor : "The system";
  if (from === "NEEDS_REVIEW_EXTRACTION") {
    const checked = detail.fields.filter((field) => field.corrected);
    const facts = checked.map((field) => `${field.label}: ${fact(field)}`).join("; ");
    return {
      who,
      did: facts ? `checked what was read. ${facts}` : "checked what was read",
      said: checked[0]?.corrected?.reason ?? (person ? reason : null),
    };
  }
  if (from === "NEEDS_REVIEW_DECISION") {
    const call = detail.decision?.override;
    return {
      who,
      did: call ? `decided: ${OUTCOMES[call.outcome]}` : "made the decision",
      said: call?.reason ?? (person ? reason : null),
    };
  }
  return { who, did: MOVES[to], said: person ? reason : null };
}

const MOVES: Record<State, string> = {
  RECEIVED: "put it back in the queue",
  PARSING: "started reading the pages",
  EXTRACTING: "started picking out the figures",
  NEEDS_REVIEW_EXTRACTION: "asked a person to check what it read",
  SCORING: "found each figure on its page and started scoring",
  DECIDING: "finished scoring",
  NEEDS_REVIEW_DECISION: "referred it to a credit officer",
  DECIDED: "decided",
  FAILED: "stopped: it couldn't finish",
};
