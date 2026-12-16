import test from "node:test";
import assert from "node:assert/strict";
import {
  selectDividendCollection,
  dividendAvailableYears,
  coreMetricsApproved,
  reportPeriods,
  retainAnalysisSelection,
  selectedReport,
  isSscReport,
} from "../../src/frontend/src/reportSelection.ts";
const sources = [
  { id: 1, ticker: "SYN", review_status: "approved" },
  { id: 3, ticker: "SYN", review_status: "pending_review" },
  { id: 9, ticker: "OTHER", review_status: "approved" },
];
test("selection follows the API target count rather than assuming six approved metrics", () => {
  const base = { ticker: "NEW9", scope: "consolidated", fiscal_year: 2031 };
  const complete = {
    ...base,
    run_id: 1,
    created_at: "2032-01-01",
    counts: { total: 3, approved: 3 },
  };
  const partial = {
    ...base,
    run_id: 2,
    created_at: "2032-02-01",
    counts: { total: 8, approved: 6 },
  };
  assert.equal(coreMetricsApproved(complete), true);
  assert.equal(coreMetricsApproved(partial), false);
  assert.equal(
    coreMetricsApproved({ counts: { total: 0, approved: 0 } }),
    false,
  );
  assert.equal(coreMetricsApproved({ counts: { approved: 6 } }), false);
  assert.equal(
    reportPeriods([partial, complete], ["NEW9"])[0].options[0].run_id,
    1,
  );
});
test("approved mode chooses an approved version without inheriting its approval onto the latest", () => {
  const before = structuredClone(sources);
  assert.equal(selectDividendCollection(sources, "SYN", "approved", {}).id, 1);
  assert.equal(selectDividendCollection(sources, "SYN", "preview", {}).id, 3);
  assert.equal(sources[1].review_status, "pending_review");
  assert.deepEqual(sources, before);
});
test("an explicit selection is kept even if pending, rejected or not the latest", () => {
  assert.equal(
    selectDividendCollection(sources, "SYN", "approved", { SYN: 3 }).id,
    3,
  );
  assert.equal(
    selectDividendCollection(sources, "SYN", "preview", { SYN: 1 }).id,
    1,
  );
  assert.equal(
    selectDividendCollection(sources, "SYN", "approved", { SYN: 9 }).id,
    1,
  );
});
test("without approved versions, pending stays pending and absent issuer stays absent", () => {
  assert.equal(
    selectDividendCollection([sources[1]], "SYN", "approved", {}).review_status,
    "pending_review",
  );
  assert.equal(
    selectDividendCollection(sources, "NONE", "preview", {}),
    undefined,
  );
});
test("dividend analysis prioritizes full table approval over newer six-metric approval", () => {
  const base = {
    ticker: "SYN",
    fiscal_year: 2025,
    scope: "consolidated",
    counts: { approved: 6 },
  };
  const reports = [
    { ...base, run_id: 1, created_at: "2026-10-01", dataset_approved: true },
    { ...base, run_id: 2, created_at: "2026-10-19", dataset_approved: false },
  ];
  const before = structuredClone(reports);
  assert.deepEqual(
    reportPeriods(reports, ["SYN"], "2024", "2025")[0].options.map(
      (r) => r.run_id,
    ),
    [1, 2],
  );
  assert.deepEqual(reports, before);
});
test("default selection prefers SSC and keeps full-table approval boundaries", () => {
  const base = {
    ticker: "SYN",
    fiscal_year: 2025,
    scope: "consolidated",
    counts: { approved: 0 },
  };
  const reports = [
    {
      ...base,
      run_id: 1,
      created_at: "2026-10-01",
      pipeline: "ssc_html_statements_v1",
      dataset_approved: true,
    },
    {
      ...base,
      run_id: 2,
      created_at: "2026-10-20",
      pipeline: "pdf_financial_statements_v1",
      dataset_approved: false,
    },
  ];
  assert.deepEqual(
    reportPeriods(reports, ["SYN"], "2025", "2025")[0].options.map(
      (r) => r.run_id,
    ),
    [1, 2],
  );
  assert.equal(reports[1].dataset_approved, false);
});
test("an older six-metric approval stays the default over a newer unapproved table on every page", () => {
  // Ca HPG 2025: trước đây Phân tích chọn bản 20, Cổ tức chọn bản 62 mới hơn chưa duyệt.
  const base = {
    ticker: "SYN",
    fiscal_year: 2025,
    scope: "consolidated",
    pipeline: "ssc_html_statements_v1",
    dataset_approved: false,
  };
  const reports = [
    {
      ...base,
      run_id: 20,
      created_at: "2026-10-15",
      counts: { total: 6, approved: 6 },
    },
    {
      ...base,
      run_id: 62,
      created_at: "2026-10-25",
      counts: { total: 6, approved: 0 },
    },
    {
      ...base,
      run_id: 88,
      created_at: "2026-11-25",
      pipeline: "rdp_json_statements_v1",
      counts: { total: 6, approved: 0 },
    },
  ];
  const [period] = reportPeriods(reports, ["SYN"]);
  assert.deepEqual(
    period.options.map((r) => r.run_id),
    [20, 62, 88],
  );
  assert.equal(selectedReport(period, {}), 20);
});

test("year options follow the issuer and source coverage, including years without a financial report", () => {
  const reports = [
    { ticker: "NEW99", scope: "consolidated", fiscal_year: 2018 },
    { ticker: "NEW99", scope: "consolidated", fiscal_year: 2022 },
    { ticker: "OTHER", scope: "consolidated", fiscal_year: 2025 },
    { ticker: "NEW99", scope: "separate", fiscal_year: 2017 },
  ];
  const before = structuredClone(reports);
  assert.deepEqual(
    dividendAvailableYears(reports, "NEW99", {
      ticker: "NEW99",
      start_year: 2019,
      end_year: 2021,
    }),
    [2018, 2019, 2020, 2021, 2022],
  );
  assert.deepEqual(dividendAvailableYears(reports, "OTHER"), [2025]);
  assert.deepEqual(
    dividendAvailableYears([], "ONLY", {
      ticker: "ONLY",
      start_year: 2020,
      end_year: 2022,
    }),
    [2020, 2021, 2022],
  );
  assert.deepEqual(
    dividendAvailableYears([], "NONE", {
      ticker: "OTHER",
      start_year: 2020,
      end_year: 2022,
    }),
    [],
  );
  assert.deepEqual(reports, before);
});

test("adding a comparison company keeps the selected baseline and explicit source exclusions", () => {
  const versions = { "AAA:2025": 12, "BBB:2025": 0 };
  const before = structuredClone(versions);
  assert.deepEqual(
    retainAnalysisSelection(["AAA", "BBB", "CCC"], "BBB", versions),
    { baseline: "BBB", versions },
  );
  assert.deepEqual(versions, before);
  assert.deepEqual(retainAnalysisSelection(["AAA", "CCC"], "BBB", versions), {
    baseline: "AAA",
    versions: { "AAA:2025": 12 },
  });
  assert.deepEqual(retainAnalysisSelection([], "BBB", versions), {
    baseline: "",
    versions: {},
  });
});

test("financial analysis prefers full-table approval and keeps explicit version choices independent", () => {
  const base = {
    ticker: "SYN",
    scope: "consolidated",
    fiscal_year: 2025,
    counts: { total: 3, approved: 3 },
  };
  const sources = [
    { ...base, run_id: 1, created_at: "2026-10-01", dataset_approved: true },
    { ...base, run_id: 2, created_at: "2026-10-20", dataset_approved: false },
  ];
  const before = structuredClone(sources);
  const period = reportPeriods(sources, ["SYN"])[0];
  assert.equal(selectedReport(period, {}), 1);
  assert.equal(selectedReport(period, { "SYN:2025": 2 }), 2);
  assert.equal(selectedReport(period, { "SYN:2025": 0 }), 0);
  assert.deepEqual(sources, before);
});

test("a removed or out-of-scope override never enters calculations or silently switches sources", () => {
  const period = { ticker: "AAA", year: 2025, options: [{ run_id: 11 }] };
  assert.equal(selectedReport(period, { "AAA:2025": 12 }), 0);
  assert.equal(selectedReport(period, { "AAA:2025": 0 }), 0);
  assert.equal(selectedReport(period, { "BBB:2025": 12 }), 11);
  assert.equal(
    selectedReport({ ...period, options: [] }, { "AAA:2025": 11 }),
    0,
  );
});

test("main analysis accepts only verified consolidated SSC tables", () => {
  const ssc = {
    scope: "consolidated",
    pipeline: "ssc_html_statements_v1",
    context_status: "verified_ssc_form",
  };
  assert.equal(isSscReport(ssc), true);
  for (const changed of [
    { scope: "separate" },
    { context_status: "unverified" },
    {
      pipeline: "pdf_financial_statements_v1",
      context_status: "verified_pdf_statements",
    },
  ])
    assert.equal(isSscReport({ ...ssc, ...changed }), false);
  const rdp = {
    scope: "consolidated",
    pipeline: "rdp_json_statements_v1",
    context_status: "unverified_table_filing_link",
  };
  assert.equal(isSscReport({ ...rdp, dataset_approved: false }), false);
  assert.equal(isSscReport({ ...rdp, dataset_approved: true }), true);
});

test("the requested span outranks recency, while a manual choice stays explicit", () => {
  const versions = [
    {
      id: 33,
      ticker: "FPT",
      review_status: "approved",
      start_year: 2023,
      end_year: 2025,
    },
    {
      id: 58,
      ticker: "FPT",
      review_status: "pending_review",
      start_year: 2025,
      end_year: 2025,
    },
  ];
  assert.equal(
    selectDividendCollection(versions, "FPT", "preview", {}, [2023, 2025]).id,
    33,
  );
  assert.equal(
    selectDividendCollection(
      versions,
      "FPT",
      "preview",
      { FPT: 58 },
      [2023, 2025],
    ).id,
    58,
  );
});
test("a newer pending collection covering one more year does not hide the approved one", () => {
  const ranges = [
    { id: 39, ticker: "SYN", review_status: "approved", start_year: 2023, end_year: 2025 },
    { id: 68, ticker: "SYN", review_status: "pending_review", start_year: 2023, end_year: 2026 },
  ];
  const years = [2023, 2024, 2025, 2026];
  assert.equal(selectDividendCollection(ranges, "SYN", "approved", {}, years).id, 39);
  assert.equal(selectDividendCollection(ranges, "SYN", "preview", {}, years).id, 68);
});
