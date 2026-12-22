import type { ReactNode } from "react";
import type { Detail, Factor, Field } from "@/lib/api";
import { groupOf } from "@/lib/queue";
import { settledByRule } from "@/lib/words";
import { same, type Opened } from "@/lib/places";
import { Amounts, GAP_RULE } from "./Amounts";

type Props = { detail: Detail; opened: Opened; onOpen: (next: Opened) => void };

const MOST_POINTS = 25; // the heaviest factor in the policy, so every bar shares one scale

/** The rules that stopped it, then the points. Picking one opens its lines on the page. */
export function Why({ detail, opened, onOpen }: Props) {
  const { score, fields } = detail;
  if (!score) return null;
  const waiting = groupOf(detail.state) === "person";
  const heaviest = Math.max(MOST_POINTS, ...score.factors.map((factor) => factor.max_points));
  const labels = score.missing.map(
    (name) => fields.find((field) => field.name === name)?.label ?? name.replaceAll("_", " "),
  );
  return (
    <div className="grid gap-6">
      {score.hard_stops.length > 0 && (
        <section aria-labelledby="stops">
          <h2 id="stops" className="mb-2 font-semibold">
            {!settledByRule(score)
              ? "It also broke a rule that sends it to a person"
              : score.outcome === "DECLINE"
                ? "Why the system declined it"
                : "Why the system referred it"}
          </h2>
          <ul className="grid gap-2">
            {score.hard_stops.map((stop, index) => {
              const target: Opened = { kind: "stop", index };
              const person = waiting && stop.outcome === "REFER";
              return (
                <Card
                  key={stop.rule}
                  open={same(opened, target)}
                  tone={person ? PERSON : stop.outcome === "DECLINE" ? DECLINED : READ}
                  always
                  onOpen={() => onOpen(target)}
                  title={<span className="text-lg leading-snug font-semibold">{stop.reason}</span>}
                >
                  {stop.rule === GAP_RULE && (
                    <Amounts
                      fields={named(fields, stop.fields)}
                      gap={person ? "person" : "settled"}
                    />
                  )}
                  <Clause detail={detail} id={stop.clause} />
                </Card>
              );
            })}
          </ul>
        </section>
      )}
      <section aria-labelledby="points">
        <h2 id="points" className="font-semibold">
          {score.score} of 100 points
        </h2>
        {settledByRule(score) && (
          <p className="text-slate">
            {score.hard_stops.length === 1
              ? "Points can't overrule the rule above."
              : "Points can't overrule the rules above."}
          </p>
        )}
        {labels.length > 0 && <p className="text-slate">Missing or incomplete: {labels.join(", ")}.</p>}
        <ul className="mt-2 -mx-3 grid">
          {score.factors.map((factor) => {
            const target: Opened = { kind: "factor", name: factor.name };
            return (
              <Card
                key={factor.name}
                open={same(opened, target)}
                tone={READ}
                onOpen={() => onOpen(target)}
                title={<Points factor={factor} heaviest={heaviest} />}
              >
                <Amounts fields={named(fields, factor.fields)} gap={null} />
                <Clause detail={detail} id={factor.clause} />
              </Card>
            );
          })}
        </ul>
      </section>
    </div>
  );
}

/** What's odd about the pack itself, like a page that talks to an AI. */
export function Alerts({ detail, opened, onOpen }: Props) {
  if (detail.alerts.length === 0) return null;
  return (
    <ul className="mb-6 grid gap-2">
      {detail.alerts.map((alert, index) => {
        const target: Opened = { kind: "alert", index };
        return (
          <Card
            key={index}
            open={same(opened, target)}
            tone={PERSON}
            always
            onOpen={() => onOpen(target)}
            title={<span className="text-lg leading-snug font-semibold">{alert.message}</span>}
          >
            {alert.place && <p className="mt-1">“{alert.place.quote}”</p>}
          </Card>
        );
      })}
    </ul>
  );
}

const PERSON = { edge: "border-amber", wash: "bg-amber-wash" };
const DECLINED = { edge: "border-decline", wash: "bg-mist" };
const READ = { edge: "border-petrol", wash: "bg-mist" };

const named = (fields: Field[], names: string[]) =>
  names.flatMap((name) => fields.find((field) => field.name === name) ?? []);

type CardProps = {
  open: boolean;
  tone: { edge: string; wash: string };
  always?: boolean; // keep the coloured edge when it's closed
  title: ReactNode;
  onOpen: () => void;
  children: ReactNode;
};

function Card({ open, tone, always = false, title, onOpen, children }: CardProps) {
  const edge = open || always ? tone.edge : "border-transparent";
  return (
    <li className={`border-l-4 px-3 py-2 ${edge} ${open ? tone.wash : "hover:bg-mist"}`}>
      <button type="button" aria-pressed={open} onClick={onOpen} className="block w-full text-left">
        {title}
      </button>
      {open && children}
    </li>
  );
}

function Points({ factor, heaviest }: { factor: Factor; heaviest: number }) {
  const { label, points, max_points, reason } = factor;
  return (
    <>
      <span className="flex justify-between gap-4 font-medium">
        <span>{label}</span>
        <span className="whitespace-nowrap">
          {points} of {max_points}
        </span>
      </span>
      <span
        aria-hidden
        className="mt-1 flex h-2.5 bg-rule"
        style={{ width: `${(100 * max_points) / heaviest}%` }}
      >
        <span className="bg-petrol" style={{ width: `${(100 * points) / max_points}%` }} />
      </span>
      <span className="mt-1 block text-slate">{reason}</span>
    </>
  );
}

/** The policy clause in full, when the decision sent it. Otherwise just its number. */
function Clause({ detail, id }: { detail: Detail; id: string }) {
  const clause = detail.decision?.reasons.find((reason) => reason.clause === id);
  return (
    <p className="mt-3 max-w-[60ch] text-sm">
      <span className="font-semibold">
        Credit policy {id}
        {clause && `, ${clause.clause_title}`}
      </span>
      {clause && <span className="block">{clause.clause_text}</span>}
    </p>
  );
}
