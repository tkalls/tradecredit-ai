"use client";

import Link from "next/link";
import { useRef, useState, type Ref } from "react";
import { flushSync } from "react-dom";
import { pageImage, type Decision, type Detail } from "@/lib/api";
import { pagesToAnswer, pagesToAsk } from "@/lib/places";
import { useApplication } from "@/lib/queries";
import { groupOf } from "@/lib/queue";
import { OUTCOMES, documentName } from "@/lib/words";
import { Amounts, GAP_RULE } from "./Amounts";
import { SyntheticMark, Wordmark } from "./Bar";
import { Mark } from "./Mark";
import { Name } from "./Name";
import { PageView } from "./PageView";
import { Trouble } from "./Trouble";

type Choice = "lend" | "don't lend";

/** Two pages and one question. The system's answer only shows after the room has given its own. */
export function Ask({ id }: { id: string }) {
  const { data: detail, trouble } = useApplication(id);
  return (
    <div className="desk flex min-h-dvh flex-col gap-3 px-5 py-3 lg:h-dvh">
      <header className="flex items-center justify-between">
        <Wordmark />
        <SyntheticMark />
      </header>
      {trouble && <Trouble>{trouble}</Trouble>}
      {!detail && !trouble && <p role="status">Loading the application</p>}
      {detail && !detail.decision && (
        <p className="text-lg">
          The system hasn&apos;t reached an answer on this one yet.{" "}
          <Link href={`/applications/${encodeURIComponent(id)}`} className="turn">
            See how far it is
          </Link>
        </p>
      )}
      {detail?.decision && <Question detail={detail} decision={detail.decision} />}
    </div>
  );
}

function Question({ detail, decision }: { detail: Detail; decision: Decision }) {
  const [choice, setChoice] = useState<Choice | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const pages = choice ? pagesToAnswer(detail) : pagesToAsk(detail);
  const applicant = detail.fields.find((field) => field.name === "applicant_name")?.value;

  function answer(next: Choice | null) {
    flushSync(() => setChoice(next));
    heading.current?.focus(); // the buttons are gone, so the keyboard and a screen reader follow
  }

  return (
    <>
      <main className="grid lg:min-h-40">
        {choice ? (
          <Answer
            detail={detail}
            decision={decision}
            choice={choice}
            heading={heading}
            onAgain={() => answer(null)}
          />
        ) : (
          <div className="flex flex-wrap items-center gap-x-10 gap-y-4">
            <div className="flex-1 max-lg:basis-full">
              <h1
                ref={heading}
                tabIndex={-1}
                className="text-5xl font-semibold tracking-tight outline-none"
              >
                Would you lend?
              </h1>
              <p className="mt-2 max-w-[58ch] text-lg text-foam">
                {applicant ? <Name>{applicant}</Name> : "This company"} wants the bank to pay for
                goods from abroad. This is its application form, and the supplier&apos;s invoice.
              </p>
            </div>
            <div className="flex gap-3 max-lg:fixed max-lg:inset-x-0 max-lg:bottom-0 max-lg:z-10 max-lg:bg-petrol max-lg:p-4">
              {(["lend", "don't lend"] as const).map((option) => (
                <button
                  key={option}
                  type="button"
                  onClick={() => answer(option)}
                  className="button-light flex-1 px-9 py-4 text-xl whitespace-nowrap"
                >
                  {option === "lend" ? "Lend" : "Don't lend"}
                </button>
              ))}
            </div>
          </div>
        )}
      </main>
      <div className="grid min-h-0 flex-1 gap-3 max-lg:auto-rows-[60svh] max-lg:pb-20 lg:grid-cols-2">
        {pages.map((pane) => (
          <section
            key={`${pane.document} ${pane.page}`}
            aria-label={documentName(pane.document)}
            className="flex min-h-0 flex-col"
          >
            <h2 className="border-b border-rule bg-white px-3 py-1.5 text-sm text-slate">
              {documentName(pane.document)}
            </h2>
            {pane.quotes.length > 0 && (
              <p className="sr-only">Marked on this page: {pane.quotes.join("; ")}</p>
            )}
            <div className="min-h-0 flex-1">
              <PageView
                src={pageImage(detail.id, pane.document, pane.page)}
                alt={`${documentName(pane.document)}, page ${pane.page}`}
                boxes={pane.boxes}
                quotes={pane.quotes}
                person={groupOf(detail.state) === "person"}
                view={choice ? "close" : "reading"}
              />
            </div>
          </section>
        ))}
      </div>
    </>
  );
}

type AnswerProps = {
  detail: Detail;
  decision: Decision;
  choice: Choice;
  heading: Ref<HTMLHeadingElement>;
  onAgain: () => void;
};

function Answer({ detail, decision, choice, heading, onAgain }: AnswerProps) {
  const [reason] = decision.reasons;
  const read = (reason?.fields ?? []).flatMap(
    (name) => detail.fields.find((field) => field.name === name) ?? [],
  );
  const stop = detail.score?.hard_stops.find(({ clause }) => clause === reason?.clause);
  const person = groupOf(detail.state) === "person";
  return (
    <div className="sheet grid items-center gap-x-10 gap-y-4 px-5 py-4 lg:grid-cols-2">
      <div>
        <p className="text-slate">You said {choice}. The system said</p>
        <h1
          ref={heading}
          tabIndex={-1}
          className="flex items-center gap-3 text-4xl font-semibold tracking-tight outline-none"
        >
          <Mark outcome={decision.proposed} className="size-9" />
          {OUTCOMES[decision.proposed]}
        </h1>
        <p className="mt-1 text-lg leading-snug">
          {reason?.text} {decision.proposed === "REFER" && "So a credit officer has to decide."}
        </p>
      </div>
      <div>
        {(!stop || stop.rule === GAP_RULE) && (
          <Amounts fields={read} gap={!stop ? null : person ? "person" : "settled"} />
        )}
        <p className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-2">
          <Link href={`/applications/${encodeURIComponent(detail.id)}`} className="button-dark py-2">
            See the full application
          </Link>
          <button type="button" onClick={onAgain} className="turn">
            Ask again
          </button>
        </p>
      </div>
    </div>
  );
}
