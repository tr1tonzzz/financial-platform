import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
const require = createRequire(
  new URL("../../src/frontend/package.json", import.meta.url),
);
const root = fileURLToPath(new URL("../../src/frontend/", import.meta.url));
const bundle = require("esbuild").buildSync({
  stdin: {
    contents: `export {DataIssueDetail} from './src/components/DataIssues.tsx'; export {SourceReviewPanel} from './src/components/SourceReviewPanel.tsx'; export {ReportReviewForm} from './src/components/ReportReviewForm.tsx';`,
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

// Payload giả định cho kiểm thử giao diện; không ghi vào kho dữ liệu.
const issue = {
  id: "report:7:balance:0",
  run_id: 7,
  ticker: "SYN",
  fiscal_year: 2031,
  title: "Tổng chưa khớp",
  detail: "Sai lệch chính xác do API cung cấp: -123456789012345678901 VND",
  status: "open",
  resolution: null,
  metric_code: null,
  job: null,
  targets: [
    {
      statement_key: "BCDKT",
      row_position: 4,
      column_position: 1,
      row_code: "400",
      row_label: "Vốn chủ sở hữu",
      column_label: "Số đầu kỳ",
      raw_value: "0",
      used_value: "0",
      unit: "VND",
    },
  ],
};
test("issue details preserve server discrepancy, exact zero and source coordinates with direct actions", () => {
  const html = render("DataIssueDetail", { issue, onReview() {} });
  for (const text of [
    "Bản #7",
    "-123456789012345678901 VND",
    "BCDKT",
    "400",
    "Số đầu kỳ",
    "Đến ô đối chiếu",
  ])
    assert.ok(html.includes(text), text);
  assert.equal((html.match(/<td>0<\/td>/g) || []).length, 2);
  assert.ok(!html.includes("Đã xử lý"));
});
test("failure before persistence stays a job issue, without invented financial rows", () => {
  const html = render("DataIssueDetail", {
    issue: {
      ...issue,
      run_id: null,
      targets: [],
      job: {
        id: "a".repeat(32),
        stage: "collect",
        error_code: "ambiguous_report_versions",
      },
    },
    onReview() {},
  });
  assert.ok(
    html.includes("Chưa tạo bản dữ liệu") &&
      html.includes("ambiguous_report_versions"),
  );
  assert.ok(!html.includes("Đến ô đối chiếu") && !html.includes("Số nguồn"));
});
test("an unresolved location stays explicit instead of picking the first row for a missing metric", () => {
  const html = render("DataIssueDetail", {
    issue: { ...issue, targets: [], metric_code: "cfo" },
    onReview() {},
  });
  assert.ok(html.includes("Đối chiếu chỉ tiêu"));
  assert.ok(!html.includes("Đến ô đối chiếu"));
});
const table = (key) => ({
  key,
  metadata: { applicable: true, unit_evidence: { unit: "VND" } },
  columns: [
    { position: 0, label: "Số cuối kỳ" },
    { position: 1, label: "Số đầu kỳ" },
  ],
  lines: [
    { position: 3, code: "300", label: "Nợ phải trả", cells: ["100", "90"] },
    { position: 4, code: "400", label: "Vốn chủ sở hữu", cells: ["0", "0"] },
  ],
});
const report = {
  ticker: "SYN",
  fiscal_year: 2031,
  run_id: 7,
  pipeline: "ssc_html_statements_v1",
  has_attachment: true,
  source: {},
  statements: [table("OTHER"), table("BCDKT")],
  metrics: [],
  counts: { total: 6 },
  processing: {},
};
test("a targeted review opens the exact table, row and column while retaining source and PDF access", () => {
  const html = render("SourceReviewPanel", {
    report,
    target: { statement_key: "BCDKT", row_position: 4, column_position: 1 },
    onCorrection() {},
  });
  assert.ok(html.includes('option value="BCDKT" selected'));
  assert.ok(
    html.includes("dòng 400") &&
      html.includes("Số đầu kỳ") &&
      html.includes("Chỉ hiện dòng đang đối chiếu"),
  );
  assert.ok(
    html.includes("source-focus-cell") &&
      html.includes("Sửa ô BCDKT dòng 400 cột 2"),
  );
  assert.ok(!html.includes("Sửa ô BCDKT dòng 300"));
  assert.ok(
    html.includes("/api/reports/7/source?attachment=true") &&
      html.includes("Bản nguồn đã lưu"),
  );
});
test("opening a problem does not bypass complete dataset evidence and review confirmation", () => {
  const html = render("ReportReviewForm", {
    report,
    focus: {
      request: 1,
      target: { statement_key: "BCDKT", row_position: 4, column_position: 1 },
    },
    onSaved() {},
  });
  assert.ok(html.includes("Có chỉ tiêu thiếu hoặc thiếu bằng chứng nguồn"));
  assert.match(
    html,
    /<button[^>]*disabled=""[^>]*>Lưu số sửa và duyệt toàn bộ<\/button>/,
  );
  assert.ok(html.includes("Tôi đã đối chiếu toàn bộ chỉ tiêu"));
});
