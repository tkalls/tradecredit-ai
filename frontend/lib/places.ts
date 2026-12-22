import type { Box, Detail, Field, Place } from "./api.ts";
import { groupOf } from "./queue.ts";

/** One page to show, with every line on it that a reason read. */
export type Pane = {
  document: string;
  page: number;
  quotes: string[];
  boxes: Box[];
  lost: string[]; // quoted, but those words aren't on the page
};

/**
 * The pages a reason read, in the order it read them. A fact the pack doesn't state has none, and
 * neither does a name with no field: the scorecard says "monthly_inflows" when months are missing.
 */
export function panesFor(fields: Field[], names: string[]): Pane[] {
  const places = names.flatMap((name) => fields.find((field) => field.name === name)?.place ?? []);
  return panesAt(places);
}

export function panesAt(places: Place[]): Pane[] {
  const panes: Pane[] = [];
  for (const { document, page, quote, boxes } of places) {
    let pane = panes.find((other) => other.document === document && other.page === page);
    if (!pane) {
      pane = blank(document, page);
      panes.push(pane);
    }
    if (boxes.length) {
      pane.quotes.push(quote);
      pane.boxes.push(...boxes);
    } else {
      pane.lost.push(quote);
    }
  }
  return panes;
}

const blank = (document: string, page: number): Pane => ({
  document,
  page,
  quotes: [],
  boxes: [],
  lost: [],
});

/** The form and the invoice, side by side, for someone deciding by eye. */
export function pagesToAsk({ fields, documents }: Detail): Pane[] {
  const pair = [
    ["requested_amount", "application_form"],
    ["invoice_total", "proforma_invoice"],
  ] as const;
  return pair.flatMap(([amount, file]) => {
    const [read] = panesFor(fields, [amount]);
    const name = read?.document ?? documents.find((other) => other.name.startsWith(file))?.name;
    return name ? [blank(name, read?.page ?? 1)] : [];
  });
}

/** The same two pages with the lines behind the answer, or the two amounts if it used neither. */
export function pagesToAnswer(detail: Detail): Pane[] {
  const asked = pagesToAsk(detail);
  const lit = (names: string[]) => {
    const read = panesFor(detail.fields, names);
    return asked.map(
      (pane) =>
        read.find((other) => other.document === pane.document && other.page === pane.page) ?? pane,
    );
  };
  const answer = lit(detail.decision?.reasons[0]?.fields ?? []);
  const found = answer.some((pane) => pane.boxes.length > 0);
  return found ? answer : lit(["requested_amount", "invoice_total"]);
}

/** What the officer has open: a reason, a flagged field, a warning, or just a document. */
export type Opened =
  | { kind: "stop"; index: number }
  | { kind: "factor"; name: string }
  | { kind: "field"; name: string }
  | { kind: "alert"; index: number }
  | { kind: "page"; document: string; page: number };

export const same = (a: Opened, b: Opened): boolean => JSON.stringify(a) === JSON.stringify(b);

/** What to open before anyone clicks: whatever matters most right now. */
export function firstToOpen({ state, alerts, fields, score, decision, documents }: Detail): Opened {
  if (state === "NEEDS_REVIEW_EXTRACTION") {
    if (alerts.length) return { kind: "alert", index: 0 };
    const field = fields.find((other) => other.needs_review);
    if (field) return { kind: "field", name: field.name };
  }
  if (score?.hard_stops.length) return { kind: "stop", index: 0 };
  const clause = decision?.reasons[0]?.clause;
  const factor = score?.factors.find((other) => other.clause === clause) ?? score?.factors[0];
  if (factor) return { kind: "factor", name: factor.name };
  return { kind: "page", document: documents[0]?.name ?? "", page: 1 };
}

/** The pages to show for it, and whether its lines are the ones a person is needed for. */
export function openPanes(detail: Detail, opened: Opened): { panes: Pane[]; person: boolean } {
  const { fields, score, alerts, state } = detail;
  const person = groupOf(state) === "person";
  switch (opened.kind) {
    case "stop": {
      const stop = score?.hard_stops[opened.index];
      return {
        panes: panesFor(fields, stop?.fields ?? []),
        person: person && stop?.outcome === "REFER",
      };
    }
    case "factor": {
      const factor = score?.factors.find((other) => other.name === opened.name);
      return { panes: panesFor(fields, factor?.fields ?? []), person: false };
    }
    case "field":
      return { panes: panesFor(fields, [opened.name]), person };
    case "alert": {
      const place = alerts[opened.index]?.place;
      return { panes: panesAt(place ? [place] : []), person };
    }
    case "page": {
      const { document, page } = opened;
      return { panes: [blank(document, page)], person: false };
    }
  }
}

export type Frame = { zoom: number; left: number; top: number };

const LINE_SHARE = 0.036; // a printed line this tall against the pane reads from across a room
const LINE_PIXELS = 18; // and on a phone it needs at least this many pixels
const MAX_ZOOM = 3;
const LABEL_EDGE = 0.06; // a value's label sits at the left margin, so keep that in view
const PHONE = 500;

/**
 * How far to zoom a page, and where to scroll it, so its lines can be read and still show the
 * words around them. `ratio` is the page's height over its width; pane sizes are in pixels.
 */
export function closeUp(boxes: Box[], ratio: number, width: number, height: number): Frame {
  if (!boxes.length || !width || !height) return { zoom: 1, left: 0, top: 0 };
  const x0 = Math.min(LABEL_EDGE, ...boxes.map((box) => box.x0));
  const x1 = Math.max(...boxes.map((box) => box.x1));
  const y0 = Math.min(...boxes.map((box) => box.y0));
  const y1 = Math.max(...boxes.map((box) => box.y1));
  const line = Math.min(...boxes.map((box) => box.y1 - box.y0));
  const pageHeight = width * ratio;
  const zoom = Math.max(
    1,
    Math.min(
      Math.max(LINE_PIXELS, LINE_SHARE * width) / (line * pageHeight),
      0.94 / (x1 - x0),
      (0.85 * height) / ((y1 - y0) * pageHeight),
      MAX_ZOOM,
    ),
  );
  const tall = (y1 - y0) * pageHeight * zoom > height;
  const middle = ((y0 + y1) / 2) * pageHeight * zoom - height / 2;
  const top = tall ? y0 * pageHeight * zoom - 24 : middle;
  return {
    zoom,
    left: Math.max(0, (x0 - 0.02) * width * zoom),
    top: Math.max(0, Math.min(top, pageHeight * zoom - height)),
  };
}

/** A page someone is reading by eye, before anything on it is marked: its empty margins cut off. */
export function reading(width: number): Frame {
  const zoom = width < PHONE ? 1.75 : 1.2;
  return { zoom, left: 0.075 * width * zoom, top: 0.05 * width * zoom };
}
