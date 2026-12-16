import test from "node:test";
import assert from "node:assert/strict";
import { dividendReviewResolution } from "../../src/frontend/src/dividendReview.ts";

test("bulk approval sends exactly the displayed source plan without invented annual or share confirmation", () => {
  const plan = {
    notice_ids: ["first", "second"],
    notice_count: 2,
    excluded: [{ notice_id: "pending", reasons: ["unresolved_amendment"] }],
  };
  const before = structuredClone(plan);
  const payload = dividendReviewResolution(
    plan,
    "all",
    ["first"],
    {},
    false,
    {},
  );
  assert.deepEqual(payload.notice_ids, ["first", "second"]);
  assert.deepEqual(payload.annual_cash_policies, {});
  assert.equal(payload.basis_complete, false);
  assert.equal("complete_years" in payload, false);
  assert.deepEqual(plan, before);
});

test("review submission preserves server suggestions and never selects a different proof", () => {
  const proposed = {
    2024: { decision: "cash_dividend_total", evidence_id: "server-choice" },
  };
  const result = dividendReviewResolution(
    { notice_ids: ["one"] },
    "all",
    [],
    proposed,
    false,
    {},
  );
  assert.deepEqual(result.annual_cash_policies, proposed);
  assert.equal(result.basis_complete, false);
});

test("partial approval and explicit annual source proof remain independent", () => {
  const proof = {
    2025: {
      decision: "cash_dividend_total",
      notice_id: "annual",
      total_dps_vnd: "1200",
    },
  };
  const payload = dividendReviewResolution(
    { notice_ids: ["one", "two"], notice_count: 2, excluded: [] },
    "selected",
    ["one"],
    proof,
    true,
    {},
  );
  assert.deepEqual(payload.notice_ids, ["one"]);
  assert.deepEqual(payload.annual_cash_policies, proof);
  assert.equal(payload.basis_complete, true);
  assert.equal("eps_basis_dates" in payload, false);
});
