import assert from "node:assert/strict";
import test from "node:test";
import { day, difference, fact, money, splitTag } from "../lib/format.ts";

test("money keeps every digit it was sent", () => {
  assert.equal(money("48000.00", "USD"), "USD 48,000.00");
  assert.equal(money("999.5", "TZS"), "TZS 999.50", "one decimal place is padded");
  assert.equal(money("7", "USD"), "USD 7.00", "no decimals at all");
  assert.equal(money("-1234567.89", "USD"), "USD -1,234,567.89", "a loss keeps its sign");
  assert.equal(money("9007199254740993.01", "TZS"), "TZS 9,007,199,254,740,993.01", "past 2^53");
});

test("a fact reads the way a banker writes it", () => {
  assert.equal(fact({ kind: "date", value: "2016-05-12", currency: null }), "12 May 2016");
  assert.equal(fact({ kind: "money", value: "42000.00", currency: "USD" }), "USD 42,000.00");
  assert.equal(fact({ kind: "text", value: null, currency: null }), "Not in the pack");
  assert.equal(day("sometime in May"), "sometime in May", "an unreadable date is shown as it came");
});

test("the synthetic tag comes off the end of a name and nowhere else", () => {
  assert.deepEqual(splitTag("Kesimvu Ltd (synthetic)"), ["Kesimvu Ltd", " (synthetic)"]);
  assert.deepEqual(splitTag("Kesimvu (synthetic) Ltd"), ["Kesimvu (synthetic) Ltd", ""]);
});

test("the gap between two amounts is exact", () => {
  assert.equal(difference("48000.00", "42000.00"), "6000.00");
  assert.equal(difference("0.30", "0.1"), "0.20", "floating point would say 0.19999999999999998");
});
