import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
const require = createRequire(
  new URL("../../src/frontend/package.json", import.meta.url),
);
const { buildSync } = require("esbuild");
const root = fileURLToPath(new URL("../../src/frontend/", import.meta.url));
const source = buildSync({
  stdin: {
    contents: "export * from './src/watchlist.ts';",
    resolveDir: root,
    loader: "ts",
  },
  bundle: true,
  platform: "node",
  format: "cjs",
  write: false,
  logLevel: "silent",
}).outputFiles[0].text;
const loaded = { exports: {} };
new Function("module", "exports", "require", source)(
  loaded,
  loaded.exports,
  require,
);
const { filterEvents, disclosureCanCollect, retainVersionPair, companyDigest } =
  loaded.exports;

test("calendar filters actual source dates and retains canceled events only when requested", () => {
  const events = [
    { id: "1", ticker: "SYN", date: "2026-06-18", status: "parsed" },
    { id: "2", ticker: "SYN", date: "2026-07-15", status: "canceled" },
    { id: "3", ticker: "OTHER", date: "2026-07-16", status: "parsed" },
  ];
  const before = structuredClone(events);
  assert.deepEqual(
    filterEvents(events, "SYN", "", "", false).map((e) => e.id),
    ["1"],
  );
  assert.deepEqual(
    filterEvents(events, "SYN", "2026-07-01", "2026-07-31", true).map(
      (e) => e.id,
    ),
    ["2"],
  );
  assert.equal(
    filterEvents(events, "", "2026-08-01", "2026-07-01", true).length,
    0,
  );
  assert.deepEqual(events, before);
});

test("collection action is available only for annual consolidated SSC candidates", () => {
  for (const title of [
    "Báo cáo tài chính Hợp nhất - Năm",
    "Báo cáo tài chính năm 2025",
  ])
    assert.equal(disclosureCanCollect({ report_type: title }), true);
  for (const title of [
    "Nghị quyết ĐHĐCĐ",
    "Báo cáo tài chính Riêng - Năm",
    "Báo cáo tài chính quý 4 2025",
  ])
    assert.equal(disclosureCanCollect({ report_type: title }), false);
});

test("refreshing or extending a version catalog preserves an explicitly selected pair", () => {
  const versions = [{ run_id: 11 }, { run_id: 12 }, { run_id: 13 }];
  const before = structuredClone(versions);
  assert.deepEqual(retainVersionPair(versions, { before: "12", after: "11" }), {
    before: "12",
    after: "11",
  });
  assert.deepEqual(
    retainVersionPair([...versions, { run_id: 14 }], {
      before: "12",
      after: "11",
    }),
    { before: "12", after: "11" },
  );
  assert.deepEqual(versions, before);
});

test("changing period or deleting a selected version defaults only the missing side", () => {
  const versions = [{ run_id: 11 }, { run_id: 12 }, { run_id: 13 }];
  assert.deepEqual(retainVersionPair(versions, { before: "1", after: "2" }), {
    before: "11",
    after: "13",
  });
  assert.deepEqual(retainVersionPair(versions, { before: "12", after: "2" }), {
    before: "12",
    after: "13",
  });
  assert.deepEqual(retainVersionPair(versions, { before: "1", after: "11" }), {
    before: "12",
    after: "11",
  });
  assert.deepEqual(
    retainVersionPair([{ run_id: 11 }], { before: "1", after: "2" }),
    { before: "11", after: "" },
  );
  assert.deepEqual(retainVersionPair([], { before: "11", after: "12" }), {
    before: "",
    after: "",
  });
});

test("digest counts new disclosures, years with several versions and the next live event", () => {
  const company = { ticker: "SYN", disclosures: { new_count: 2 } };
  const events = [
    { id: "a", ticker: "SYN", date: "2026-01-05", status: "parsed" },
    { id: "b", ticker: "SYN", date: "2026-12-20", status: "canceled" },
    { id: "c", ticker: "SYN", date: "2027-01-10", status: "parsed" },
    { id: "d", ticker: "OTHER", date: "2026-12-15", status: "parsed" },
  ];
  const reports = [
    { ticker: "SYN", fiscal_year: 2025 },
    { ticker: "SYN", fiscal_year: 2025 },
    { ticker: "SYN", fiscal_year: 2024 },
    { ticker: "OTHER", fiscal_year: 2024 },
    { ticker: "OTHER", fiscal_year: 2024 },
  ];
  const digest = companyDigest(company, events, reports, "2026-12-12");
  assert.equal(digest.newDisclosures, 2);
  assert.deepEqual(digest.comparableYears, [2025]);
  assert.equal(digest.nextEvent.id, "c");
  assert.equal(
    companyDigest(company, events, [], "2027-02-01").nextEvent,
    null,
  );
});
