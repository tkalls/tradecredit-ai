import assert from "node:assert/strict";
import test from "node:test";
import { fileProblem, officerProblem, readAnswer } from "../lib/input.ts";

const pdf = (name: string, size = 1000) => ({ name, size });

test("a pack the backend would refuse is caught before it's sent", () => {
  assert.equal(fileProblem([pdf("application_form.pdf"), pdf("bank_statement.pdf")]), null);
  assert.match(fileProblem([pdf("photo.png")])!, /isn't a PDF/);
  assert.match(fileProblem([pdf("application form.pdf")])!, /Rename/, "spaces");
  assert.match(fileProblem([pdf("a..pdf")])!, /Rename/, "two dots");
  assert.match(fileProblem([pdf("big.pdf", 20 * 1024 * 1024 + 1)])!, /over 20 MB/);
  assert.match(fileProblem([pdf("a.pdf"), pdf("a.pdf")])!, /two files/);
  assert.match(fileProblem(Array.from({ length: 11 }, (_, i) => pdf(`${i}.pdf`)))!, /up to 10/);
});

test("an amount is sent as digits, the way the API reads it", () => {
  const read = (typed: string, currency = "usd") =>
    readAnswer("invoice_total", "money", typed, currency);
  const usd = { field: "invoice_total", currency: "USD" };
  assert.deepEqual(read("48,000.00"), { ...usd, value: "48000.00" });
  assert.deepEqual(read(" -39 500 "), { ...usd, value: "-39500" }, "a loss is a real answer");
  assert.equal(typeof read("48k"), "string");
  assert.equal(typeof read("1.234"), "string", "three decimals is a typo, not an amount");
  assert.equal(typeof read("48000", ""), "string", "no currency");
});

test("the other kinds are checked too, and never sent blank", () => {
  assert.equal(typeof readAnswer("tax_id", "text", "   ", ""), "string");
  assert.equal(typeof readAnswer("tenor_days", "int", "90 days", ""), "string");
  assert.equal(typeof readAnswer("registration_date", "date", "12/05/2016", ""), "string");
  assert.deepEqual(readAnswer("tenor_days", "int", "90", "USD"), {
    field: "tenor_days",
    value: "90",
    currency: null,
  });
});

test("an officer's name has to fit in a header", () => {
  assert.equal(officerProblem("Zoë Mushi"), null);
  assert.match(officerProblem("  ")!, /who you are/);
  assert.match(officerProblem("Нина")!, /Latin/);
  assert.match(officerProblem("Amina\nX-Admin: 1")!, /Latin/, "no second header");
  assert.equal(officerProblem("  Asha O'Neil-Moshi  "), null, "spaces around it are trimmed off");
  assert.match(officerProblem("Baraka M. (synthetic)")!, /can't be used/, "the backend refuses brackets");
});
