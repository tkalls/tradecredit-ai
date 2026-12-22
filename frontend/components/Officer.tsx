"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState, type FormEvent, type ReactNode } from "react";
import { ApiError, api, type Correction, type Detail, type Field } from "@/lib/api";
import { fact } from "@/lib/format";
import { BAD_NAME, officerProblem, readAnswer } from "@/lib/input";
import { useOfficer } from "@/lib/officer";
import type { Opened } from "@/lib/places";
import { OUTCOMES, flagged, whyFlagged } from "@/lib/words";
import { OFFICER_BOX } from "./Bar";
import { Mark } from "./Mark";
import { Name } from "./Name";

type Props = {
  detail: Detail;
  onOpen: (next: Opened) => void;
  onDone: (result: "saved" | "stale") => void;
};

/** Sends an officer's action, and says what happened to it. */
function useAction<Body>(
  { detail, onDone }: Props,
  send: (id: string, officer: string, body: Body) => Promise<unknown>,
) {
  const client = useQueryClient();
  const [officer] = useOfficer();
  const action = useMutation({
    mutationFn: (body: Body) => send(detail.id, officer.trim(), body),
    onSettled: async (_data, error) => {
      const stale = error instanceof ApiError && error.status === 409;
      if (error && !stale) return;
      await client.invalidateQueries({ queryKey: ["applications"] });
      onDone(stale ? "stale" : "saved");
    },
  });
  const status = action.error instanceof ApiError ? action.error.status : 0;
  const failure = !action.error
    ? null
    : status === 422
      ? "One of these answers couldn't be read. Check the amounts, dates and currency, then send it again."
      : status === 401
        ? BAD_NAME
        : "That didn't go through, and nothing was saved. Try again in a moment.";
  return { send: action.mutate, sending: action.isPending, failure, who: officerProblem(officer) };
}

/** One problem per question, and the first one gets the keyboard. */
function focusFirst(form: HTMLFormElement, problems: Record<string, string>) {
  const [first] = Object.keys(problems);
  const question = `[data-question="${first}"] :is(input, textarea)`;
  const box = first === "who" ? document.getElementById(OFFICER_BOX) : form.querySelector(question);
  (box as HTMLElement | null)?.focus();
}

export function DecisionForm(props: Props) {
  const { version } = props.detail;
  const { send, sending, failure, who } = useAction(props, api.decide);
  const [outcome, setOutcome] = useState<"FUND" | "DECLINE" | null>(null);
  const [reason, setReason] = useState("");
  const [tried, setTried] = useState(false);
  const problems: Record<string, string> = {
    ...(!outcome && { outcome: "Pick Fund or Decline." }),
    ...(!reason.trim() && { reason: "Give your reason. It goes on the record." }),
    ...(who && { who }),
  };

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setTried(true);
    if (Object.keys(problems).length || !outcome) return focusFirst(event.currentTarget, problems);
    send({ version, outcome, reason: reason.trim() });
  }

  return (
    <Frame title="Your decision" onSubmit={submit}>
      <fieldset data-question="outcome">
        <legend className="mb-2">Should the bank lend this?</legend>
        <div className="grid grid-cols-2 gap-3">
          {(["FUND", "DECLINE"] as const).map((choice) => (
            <label key={choice} className="choice">
              <input
                type="radio"
                name="outcome"
                checked={outcome === choice}
                onChange={() => setOutcome(choice)}
                className="size-4 accent-petrol"
              />
              <Mark outcome={choice} />
              <span className="text-lg font-semibold">{OUTCOMES[choice]}</span>
            </label>
          ))}
        </div>
        {tried && <Problem>{problems.outcome}</Problem>}
      </fieldset>
      <ReasonBox value={reason} onChange={setReason} problem={tried ? problems.reason : undefined} />
      <Send sending={sending} failure={failure ?? (tried ? problems.who : undefined)}>
        Record decision
      </Send>
    </Frame>
  );
}

type Answer = { choice: "right" | "other" | "absent" | null; typed: string; currency: string };

const EMPTY: Answer = { choice: null, typed: "", currency: "" };

function read(field: Field, { choice, typed, currency }: Answer): Correction | string {
  if (choice === "right") return { field: field.name, value: field.value, currency: field.currency };
  if (choice === "absent") return { field: field.name, value: null, currency: null };
  if (choice === "other") return readAnswer(field.name, field.kind, typed, currency);
  return "Pick one, after looking at the page.";
}

export function CheckForm(props: Props) {
  const { detail, onOpen } = props;
  const fields = flagged(detail.fields);
  const { send, sending, failure, who } = useAction(props, api.review);
  const [answers, setAnswers] = useState<Record<string, Answer>>({});
  const [reason, setReason] = useState("");
  const [tried, setTried] = useState(false);
  const results = fields.map((field) => read(field, answers[field.name] ?? EMPTY));
  const problems: Record<string, string> = {
    ...Object.fromEntries(
      fields.flatMap((field, index) => {
        const result = results[index];
        return typeof result === "string" ? [[field.name, result]] : [];
      }),
    ),
    ...(!reason.trim() && { reason: "Say what you checked. It goes on the record." }),
    ...(who && { who }),
  };

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setTried(true);
    if (Object.keys(problems).length) return focusFirst(event.currentTarget, problems);
    const corrections = results.filter((result) => typeof result !== "string");
    send({ version: detail.version, reason: reason.trim(), corrections });
  }

  return (
    <Frame title={fields.length ? "Check it against the page" : "Your check"} onSubmit={submit}>
      {fields.map((field) => (
        <Question
          key={field.name}
          field={field}
          answer={answers[field.name] ?? EMPTY}
          onAnswer={(answer) => setAnswers({ ...answers, [field.name]: answer })}
          onLook={() => onOpen({ kind: "field", name: field.name })}
          problem={tried ? problems[field.name] : undefined}
        />
      ))}
      <ReasonBox value={reason} onChange={setReason} problem={tried ? problems.reason : undefined} />
      <Send sending={sending} failure={failure ?? (tried ? problems.who : undefined)}>
        Send for scoring
      </Send>
    </Frame>
  );
}

type QuestionProps = {
  field: Field;
  answer: Answer;
  onAnswer: (answer: Answer) => void;
  onLook: () => void;
  problem?: string;
};

function Question({ field, answer, onAnswer, onLook, problem }: QuestionProps) {
  const { name, label, kind, value, verdict } = field;
  const choices = [
    ...(value === null ? [] : [["right", "That's what the page says"] as const]),
    ["other", "The page says something else"] as const,
    ["absent", "The pack doesn't state it"] as const,
  ];
  return (
    <fieldset data-question={name} onFocus={onLook} className="border-l-4 border-amber pl-4">
      <legend className="float-left w-full text-lg font-semibold">{label}</legend>
      <p className="clear-both text-slate">
        {value !== null && (
          <span className="block text-ink">
            Read as{" "}
            <strong className="font-semibold">
              <Name>{fact(field)}</Name>
            </strong>
          </span>
        )}
        {whyFlagged(verdict)}{" "}
        <button type="button" onClick={onLook} className="turn text-ink">
          See the page
        </button>
      </p>
      <div className="mt-2 grid gap-2">
        {choices.map(([choice, words]) => (
          <label key={choice} className="choice">
            <input
              type="radio"
              name={name}
              checked={answer.choice === choice}
              onChange={() => onAnswer({ ...answer, choice })}
              className="size-4 accent-petrol"
            />
            <span>{words}</span>
          </label>
        ))}
      </div>
      {answer.choice === "other" && (
        <div className="mt-2 flex gap-2">
          <input
            aria-label={`${label}, as printed on the page`}
            type={kind === "date" ? "date" : "text"}
            inputMode={kind === "money" ? "decimal" : kind === "int" ? "numeric" : undefined}
            value={answer.typed}
            onChange={(event) => onAnswer({ ...answer, typed: event.target.value })}
            className="field min-w-0 flex-1"
          />
          {kind === "money" && (
            <input
              aria-label={`${label}, currency`}
              placeholder="USD"
              maxLength={3}
              value={answer.currency}
              onChange={(event) => onAnswer({ ...answer, currency: event.target.value })}
              className="field w-20 uppercase"
            />
          )}
        </div>
      )}
      <Problem>{problem}</Problem>
    </fieldset>
  );
}

function Frame(props: {
  title: string;
  onSubmit: (event: FormEvent<HTMLFormElement>) => void;
  children: ReactNode;
}) {
  return (
    <form
      id="officer"
      tabIndex={-1}
      aria-label={props.title}
      noValidate
      onSubmit={props.onSubmit}
      className="grid scroll-mt-4 gap-5"
    >
      <h2 className="text-xl font-semibold">{props.title}</h2>
      {props.children}
    </form>
  );
}

function ReasonBox(props: { value: string; onChange: (text: string) => void; problem?: string }) {
  const id = useId();
  return (
    <div data-question="reason">
      <label htmlFor={id} className="mb-1.5 block">
        Your reason
      </label>
      <textarea
        id={id}
        rows={2}
        maxLength={1000}
        value={props.value}
        onChange={(event) => props.onChange(event.target.value)}
        aria-invalid={Boolean(props.problem)}
        className="field w-full"
      />
      <Problem>{props.problem}</Problem>
    </div>
  );
}

function Problem({ children }: { children?: string }) {
  if (!children) return null;
  return <p className="mt-1.5 font-medium text-decline">{children}</p>;
}

function Send(props: { sending: boolean; failure?: string | null; children: string }) {
  return (
    <div>
      <button type="submit" disabled={props.sending} className="button-dark">
        {props.sending ? "Saving" : props.children}
      </button>
      <div role="alert">
        <Problem>{props.failure ?? undefined}</Problem>
      </div>
    </div>
  );
}
