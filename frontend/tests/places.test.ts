import assert from "node:assert/strict";
import test from "node:test";
import {
  closeUp,
  firstToOpen,
  openPanes,
  pagesToAnswer,
  pagesToAsk,
  panesFor,
} from "../lib/places.ts";
import { refer, review } from "./examples.ts";

const A4 = 842 / 595;

test("the mismatch opens the form and the invoice, one line on each", () => {
  const { fields, score } = refer();
  const panes = panesFor(fields, score!.hard_stops[0]!.fields);
  assert.deepEqual(
    panes.map(({ document, page, quotes }) => [document, page, quotes]),
    [
      ["application_form.pdf", 1, ["Amount requested: USD 48,000.00"]],
      ["proforma_invoice.pdf", 1, ["Total: USD 42,000.00"]],
    ],
  );
});

test("twelve months on one statement are one page with twelve lines", () => {
  const { fields, score } = refer();
  const inflows = score!.factors.find((factor) => factor.name === "inflows_to_request")!;
  const panes = panesFor(fields, inflows.fields);
  assert.deepEqual(
    panes.map((pane) => [pane.document, pane.boxes.length]),
    [
      ["bank_statement.pdf", 12],
      ["application_form.pdf", 1],
    ],
  );
});

test("every reason in the example opens at least one line", () => {
  const { fields, score, decision } = refer();
  for (const reason of [...score!.hard_stops, ...score!.factors, ...decision!.reasons]) {
    const boxes = panesFor(fields, reason.fields).flatMap((pane) => pane.boxes);
    assert.ok(boxes.length > 0, `clause ${reason.clause} opens nothing`);
  }
});

test("a quote that isn't on the page still opens the page, and says what was quoted", () => {
  const [pane] = panesFor(review().fields, ["tax_id"]);
  assert.equal(pane?.document, "registration.pdf");
  assert.deepEqual(pane?.boxes, []);
  assert.deepEqual(pane?.lost, ["Taxpayer ID (TIN): SYN-TIN-418-227-Q"]);
});

test("a fact the pack doesn't state opens nothing", () => {
  const [field] = refer().fields;
  assert.deepEqual(panesFor([{ ...field!, place: null }], [field!.name]), []);
  const { fields } = refer();
  assert.deepEqual(panesFor(fields, ["monthly_inflows"]), [], "too few months: no such field");
  const [form] = panesFor(fields, ["monthly_inflows", "requested_amount"]);
  assert.equal(form?.document, "application_form.pdf", "the facts it does have still open");
});

test("a close-up makes a line readable and keeps it in view", () => {
  const box = { x0: 0.09, y0: 0.292, x1: 0.62, y1: 0.308 };
  const [width, height] = [690, 270];
  const { zoom, left, top } = closeUp([box], A4, width, height);
  const page = { width: width * zoom, height: width * zoom * A4 };
  assert.ok((box.y1 - box.y0) * page.height >= 24, "the line is tall enough to read");
  assert.ok(box.y0 * page.height > top && box.y1 * page.height < top + height, "not above or below");
  assert.ok(box.x0 * page.width > left && box.x1 * page.width < left + width, "not off the side");
});

test("a number at the right edge keeps its label at the left in view", () => {
  const { zoom, left } = closeUp([{ x0: 0.83, y0: 0.3, x1: 0.91, y1: 0.314 }], A4, 690, 270);
  assert.ok(left <= 0.09 * 690 * zoom, "the label's column is on screen");
  assert.ok(0.91 * 690 * zoom <= left + 690, "and so is the number");
});

test("a page with nothing to point at is shown whole width from the top", () => {
  assert.deepEqual(closeUp([], A4, 690, 270), { zoom: 1, left: 0, top: 0 });
});

test("the page opens on what matters most, before anyone clicks", () => {
  assert.deepEqual(firstToOpen(refer()), { kind: "stop", index: 0 }, "the rule that settled it");
  assert.deepEqual(firstToOpen(review()), { kind: "alert", index: 0 }, "the planted note");
  assert.deepEqual(firstToOpen({ ...review(), alerts: [] }), { kind: "field", name: "tax_id" });
  const reading = { ...review(), state: "PARSING" as const, alerts: [], fields: [] };
  assert.deepEqual(firstToOpen(reading), { kind: "page", document: "application_form.pdf", page: 1 });
});

test("amber marks a line only while a person is needed for it", () => {
  const detail = refer();
  assert.equal(openPanes(detail, { kind: "stop", index: 0 }).person, true);
  assert.equal(openPanes(detail, { kind: "factor", name: "current_ratio" }).person, false);
  detail.state = "DECIDED";
  assert.equal(openPanes(detail, { kind: "stop", index: 0 }).person, false, "already decided");
});

test("the opener shows the form and the invoice with nothing marked on them", () => {
  const pages = pagesToAsk(refer());
  assert.deepEqual(
    pages.map((pane) => pane.document),
    ["application_form.pdf", "proforma_invoice.pdf"],
  );
  assert.deepEqual(pages.flatMap((pane) => [...pane.boxes, ...pane.quotes]), [], "no hints");
});

test("the answer lights the lines behind it, or the two amounts if they were on other pages", () => {
  const detail = refer();
  const quotes = () => pagesToAnswer(detail).map((pane) => pane.quotes);
  assert.deepEqual(quotes(), [["Amount requested: USD 48,000.00"], ["Total: USD 42,000.00"]]);
  detail.decision!.reasons[0]!.fields = ["supplier_country"];
  assert.deepEqual(quotes(), [[], ["Country of origin: Norvania (synthetic)"]]);
  detail.decision!.reasons[0]!.fields = ["operating_income"];
  assert.deepEqual(quotes(), [["Amount requested: USD 48,000.00"], ["Total: USD 42,000.00"]]);
});
