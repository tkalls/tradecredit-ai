"use client";

import Link from "next/link";
import type { Summary } from "@/lib/api";
import { moment, money } from "@/lib/format";
import { useQueue } from "@/lib/queries";
import { groupQueue, type Group } from "@/lib/queue";
import { OUTCOMES, STAGES, STATES } from "@/lib/words";
import { ActingAs, SyntheticMark, Wordmark } from "./Bar";
import { Mark } from "./Mark";
import { Name } from "./Name";
import { Trouble } from "./Trouble";
import { Upload } from "./Upload";

const TITLES: Record<Group, string> = {
  person: "Waiting for a person",
  working: "Being read and scored",
  finished: "Decided",
};

export function Queue() {
  const { data, trouble } = useQueue();
  const items = data?.items ?? [];
  const groups = groupQueue(items);
  const waiting = groups.person.length;
  return (
    <>
      <header className="desk">
        <div className="mx-auto max-w-6xl px-5 pt-3 pb-8">
          <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
            <Wordmark />
            <span className="flex-1" />
            <div className="max-md:order-last max-md:basis-full">
              <ActingAs />
            </div>
            <SyntheticMark />
          </div>
          <div className="mt-8 grid items-center gap-6 lg:grid-cols-2">
            <h1 className="text-4xl leading-tight font-semibold tracking-tight text-balance">
              {data ? count(waiting) : "Loan applications"}
            </h1>
            <Upload />
          </div>
        </div>
      </header>
      <main className="mx-auto grid max-w-6xl gap-8 px-5 py-8">
        {trouble && <Trouble>{trouble}</Trouble>}
        {!data && !trouble && <p role="status">Loading the applications</p>}
        {data && items.length === 0 && (
          <p className="text-lg">No applications yet. Upload one above to see it read and scored.</p>
        )}
        {(Object.keys(TITLES) as Group[]).map((group) => (
          <Section key={group} title={TITLES[group]} items={groups[group]} all={items} />
        ))}
      </main>
    </>
  );
}

function count(waiting: number): string {
  if (waiting === 0) return "No application needs a person right now";
  return waiting === 1 ? "1 application needs a person" : `${waiting} applications need a person`;
}

function Section({ title, items, all }: { title: string; items: Summary[]; all: Summary[] }) {
  if (items.length === 0) return null;
  return (
    <section>
      <h2 className="mb-2 font-semibold">{title}</h2>
      <ul className="overflow-hidden rounded-lg border border-rule bg-white">
        {items.map((item) => (
          <li key={item.id} className="border-rule not-first:border-t">
            <Row item={item} all={all} />
          </li>
        ))}
      </ul>
    </section>
  );
}

function Row({ item, all }: { item: Summary; all: Summary[] }) {
  return (
    <Link
      href={`/applications/${encodeURIComponent(item.id)}`}
      className="grid items-center gap-x-6 gap-y-2 px-5 py-4 -outline-offset-4 hover:bg-mist md:grid-cols-[1fr_14rem_16rem]"
    >
      <span className="text-lg font-medium">
        {item.applicant_name ? <Name>{item.applicant_name}</Name> : "Applicant not read yet"}
        {item.updated_at && (
          <span className="block text-sm font-normal text-slate">{moment(item.updated_at)}</span>
        )}
      </span>
      <Amount item={item} all={all} />
      <Where item={item} />
    </Link>
  );
}

/** The amount as a length, on one scale for the whole queue, before it's digits. */
function Amount({ item: { requested }, all }: { item: Summary; all: Summary[] }) {
  if (!requested) return <span className="text-slate max-md:hidden">Amount not read yet</span>;
  const { amount, currency } = requested;
  const same = all.flatMap(({ requested: other }) =>
    other?.currency === currency ? Number(other.amount) : [],
  );
  const share = (100 * Number(amount)) / Math.max(...same, 1);
  return (
    <span>
      {money(amount, currency)}
      <span className="mt-1 block h-1.5 rounded-full bg-petrol" style={{ width: `${share}%` }} />
    </span>
  );
}

function Where({ item: { state, outcome } }: { item: Summary }) {
  if (state === "DECIDED" && outcome) {
    return (
      <span className="flex items-center gap-2.5 font-medium">
        <Mark outcome={outcome} />
        {OUTCOMES[outcome]}
      </span>
    );
  }
  const stage = STAGES.indexOf(state);
  if (stage >= 0) {
    return (
      <span>
        {STATES[state]}
        <span aria-hidden className="mt-1.5 flex gap-1">
          {STAGES.map((name, index) => (
            <span
              key={name}
              className={`h-1.5 flex-1 rounded-full ${index <= stage ? "bg-petrol" : "bg-rule"}`}
            />
          ))}
        </span>
      </span>
    );
  }
  return (
    <span className="flex items-center gap-2.5 font-medium">
      <Mark outcome="REFER" />
      {STATES[state]}
    </span>
  );
}
