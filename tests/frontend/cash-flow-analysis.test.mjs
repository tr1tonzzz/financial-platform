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
    contents: `export {CashFlowAnalysis} from './src/components/CashFlowAnalysis.tsx';`,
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
const cell = (value, label = "Dòng thử", reason = null) => ({
  value,
  label,
  reason,
  unit: "VND",
  status: value === null ? "unavailable" : "preview",
});
const check = (value = "0", status = "matched") => ({
  status,
  residual: cell(value),
  tolerance_vnd: "0",
});
function data() {
  const current = {
    year: 2025,
    run_id: 24,
    source_sha256: "b".repeat(64),
    source_column_role: "current",
    method: "indirect",
    status: "preview",
    complete: true,
    reconciled: true,
    lines: {
      "01": cell("1000000000", "Lợi nhuận trước thuế"),
      "09": cell("-123000000", "Phải thu"),
      20: cell("877000000", "CFO báo cáo"),
    },
    groups: {},
    net_income: cell("800000000", "LNST"),
    calculated_cfo: cell("877000000"),
    subtotal_check: check(),
    reconciliation: check(),
    issues: [],
    steps: [
      {
        code: "01",
        label: "LNTT",
        value: "1000000000",
        before: "0",
        after: "1000000000",
        role: "start",
      },
      {
        code: "working_capital",
        label: "Vốn lưu động",
        value: "-123000000",
        before: "1000000000",
        after: "877000000",
        role: "change",
      },
      {
        code: "20",
        label: "CFO báo cáo",
        value: "877000000",
        before: "0",
        after: "877000000",
        role: "total",
      },
    ],
  };
  current.lines["09"].evidence = {
    row_code: "09",
    row_label: "Tăng, giảm các khoản phải thu",
    columns: [
      { label: "Năm nay", raw_value: "-120000000", used_value: "-123000000" },
    ],
  };
  const previous = structuredClone(current);
  previous.year = 2024;
  previous.source_column_role = "comparative";
  return {
    formula_version: "synthetic",
    method: "indirect",
    operand_codes: ["01", "09"],
    group_labels: { working_capital: "Vốn lưu động" },
    limitations: ["Giới hạn từ API"],
    periods: [
      {
        year: 2025,
        current,
        previous,
        change: {
          complete: true,
          difference: cell("0"),
          contributions: { "01": cell("0"), "09": cell("0") },
          residual_difference: cell("0"),
          explained: cell("0"),
          reconciliation: check(),
        },
      },
    ],
  };
}
const render = (source) =>
  renderToStaticMarkup(
    React.createElement(loaded.exports.CashFlowAnalysis, {
      data: source,
      year: 2025,
      onYearChange() {},
      onOpen() {},
    }),
  );

test("bridge shows signed server steps, source cells and the explicit same-version comparison basis", () => {
  const source = data();
  source.periods[0].current.lines["10"] = cell("0", "Tồn kho kiểm tra thứ tự");
  const html = render(source);
  for (const text of [
    "Cầu nối LNTT",
    "LNST hợp nhất",
    "2024 · Cột năm trước cùng bản",
    "không thay số của báo cáo độc lập",
    "−0,123",
    "/api/reports/24/source",
    "-120000000",
    "-123000000",
    "Giới hạn từ API",
  ])
    assert.ok(html.includes(text), text);
  assert.ok(
    html.includes("<svg") &&
      html.includes('aria-label="Vốn lưu động: -123.000.000 đồng"'),
  );
  assert.ok(html.includes("b".repeat(64)));
  const evidence = html.slice(html.indexOf("<summary>2025 · Cột năm nay"));
  assert.ok(
    evidence.indexOf("Lợi nhuận trước thuế") <
      evidence.indexOf("Tồn kho kiểm tra thứ tự"),
  );
});

test("source mismatch remains visible and does not generate a reconciled waterfall", () => {
  const source = data(),
    p = source.periods[0];
  p.current.status = "mismatch";
  p.current.reconciled = false;
  p.current.steps = [];
  p.current.reconciliation = check("999000000", "different");
  p.change.complete = false;
  const html = render(source);
  assert.ok(
    html.includes("Có sai lệch cần đối chiếu") &&
      html.includes("+999.000.000 đồng"),
  );
  assert.ok(
    html.includes("không tự tạo khoản điều chỉnh") &&
      html.includes("Chưa xác nhận phân rã biến động đầy đủ"),
  );
  assert.ok(!html.includes("<svg"));
});

test("missing input remains a focusable dash while an explicit source zero stays numeric", () => {
  const source = data(),
    p = source.periods[0];
  p.current.lines["01"] = cell(null, "LNTT", "not_approved");
  p.current.lines["09"] = cell("0", "Phải thu");
  p.current.status = "partial";
  p.current.steps = [];
  p.current.issues = [{ code: "01", label: "LNTT", reason: "not_approved" }];
  const html = render(source);
  assert.ok(html.includes("Chưa được duyệt"));
  assert.match(html, /class="analysis-reason"/);
  assert.ok(html.includes(">0 đồng<"));
  assert.ok(!html.includes("<svg"));
});

test("direct cash flow statement is explicitly blocked instead of presented as an indirect bridge", () => {
  const source = data(),
    p = source.periods[0];
  p.current.reason = "direct_cash_flow_method";
  p.current.steps = [];
  p.current.status = "unavailable";
  const html = render(source);
  assert.ok(
    html.includes(
      "Báo cáo dùng phương pháp trực tiếp; không dựng cầu nối LNTT",
    ),
  );
  assert.ok(!html.includes("<svg"));
});
