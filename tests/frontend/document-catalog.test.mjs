import test from "node:test";
import assert from "node:assert/strict";
import {
  buildDocumentRows,
  filterDocumentRows,
  dividendScopeKey,
} from "../../src/frontend/src/documentCatalog.ts";

const collection = (id, fields = {}) => ({
  id,
  ticker: "SYN",
  start_year: 2023,
  end_year: 2025,
  notice_count: 3,
  created_at: `2026-10-${String(id).padStart(2, "0")}T00:00:00Z`,
  review_status: "pending_review",
  ...fields,
});
const financial = {
  run_id: 1,
  ticker: "SYN",
  company_name: "Synthetic issuer",
  fiscal_year: 2025,
  created_at: "2026-10-18T00:00:00Z",
  dataset_approved: false,
  counts: { approved: 0, rejected: 0, present: 6 },
};
const filters = { ticker: "", year: "", kind: "", status: "", query: "" };

test("the default catalog shows both financial and dividend reports for an issuer", () => {
  const rows = buildDocumentRows([financial], [collection(1)]);
  assert.equal(rows.length, 2);
  assert.deepEqual(
    new Set(rows.map((r) => r.kind)),
    new Set(["financial", "dividend"]),
  );
  assert.equal(
    rows.find((r) => r.kind === "dividend").company,
    "Synthetic issuer",
  );
});
test("repeated collection runs create one visible dividend row without inheriting old approval", () => {
  const old = collection(1, { review_status: "approved" }),
    current = collection(3),
    middle = collection(2);
  const original = structuredClone([old, current, middle]);
  const rows = buildDocumentRows([], [middle, current, old]);
  assert.equal(rows.length, 1);
  assert.equal(rows[0].collection.id, 3);
  assert.equal(rows[0].status, "pending_review");
  assert.deepEqual([old, current, middle], original);
});
test("different coverage ranges and issuers are not merged or treated as replacement documents", () => {
  const rows = buildDocumentRows(
    [],
    [
      collection(1),
      collection(2, { start_year: 2025 }),
      collection(3, { ticker: "OTHER" }),
    ],
  );
  assert.equal(rows.length, 3);
  assert.equal(
    filterDocumentRows(rows, { ...filters, ticker: "SYN", year: "2024" })
      .length,
    1,
  );
  assert.equal(
    filterDocumentRows(rows, { ...filters, ticker: "SYN", year: "2025" })
      .length,
    2,
  );
});
test("an issuer with no financial report remains discoverable in the shared catalog", () => {
  const rows = buildDocumentRows(
    [financial],
    [collection(1, { ticker: "OTHER" })],
  );
  assert.equal(
    filterDocumentRows(rows, { ...filters, ticker: "OTHER" })[0].kind,
    "dividend",
  );
});
test("type, year, review status and query filters apply together to the mixed list", () => {
  const rows = buildDocumentRows(
    [financial],
    [collection(1, { review_status: "approved" })],
  );
  const selected = filterDocumentRows(rows, {
    ...filters,
    kind: "dividend",
    year: "2024",
    status: "approved",
    query: "syn",
  });
  assert.equal(selected.length, 1);
  assert.equal(
    filterDocumentRows(rows, { ...filters, kind: "financial", year: "2024" })
      .length,
    0,
  );
  assert.equal(
    filterDocumentRows(rows, {
      ...filters,
      kind: "dividend",
      status: "pending_review",
    }).length,
    0,
  );
});
test("an old collection belongs to the same display row but remains a separate version to review", () => {
  const old = collection(1),
    current = collection(2);
  assert.equal(dividendScopeKey(old), dividendScopeKey(current));
  assert.equal(buildDocumentRows([], [old, current])[0].collection.id, 2);
  assert.notEqual(old.id, current.id);
});
