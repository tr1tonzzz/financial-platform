import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import {
  analysisCoverage,
  reportForFilters,
  reportReviewLabel,
} from "../../src/frontend/src/reportSelection.ts";
import { billionToVnd, money, vndInput } from "../../src/frontend/src/formatting.ts";

const require = createRequire(
  new URL("../../src/frontend/package.json", import.meta.url),
);
const root = fileURLToPath(new URL("../../src/frontend/", import.meta.url));
const { buildSync } = require("esbuild");
const bundle = buildSync({
  stdin: {
    contents: `export {StatementTable,filterStatementLines} from './src/components/StatementTable.tsx'; export {MetricTable} from './src/components/MetricTable.tsx'; export {EvidenceDrawer} from './src/components/EvidenceDrawer.tsx';`,
    resolveDir: root,
    loader: "tsx",
  },
  absWorkingDir: root,
  bundle: true,
  platform: "node",
  format: "cjs",
  jsx: "automatic",
  write: false,
  define: { "import.meta.env": "{}" },
  external: ["react", "react/*"],
  logLevel: "silent",
}).outputFiles[0].text;
const loaded = { exports: {} };
new Function("module", "exports", "require", bundle)(
  loaded,
  loaded.exports,
  require,
);
const React = require("react");
const { renderToStaticMarkup } = require("react-dom/server");
const render = (name, props) =>
  renderToStaticMarkup(React.createElement(loaded.exports[name], props));

const reports = [
  { run_id: 21, ticker: "AAA", fiscal_year: 2025 },
  { run_id: 19, ticker: "AAA", fiscal_year: 2025 },
  { run_id: 18, ticker: "BBB", fiscal_year: 2024 },
];
test("widening data filters and refreshing the catalog retain an explicit older version", () => {
  const before = structuredClone(reports);
  assert.equal(reportForFilters(reports, 19, "AAA", "2025"), 19);
  assert.equal(reportForFilters(reports, 19, "", ""), 19);
  assert.equal(
    reportForFilters(
      [...reports, { run_id: 25, ticker: "AAA", fiscal_year: 2025 }],
      19,
      "AAA",
      "",
    ),
    19,
  );
  assert.deepEqual(reports, before);
});
test("an unavailable issuer-year stays empty rather than silently choosing another year", () => {
  assert.equal(reportForFilters(reports, 21, "BBB", "2025"), null);
  assert.equal(reportForFilters(reports, 21, "BBB", ""), 18);
  assert.equal(
    reportForFilters(
      reports.filter((r) => r.run_id !== 19),
      19,
      "AAA",
      "2025",
    ),
    21,
  );
  assert.equal(reportForFilters([], null, "", ""), null);
});
test("version labels distinguish full table approval, partial core approval and rejection", () => {
  assert.equal(
    reportReviewLabel({ dataset_approved: true }),
    "Bộ bảng đã duyệt",
  );
  assert.equal(
    reportReviewLabel({ counts: { approved: 3, total: 8 } }),
    "3/8 chỉ tiêu nền đã duyệt",
  );
  assert.equal(reportReviewLabel({ review_status: "rejected" }), "Đã từ chối");
});

test("coverage uses the analysis choice per year and names the run awaiting review", () => {
  const run = (run_id, fiscal_year, pipeline, extra = {}) => ({
    run_id,
    ticker: "AAA",
    fiscal_year,
    scope: "consolidated",
    pipeline,
    context_status:
      pipeline === "ssc_html_statements_v1" ? "verified_ssc_form" : null,
    dataset_approved: false,
    created_at: `2026-10-${String(run_id).padStart(2, "0")}`,
    counts: { approved: 0, total: 6 },
    ...extra,
  });
  const rows = analysisCoverage(
    [
      run(1, 2025, "ssc_html_statements_v1", { dataset_approved: true }),
      run(2, 2025, "ssc_html_statements_v1"),
      run(3, 2024, "ssc_html_statements_v1", {
        counts: { approved: 6, total: 6 },
      }),
      run(4, 2023, "rdp_json_statements_v1"),
      run(5, 2023, "pdf_financial_statements_v1"),
      run(6, 2022, "pdf_financial_statements_v1"),
    ],
    "AAA",
  );
  assert.deepEqual(
    rows.map((r) => [r.year, r.state, r.analysis?.run_id ?? null]),
    [
      [2025, "approved", 1],
      [2024, "core_only", 3],
      [2023, "unavailable", null],
      [2022, "unavailable", null],
    ],
  );
  assert.equal(rows[2].awaiting.run_id, 4);
  assert.equal(rows[3].awaiting, null);
  assert.equal(rows[0].latest.run_id, 2);
});

test("scenario input in billions converts back to exact VND and rejects ambiguous text", () => {
  assert.equal(billionToVnd("12.000"), "12000000000000");
  assert.equal(billionToVnd(" 1.762,011 "), "1762011000000");
  assert.equal(billionToVnd("−4.358,358"), "-4358358000000");
  assert.equal(billionToVnd("150,5"), "150500000000");
  assert.equal(billionToVnd("-0"), "0");
  assert.equal(billionToVnd(money("-1026495000000", "billion")), "-1026495000000");
  for (const bad of ["", "1,2,3", "12.00", "1e3", "abc", "1,1234567890"])
    assert.equal(billionToVnd(bad), null, bad);
});

// Dữ liệu giả định chỉ dùng kiểm tra hiển thị; không đưa vào kho dữ liệu hệ thống.
const statement = {
  key: "BCLCTT",
  review_status: "pending_review",
  metadata: { unit_evidence: { unit: "VND" } },
  columns: [
    { position: 0, label: "Năm nay", fiscal_year: 2025 },
    { position: 1, label: "Năm trước", fiscal_year: 2024 },
  ],
  lines: [
    {
      position: 0,
      code: "09",
      label: "Thay đổi các khoản phải thu",
      cells: ["0", "(1.200)"],
      reviewed_cells: ["", ""],
      unit_kind: "money",
    },
    {
      position: 1,
      code: "30",
      label: "Lưu chuyển tiền đầu tư",
      cells: ["", "200"],
      reviewed_cells: ["", ""],
      unit_kind: "money",
    },
  ],
};
test("statement search accepts unaccented words and codes without changing source rows", () => {
  const before = structuredClone(statement.lines);
  const filter = loaded.exports.filterStatementLines;
  assert.deepEqual(
    filter(statement.lines, "doi phai thu").map((l) => l.code),
    ["09"],
  );
  assert.deepEqual(
    filter(statement.lines, "30 dau tu").map((l) => l.code),
    ["30"],
  );
  assert.equal(filter(statement.lines, "khong ton tai").length, 0);
  assert.deepEqual(filter(statement.lines, "   "), statement.lines);
  assert.deepEqual(statement.lines, before);
});
test("source zero and negative formatting survive while blank approved cells remain missing", () => {
  const props = { statement, onSelect() {} };
  const raw = render("StatementTable", { ...props, approvedOnly: false });
  assert.ok(
    raw.includes(">0</button>") &&
      raw.includes("(1.200)") &&
      raw.includes("Trống trong nguồn"),
  );
  assert.ok(
    raw.includes(
      'aria-label="Xem nguồn Thay đổi các khoản phải thu · Năm trước"',
    ),
  );
  assert.ok(raw.includes('role="region"') && raw.includes('tabindex="0"'));
  const approved = render("StatementTable", { ...props, approvedOnly: true });
  assert.ok(approved.includes("Chưa có giá trị đã duyệt"));
  assert.ok(!approved.includes("(1.200)") && !approved.includes(">0</button>"));
});
test("source drawer retains the selected column and never calls an unapproved metric approved", () => {
  const report = {
    ticker: "AAA",
    fiscal_year: 2025,
    run_id: 19,
    pipeline: "ssc_html_statements_v1",
    source: {},
    sha256: "a".repeat(64),
  };
  const line = render("EvidenceDrawer", {
    report,
    proof: { line: statement.lines[0], statement, columnIndex: 1 },
    canReview: false,
    onClose() {},
    onSaved() {},
  });
  assert.ok(line.includes("Ô đã chọn · Năm trước") && line.includes("(1.200)"));
  const metric = {
    label: "LNST",
    value: "100",
    approved_value: null,
    extracted_value: "100",
    evidence: {},
    reviews: [],
    review_status: "pending_review",
  };
  const html = render("EvidenceDrawer", {
    report,
    proof: { metric },
    approvedOnly: true,
    canReview: false,
    onClose() {},
    onSaved() {},
  });
  assert.ok(
    html.includes("Giá trị đã duyệt") &&
      html.includes("Chưa có giá trị đã duyệt"),
  );
  assert.ok(html.includes("Số đang dùng để kiểm tra: 100 VND"));
  assert.ok(!html.includes("<strong>100</strong>"));
});

test("share price input accepts Vietnamese grouping and rejects non-positive or decimal prices", () => {
  assert.equal(vndInput("61.500"), "61500");
  assert.equal(vndInput(" 61 500 "), "61500");
  for (const bad of ["", "0", "-5", "61,5", "abc", "0100"]) assert.equal(vndInput(bad), null);
});
