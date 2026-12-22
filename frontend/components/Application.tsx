"use client";

import Link from "next/link";
import { useRef, useState, type Ref } from "react";
import type { Detail, Field } from "@/lib/api";
import { fact } from "@/lib/format";
import { firstToOpen, type Opened } from "@/lib/places";
import { useApplication } from "@/lib/queries";
import { groupOf } from "@/lib/queue";
import { headline } from "@/lib/words";
import { ActingAs, SyntheticMark, Wordmark } from "./Bar";
import { History } from "./History";
import { Mark } from "./Mark";
import { Name } from "./Name";
import { CheckForm, DecisionForm } from "./Officer";
import { Progress } from "./Progress";
import { Stage } from "./Stage";
import { Trouble } from "./Trouble";
import { Alerts, Why } from "./Why";

/** The case on the left, as the bank received it. The answer on the right. */
export function Application({ id }: { id: string }) {
  const { data: detail, trouble } = useApplication(id);
  const [picked, setPicked] = useState<Opened | null>(null);
  const [stale, setStale] = useState(false);
  const answer = useRef<HTMLHeadingElement>(null);
  const opened = detail && (picked ?? firstToOpen(detail));

  function done(result: "saved" | "stale") {
    setStale(result === "stale");
    setPicked(null);
    answer.current?.focus(); // the form they pressed is gone, so the keyboard goes to the news
  }

  return (
    <main className="desk flex min-h-dvh flex-col lg:grid lg:h-dvh lg:grid-cols-[minmax(0,56fr)_minmax(0,44fr)] lg:grid-rows-1">
      <div className="flex min-h-0 flex-col gap-3 px-5 pt-3 max-lg:contents lg:pb-4">
        <div className="flex flex-wrap items-baseline gap-x-6 gap-y-1.5 whitespace-nowrap max-lg:px-4 max-lg:pt-3">
          <Wordmark />
          <Link href="/" className="turn text-sm text-foam">
            All applications
          </Link>
          {detail?.decision && (
            <Link href={`/ask/${encodeURIComponent(id)}`} className="turn text-sm text-foam">
              Would you lend?
            </Link>
          )}
          <span className="flex-1" />
          <SyntheticMark />
        </div>
        <div className="max-lg:px-4 max-lg:pt-1 max-lg:pb-3">
          {detail ? <Ask fields={detail.fields} /> : <h1 className="sr-only">Application</h1>}
        </div>
        {detail && opened && detail.documents.length > 0 && (
          <section
            aria-label="Documents"
            className="desk stage flex min-h-0 flex-1 flex-col"
          >
            <Stage detail={detail} opened={opened} onOpen={setPicked} />
          </section>
        )}
      </div>
      <div className="sheet flex min-h-0 flex-1 flex-col">
        <div className="border-b border-rule px-6 py-2 max-lg:px-4">
          <ActingAs />
        </div>
        <div className="flex-1 px-6 py-5 max-lg:px-4 lg:overflow-y-auto">
          {trouble && (
            <div className="mb-5">
              <Trouble>{trouble}</Trouble>
            </div>
          )}
          {!detail && !trouble && <p role="status">Loading the application</p>}
          {detail && opened && (
            <>
              {stale && (
                <div className="mb-5">
                  <Trouble>
                    Someone else changed this application first, so nothing you sent was saved. This
                    is how it stands now.
                  </Trouble>
                </div>
              )}
              <Answer detail={detail} heading={answer} />
              {groupOf(detail.state) === "working" && <Progress state={detail.state} />}
              {detail.state === "NEEDS_REVIEW_EXTRACTION" && (
                <>
                  <Alerts detail={detail} opened={opened} onOpen={setPicked} />
                  <CheckForm key={detail.version} detail={detail} onOpen={setPicked} onDone={done} />
                </>
              )}
              <Why detail={detail} opened={opened} onOpen={setPicked} />
              {detail.state === "NEEDS_REVIEW_DECISION" && (
                <div className="mt-8 border-t border-rule pt-6">
                  <DecisionForm key={detail.version} detail={detail} onOpen={setPicked} onDone={done} />
                </div>
              )}
              {detail.decision?.memo && (
                <section aria-labelledby="memo" className="mt-8">
                  <h2 id="memo" className="mb-1 font-semibold">
                    Credit memo
                  </h2>
                  <p className="max-w-[65ch] whitespace-pre-line">{detail.decision.memo}</p>
                </section>
              )}
              <History detail={detail} />
            </>
          )}
        </div>
      </div>
    </main>
  );
}

function Ask({ fields }: { fields: Field[] }) {
  const stated = (name: string) => {
    const field = fields.find((other) => other.name === name);
    return field?.value ? fact(field) : null;
  };
  const amount = stated("requested_amount");
  const days = stated("tenor_days");
  const supplier = stated("supplier_name");
  return (
    <>
      <h1 className="text-2xl leading-tight font-semibold tracking-tight">
        <Name>{stated("applicant_name") ?? "Applicant not read yet"}</Name>
      </h1>
      {amount && (
        <p className="mt-0.5 text-foam">
          Asks for <strong className="font-semibold text-white">{amount}</strong>
          {days && ` for ${days} days`}
          {supplier && (
            <>
              , to pay <Name>{supplier}</Name>
            </>
          )}
        </p>
      )}
    </>
  );
}

function Answer({ detail, heading }: { detail: Detail; heading: Ref<HTMLHeadingElement> }) {
  const { word, sentence } = headline(detail);
  const { state, decision } = detail;
  const outcome = decision && (decision.final ?? decision.proposed);
  const group = groupOf(state);
  return (
    <div className="mb-6">
      <div className="flex items-center gap-3">
        {group === "person" && <Mark outcome="REFER" className="size-9" />}
        {group === "finished" && outcome && <Mark outcome={outcome} className="size-9" />}
        <h2
          ref={heading}
          tabIndex={-1}
          className="mr-auto text-4xl font-semibold tracking-tight outline-none"
        >
          {word}
        </h2>
        {state === "NEEDS_REVIEW_DECISION" && (
          <a href="#officer" className="button-dark">
            Decide
          </a>
        )}
      </div>
      <p className="mt-2 max-w-[60ch] text-lg leading-snug">{sentence}</p>
    </div>
  );
}
