import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const require = createRequire(
  new URL("../../src/frontend/package.json", import.meta.url),
);
const root = fileURLToPath(new URL("../../src/frontend/", import.meta.url));
const { buildSync } = require("esbuild");
const bundle = buildSync({
  stdin: {
    contents: `export {RoeComparison} from './src/components/RoeComparison.tsx'; export {RoeAnalysis} from './src/components/RoeAnalysis.tsx';`,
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
const cell = (value, unit = "percent", extra = {}) => ({
  value,
  unit,
  reason: null,
  status: "preview",
  ...extra,
});
const factors = [
  { code: "net_margin", label: "Biên lợi nhuận ròng", unit: "percent" },
  { code: "asset_turnover", label: "Vòng quay tài sản", unit: "multiple" },
  {
    code: "equity_multiplier",
    label: "Hệ số tài sản / vốn chủ sở hữu",
    unit: "multiple",
  },
];
// Payload giả định kiểm cách trình bày; phép tính tài chính được kiểm ở backend.
function data() {
  const profile = (ticker, run) => ({
    ticker,
    year: 2025,
    run_id: run,
    source_sha256: "a".repeat(64),
    inputs: {
      profit: cell("100", "VND", {
        label: "LNST hợp nhất",
        review_status: "source_unreviewed",
        evidence: {
          row_code: "60",
          row_label: "Lợi nhuận sau thuế",
          columns: [{ label: "Năm nay", raw_value: "90", used_value: "100" }],
        },
      }),
      revenue: cell("200", "VND", { label: "Doanh thu thuần" }),
    },
    averages: {},
    roe: cell("12.5"),
    blockers: [],
    factors: Object.fromEntries(
      factors.map((f) => [
        f.code,
        cell("2", f.unit, { operands: ["profit", "revenue"] }),
      ]),
    ),
  });
  return {
    factors,
    substitution_orders: 6,
    limitations: ["Giới hạn từ API"],
    periods: [
      {
        year: 2025,
        profiles: [profile("AAA", 11), profile("BBB", 12)],
        comparisons: [
          {
            ticker: "BBB",
            baseline: "AAA",
            status: "preview",
            difference: cell("7.25", "percentage_points"),
            contributions: {
              net_margin: cell("8.75", "percentage_points"),
              asset_turnover: cell("-1.5", "percentage_points"),
              equity_multiplier: cell("0", "percentage_points"),
            },
            reconciliation: { status: "matched", exact_residual: "0" },
          },
        ],
      },
    ],
  };
}
const render = (source) =>
  renderToStaticMarkup(
    React.createElement(loaded.exports.RoeComparison, {
      data: source,
      year: 2025,
      onYearChange() {},
      onOpen() {},
    }),
  );

test("displays API contributions in points without recomputing them from rounded factors", () => {
  const html = render(data());
  assert.ok(html.includes("BBB so với mốc AAA"));
  for (const expected of [
    "+7,25 điểm %",
    "+8,75 điểm %",
    "-1,5 điểm %",
    "0 điểm %",
    "12,5 %",
  ])
    assert.ok(html.includes(expected), expected);
  assert.equal((html.match(/class="roe-contribution"/g) || []).length, 3);
  assert.ok(html.includes("roe-negative") && html.includes("roe-positive"));
  assert.ok(
    html.includes("Giới hạn từ API") && html.includes("chưa phải kết luận"),
  );
});

test("missing approved inputs retain reasons and cannot render a zero contribution chart", () => {
  const source = data();
  const p = source.periods[0];
  p.comparisons[0].status = "unavailable";
  p.comparisons[0].difference = cell(null, "percentage_points", {
    reason: "incomplete_dupont_inputs",
  });
  for (const f of factors)
    p.comparisons[0].contributions[f.code] = cell(null, "percentage_points");
  p.profiles[0].inputs.profit = cell(null, "VND", {
    label: "LNST hợp nhất",
    reason: "not_approved",
  });
  p.profiles[0].blockers = [
    { input: "profit", label: "LNST hợp nhất", reason: "not_approved" },
  ];
  const html = render(source);
  assert.ok(
    html.includes("Chưa được duyệt") && html.includes("Chưa đủ đầu vào hợp lệ"),
  );
  assert.match(html, /class="analysis-reason"/);
  assert.ok(
    !html.includes('class="roe-contribution"') && !html.includes("0 điểm %"),
  );
});

test("zero and losses stay visible while source location, raw and used values stay inspectable", () => {
  const source = data();
  source.periods[0].profiles[0].roe = cell("0");
  source.periods[0].profiles[1].roe = cell("-4.125");
  const html = render(source);
  for (const expected of [
    ">0 %<",
    "-4,125 %",
    "Dòng 60",
    "nguồn 90",
    "100",
    "/api/reports/11/source",
    "Bảng nguồn chưa được duyệt đầy đủ",
    "Doanh thu thuần:",
  ])
    assert.ok(html.includes(expected), expected);
  assert.ok(html.includes("a".repeat(64)));
});

test("selected baseline and additional company choices come from the returned selection", () => {
  const source = data();
  const period = source.periods[0];
  period.comparisons[0].baseline = "CCC";
  period.comparisons.push({ ...period.comparisons[0], ticker: "DDD" });
  const html = render(source);
  assert.ok(html.includes("BBB so với mốc CCC"));
  assert.ok(html.includes('aria-label="Doanh nghiệp phân rã ROE"'));
  assert.ok(html.includes("<option>DDD</option>"));
});

const annualData = () => {
  const comparison = data();
  const profile = comparison.periods[0].profiles[0];
  profile.roe = {
    ...profile.roe,
    label: "ROE hợp nhất",
    operands: ["profit", "average_equity"],
    operand_labels: {
      profit: "LNST toàn nhóm",
      average_equity: "Vốn bình quân năm",
    },
  };
  return {
    ticker: "AAA",
    factors: comparison.factors,
    limitations: comparison.limitations,
    profiles: [profile],
  };
};
const renderAnnual = (source) =>
  renderToStaticMarkup(
    React.createElement(loaded.exports.RoeAnalysis, {
      data: source,
      year: 2025,
      onYearChange() {},
      onOpen() {},
    }),
  );

test("single-company ROE uses API factors, formula labels and the same source evidence", () => {
  const html = renderAnnual(annualData());
  for (const text of [
    "AAA · ROE &amp; DuPont",
    "12,5 %",
    "Biên lợi nhuận ròng",
    "Vòng quay tài sản",
    "LNST toàn nhóm ÷ Vốn bình quân năm × 100%",
    "/api/reports/11/source",
    "nguồn 90",
    "Giới hạn từ API",
  ])
    assert.ok(html.includes(text), text);
  assert.ok(
    !html.includes("so với mốc") && !html.includes("Doanh nghiệp phân rã ROE"),
  );
});

test("annual chart keeps zero and losses but never connects across a missing year", () => {
  const source = annualData(),
    original = source.profiles[0];
  source.profiles = [
    { ...original, year: 2023, roe: { ...original.roe, value: "-4" } },
    {
      ...original,
      year: 2024,
      run_id: null,
      roe: cell(null, "percent", { reason: "missing_report" }),
    },
    { ...original, year: 2025, roe: { ...original.roe, value: "0" } },
  ];
  const html = renderAnnual(source);
  assert.ok(
    html.includes("-4 %") &&
      html.includes(">0 %<") &&
      html.includes("Chưa chọn hoặc chưa có báo cáo năm này"),
  );
  assert.ok(
    html.includes("AAA · 2023: -4 %") && html.includes("AAA · 2025: 0 %"),
  );
  assert.ok(!html.includes('stroke-width="2.5"'));
});

test("unapproved ROE remains missing and exposes the required input review", () => {
  const source = annualData(),
    p = source.profiles[0];
  p.roe = cell(null, "percent", { reason: "not_approved" });
  p.inputs.profit = { ...p.inputs.profit, value: null, reason: "not_approved" };
  p.blockers = [
    { input: "profit", label: "LNST toàn nhóm", reason: "not_approved" },
  ];
  const html = renderAnnual(source);
  assert.ok(
    html.includes("Chưa được duyệt") &&
      html.includes("Chưa có điểm dữ liệu đủ điều kiện"),
  );
  assert.ok(!html.includes("<svg"));
  assert.match(html, /class="analysis-reason"/);
});
