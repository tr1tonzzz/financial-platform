import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
const require = createRequire(
  new URL("../../src/frontend/package.json", import.meta.url),
);
const { buildSync } = require("esbuild");
const root = fileURLToPath(new URL("../../src/frontend/", import.meta.url));
const bundle = buildSync({
  stdin: {
    contents: `export {DividendEvidence} from './src/components/DividendFinancialAnalysis.tsx'; export {DividendHistory} from './src/components/DividendHistory.tsx'; export {DividendDocuments} from './src/components/DividendDocuments.tsx'; export {YearRangeSelect} from './src/components/YearRangeSelect.tsx'; export {DividendMetric} from './src/components/DividendMetric.tsx'; export {DividendPaymentCalendar,DividendPaymentTimeline} from './src/components/DividendPaymentTimeline.tsx'; export {DividendNotices} from './src/components/DividendNotices.tsx'; export {DividendReviewForm} from './src/components/DividendReviewForm.tsx';`,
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
const {
  DividendEvidence,
  DividendDocuments,
  DividendHistory,
  DividendMetric,
  DividendPaymentTimeline,
  DividendPaymentCalendar,
  YearRangeSelect,
  DividendNotices,
  DividendReviewForm,
} = loaded.exports;
const React = require("react");
const { renderToStaticMarkup } = require("react-dom/server");
const render = (component, props) =>
  renderToStaticMarkup(React.createElement(component, props));
const cell = (value = null, reason = "missing_basic_eps") => ({
  value,
  reason: value === null ? reason : null,
});
const year = (number, cash = "1000") => ({
  year: number,
  known_dps: cell(cash),
  annual_dps: cell(cash),
  basic_eps: cell("500"),
  payout_percent: cell("200"),
  reference_dps: { ...cell(cash), basis_method: "same_entitlement_basis" },
  coverage_confirmed: true,
  basis_chain: [],
  changes: { delta: cell(), growth: cell() },
});
const history = () => ({
  collection: { id: 1 },
  reference_basis: {
    kind: "cash_entitlement",
    date: "2026-06-20",
    notice_ids: ["one"],
  },
  reference_basis_date: "2026-06-20",
  years: [year(2025)],
  timeline: [],
  payment_timeline: [],
  payment_timeline_state: "observations",
  basis_events: [],
});

test("CafeF source rows stay observations with no invented DPS or profit year", () => {
  const data = history();
  data.market_event_supplement = {
    provider: "cafef",
    status: "collected",
    linked_notice_ids: [],
    unresolved_notice_ids: [],
    conflicts: [],
    events: [
      {
        event_id: "source-a",
        date: "2031-05-14",
        date_kind: "ex_date",
        source_text: "Cổ tức bằng Tiền, tỷ lệ 17.25%",
        percent: "17.25",
      },
      {
        event_id: "source-b",
        date: "2031-06-01",
        date_kind: "issue_date",
        source_text: "Phát hành cho CBCNV 1.234",
        percent: null,
      },
    ],
  };
  const html = render(DividendHistory, { history: data });
  assert.ok(
    html.includes("2031-05-14") &&
      html.includes("17.25%") &&
      html.includes("Ngày phát hành"),
  );
  assert.ok(html.includes("cần mệnh giá có nguồn"));
  assert.ok(!html.includes("1.725") && !html.includes("1725"));
  assert.equal(data.market_event_supplement.events[0].profit_year, undefined);
});

test("main table contains cash, stock, EPS and payout and displays actual cash zero", () => {
  const data = history();
  data.years = [year(2024, "0"), year(2025)];
  const html = render(DividendHistory, { history: data });
  const main = html.slice(html.indexOf("<table"), html.indexOf("</table>"));
  assert.equal((main.match(/<th>/g) || []).length, 7); // 5 headers + 2 profit years
  for (const title of [
    "Năm lợi nhuận",
    "Cổ tức tiền mặt",
    "Cổ tức cổ phiếu",
    "EPS cơ bản",
    "Payout",
  ])
    assert.ok(main.includes(title));
  assert.ok(!html.includes("Số trích") && !html.includes("Độ đầy đủ năm"));
  assert.match(main, /<td>0<\/td>/);
});

test("supplementary CafeF dates retain a separate source and do not imply annual confirmation", () => {
  const data = history();
  data.market_event_supplement = {
    provider: "cafef",
    status: "collected",
    requested_notice_ids: ["one"],
    linked_notice_ids: ["one"],
    unresolved_notice_ids: [],
    conflicts: [],
    errors: [],
    source: {
      url: "https://cafef.vn/source",
      sha256: "a".repeat(64),
      retrieved_at: "2026-10-25T00:00:00Z",
    },
  };
  const html = render(DividendHistory, { history: data });
  assert.ok(html.includes("Nguồn CafeF"));
  assert.ok(html.includes("không tự xác nhận đủ cổ tức năm"));
  assert.ok(html.includes("/dividend-collections/1/sources/" + "a".repeat(64)));
  const notices = render(DividendNotices, {
    collectionId: 1,
    notices: [
      {
        notice_id: "one",
        title: "Synthetic official notice",
        published_date: "2026-06-01",
        record_date: "2026-06-20",
        scheduled_payment_date: "2026-07-15",
        ex_date: "2026-06-18",
        ex_date_source: { provider: "cafef", sha256: "b".repeat(64) },
        components: [],
        source: {
          url: "https://example.invalid/official",
          sha256: "c".repeat(64),
        },
        reasons: [],
      },
    ],
  });
  assert.ok(notices.includes("Ngày không hưởng quyền bổ sung từ CafeF"));
  assert.ok(
    notices.includes("/sources/" + "b".repeat(64)) &&
      notices.includes("/sources/" + "c".repeat(64)),
  );
  assert.ok(
    notices.includes("2026-07-15") &&
      notices.includes("không phải ngày thanh toán"),
  );
});

test("stock percentage uses each server installment and never computes an annual sum or cash equivalent", () => {
  const data = history();
  const item = {
    id: "one:0",
    notice_id: "one",
    profit_year: 2025,
    ratio_percent: cell("7.5"),
    source_heading: "Synthetic stock proof",
    record_date: "2026-06-20",
    source: { sha256: "b".repeat(64) },
  };
  data.years[0].stock_dividends = {
    items: [
      item,
      { ...item, id: "two:0", notice_id: "two", ratio_percent: cell("12.5") },
    ],
    status: "available",
    scope: "observed_installments",
    annual_total_percent: null,
  };
  const html = render(DividendHistory, { history: data });
  const main = html.slice(html.indexOf("<table"), html.indexOf("</table>"));
  assert.ok(main.includes("7,5") && main.includes("12,5"));
  assert.ok(!main.includes("20%") && !main.includes("2.000"));
});

test("capitalization shares stay outside profit-year stock dividends and completion links stay candidates", () => {
  const data = history();
  data.years[0].stock_dividends = {
    items: [],
    status: "unavailable",
    reason: "no_stock_dividend_notice_not_zero",
  };
  data.share_distribution_events = [
    {
      id: "capital:0",
      notice_id: "capital",
      title: "Synthetic capitalization",
      distribution_kind: "capitalization_issue",
      profit_year: null,
      ratio_percent: cell("15"),
      ratio: { source_texts: ["Tỷ lệ thực hiện: 20:3"] },
      source_heading: "Phát hành từ vốn chủ sở hữu",
      record_date: "2025-07-22",
      rounding_terms: ["Làm tròn xuống; hủy phần lẻ"],
      reasons: [],
      source: { sha256: "a".repeat(64) },
      completion_status: "candidate",
      completion_evidence: [
        {
          notice_id: "credit",
          credit_date: "2025-08-01",
          trading_date: "2025-08-01",
          source: { sha256: "b".repeat(64) },
        },
      ],
    },
  ];
  const html = render(DividendHistory, { history: data });
  const main = html.slice(html.indexOf("<table"), html.indexOf("</table>"));
  assert.ok(!main.includes("15%"));
  assert.ok(html.includes("Tăng vốn từ vốn chủ sở hữu / cổ phiếu thưởng"));
  assert.ok(html.includes("Không gán năm lợi nhuận"));
  assert.ok(html.includes("Làm tròn xuống; hủy phần lẻ"));
  assert.ok(html.includes("chưa tự xác nhận thuộc cùng đợt phát hành"));
});
test("missing metrics show a dash with the visible reason, never an invented zero", () => {
  const html = render(DividendMetric, {
    cell: cell(null, "share_basis_not_confirmed"),
    label: "Payout 2025",
  });
  assert.match(html, /<span aria-hidden="true">—<\/span>/);
  assert.match(
    html,
    /class="analysis-reason"><span class="sr-only">Payout 2025: <\/span>[^<]+/,
  );
  assert.ok(!html.includes(">0<"));
});
const notice = (id, status, year = 2025, fields = {}) => ({
  notice_id: id,
  kind: "cash_dividend",
  review_status: status,
  components: [{ profit_year: year, dps_vnd: "1234" }],
  source: { sha256: "a".repeat(64) },
  record_date: "2026-06-20",
  scheduled_payment_date: "2026-07-15",
  ...fields,
});
test("timeline uses server-selected rows and does not reinterpret the raw source ledger", () => {
  const data = history();
  data.timeline = [
    notice("yes", "approved"),
    notice("pending", "pending_review"),
    notice("canceled", "approved", 2025, { effective_status: "canceled" }),
    notice("old", "approved", 2024),
    notice("rejected", "rejected"),
  ];
  const row = {
    notice_id: "yes",
    profit_year: 2025,
    dps_vnd: "1777",
    record_date: "2026-06-20",
    scheduled_payment_date: "2026-07-15",
    source: { sha256: "a".repeat(64) },
  };
  data.payment_timeline = [row];
  const official = render(DividendPaymentTimeline, { history: data });
  data.payment_timeline = [row, { ...row, notice_id: "pending" }];
  const preview = render(DividendPaymentTimeline, { history: data });
  assert.equal(
    (official.match(/title="Đối chiếu thông báo nguồn"/g) || []).length,
    1,
  );
  assert.equal(
    (preview.match(/title="Đối chiếu thông báo nguồn"/g) || []).length,
    2,
  );
  assert.ok(official.includes("1.777") && !official.includes("1.234"));
  assert.ok(
    official.includes("Chưa có ngày giao dịch không hưởng quyền từ nguồn"),
  );
  assert.ok(official.includes("chưa xác nhận tiền đã thực nhận"));
});
test("zero-only confirmed years differ from a missing notice list", () => {
  const data = history();
  assert.match(
    render(DividendPaymentTimeline, { history: data, preview: false }),
    /chưa kết luận cổ tức bằng 0/,
  );
  data.payment_timeline_state = "confirmed_no_cash";
  assert.match(
    render(DividendPaymentTimeline, { history: data, preview: false }),
    /đã xác nhận không chia tiền mặt/,
  );
});

test("missing server timeline is not rebuilt from raw notices in the browser", () => {
  const data = history();
  delete data.payment_timeline;
  data.timeline = [notice("yes", "approved")];
  assert.match(
    render(DividendPaymentTimeline, { history: data }),
    /Chưa có lịch quyền do máy chủ cung cấp/,
  );
});

test("payout interpretation comes from the server rather than a frontend threshold", () => {
  const data = history();
  let html = render(DividendHistory, { history: data });
  assert.ok(!html.includes("cao hơn EPS"));
  data.years[0].payout_percent.interpretation = "Diễn giải đã đối chiếu từ API";
  html = render(DividendHistory, { history: data });
  assert.ok(html.includes("Diễn giải đã đối chiếu từ API"));
});

test("annual comparison never reuses numeric changes from incomplete installments", () => {
  const data = history();
  data.years[0].changes = { delta: cell("9876"), growth: cell("65.43") };
  data.years[0].annual_changes = {
    delta: cell(null, "annual_comparison_not_confirmed"),
    growth: cell(null, "annual_comparison_not_confirmed"),
  };
  const html = render(DividendHistory, { history: data });
  const comparison = html.slice(
    html.indexOf("DPS trên cùng cơ sở cổ phiếu"),
    html.indexOf("<summary>Chênh lệch các đợt"),
  );
  assert.ok(!comparison.includes("9.876") && !comparison.includes("65,43"));
  assert.ok(comparison.includes("Chưa xác nhận tổng cả hai năm"));
  assert.ok(html.includes("9.876") && html.includes("65,43"));
  data.years[0].annual_changes = { delta: cell("300"), growth: cell("30") };
  assert.ok(render(DividendHistory, { history: data }).includes(">300</td>"));
});

test("payout label is supplied by API rather than inferred from amount or scope", () => {
  const data = history();
  data.years[0].payout_percent.label = "Nhãn kiểm chứng từ máy chủ";
  const html = render(DividendHistory, { history: data });
  assert.ok(html.includes("<small>Nhãn kiểm chứng từ máy chủ</small>"));
});

test("calendar renders server payment-year groups with profit year retained and no invented totals", () => {
  const data = history();
  const row = {
    notice_id: "one",
    profit_year: 2024,
    dps_vnd: "1777",
    record_date: "2025-06-20",
    scheduled_payment_date: "2026-07-15",
    source: { sha256: "a".repeat(64) },
  };
  data.payment_calendar = {
    scope: "selected_profit_years",
    profit_years: [2024],
    confirmed_received: false,
    groups: [
      { payment_year: 2026, items: [row] },
      {
        payment_year: null,
        items: [
          {
            ...row,
            notice_id: "two",
            scheduled_payment_date: null,
            schedule_reason: "unresolved_amendment",
          },
        ],
      },
    ],
  };
  const html = render(DividendPaymentCalendar, { history: data });
  assert.ok(
    html.includes("Lịch thanh toán năm 2026") && html.includes("<th>2024</th>"),
  );
  assert.ok(html.includes("Chưa xác định năm thanh toán"));
  assert.ok(html.includes("Chưa phải toàn bộ cổ tức trả trong từng năm"));
  assert.ok(!html.includes("3.554"));
  delete data.payment_calendar;
  assert.ok(
    render(DividendPaymentCalendar, { history: data }).includes(
      "Chưa có lịch nhóm theo năm thanh toán từ máy chủ",
    ),
  );
});

test("review form preserves API proof selection and does not rank raw candidates", () => {
  const ledger = {
    id: 1,
    review: null,
    payload: {
      ticker: "SYN",
      start_year: 2025,
      end_year: 2025,
      as_of: "2026-10-21",
      notices: [],
    },
    review_plan: { notice_ids: [], notice_count: 0, excluded: [] },
    effective_notices: [],
    annual_total_candidates: [],
    policy_document_candidates: [],
    review_summary: [
      {
        year: 2025,
        components: [],
        known_dps: cell("1000"),
        coverage_confirmed: false,
      },
    ],
    document_policy_candidates: [
      { evidence_id: "browser-choice", method: "pdf_text", page: 1 },
      {
        evidence_id: "server-choice",
        method: "paddle_detection_vietocr",
        page: 2,
      },
    ].map((c) => ({
      ...c,
      profit_year: 2025,
      decision: "cash_dividend_total",
      total_dps_vnd: "1000",
      excerpt: "Nguồn giả lập kiểm thử",
      document_title: "Synthetic proof",
      source: { sha256: "a".repeat(64) },
    })),
  };
  let html = render(DividendReviewForm, { ledger, onChanged: () => {} });
  assert.ok(
    !/<option[^>]*value="(?:browser|server)-choice"[^>]*selected/.test(html),
  );
  ledger.suggested_annual_cash_policies = {
    2025: { decision: "cash_dividend_total", evidence_id: "server-choice" },
  };
  html = render(DividendReviewForm, { ledger, onChanged: () => {} });
  assert.match(html, /<option value="server-choice" selected=""/);
  assert.ok(!/<option value="browser-choice" selected=""/.test(html));
  ledger.annual_total_candidates = [
    {
      notice_id: "official-choice",
      profit_year: 2025,
      total_dps_vnd: "1000",
      source_text: "Tổng năm trong VSDC giả lập",
    },
  ];
  ledger.suggested_annual_cash_policies = {
    2025: {
      decision: "cash_dividend_total",
      notice_id: "official-choice",
      total_dps_vnd: "1000",
    },
  };
  html = render(DividendReviewForm, { ledger, onChanged: () => {} });
  assert.match(html, /<option value="vsdc:official-choice" selected=""/);
  assert.ok(html.includes("Tổng năm trong VSDC giả lập"));
  assert.ok(!/<option value="server-choice" selected=""/.test(html));
});

test("source rules are rendered from this dataset instead of assigning current rules to historical results", () => {
  const data = {
    history: {},
    points: [{ year: 2030, inputs: {}, calculations: {} }],
    data_requirements: [],
    limitations: [],
  };
  assert.ok(
    !render(DividendEvidence, { data }).includes(
      "Quy tắc chọn nguồn của bộ dữ liệu",
    ),
  );
  data.history.data_source_policy = {
    schema_version: 2,
    mode: "fixed_field_sources",
    assignments: [
      { provider: "vsdc", label: "Quyền SYN" },
      { provider: "ssc_table", label: "BCTC SYN" },
      { provider: "cafef", label: "Ngày GDKHQ SYN" },
    ],
    rules: ["Quy tắc từ API giả lập"],
  };
  const html = render(DividendEvidence, { data });
  assert.ok(
    html.includes("Quyền SYN") &&
      html.includes("Ngày GDKHQ SYN") &&
      html.includes("Quy tắc từ API giả lập"),
  );
  assert.ok(
    html.includes("VSDC") &&
      html.includes("Bảng SSC") &&
      html.includes("CafeF"),
  );
});

test("year range uses two selects and source-backed options, with a full-period reset", () => {
  const changes = [];
  const props = {
    years: [2018, 2020, 2022],
    start: "",
    end: "",
    labelPrefix: "Cổ tức",
    onChange: (...range) => changes.push(range),
  };
  const html = render(YearRangeSelect, props);
  assert.equal((html.match(/<select/g) || []).length, 2);
  assert.ok(!html.includes("<input"));
  assert.ok(html.includes("Cổ tức từ năm") && html.includes("Cổ tức đến năm"));
  assert.ok(html.includes("Toàn bộ giai đoạn") && !html.includes("2025"));
  const fields = React.Children.toArray(YearRangeSelect(props).props.children);
  fields[0].props.children
    .find((c) => c?.type === "select")
    .props.onChange({ target: { value: "2020" } });
  fields[1].props.children
    .find((c) => c?.type === "select")
    .props.onChange({ target: { value: "2020" } });
  fields[0].props.children
    .find((c) => c?.type === "select")
    .props.onChange({ target: { value: "" } });
  assert.deepEqual(changes, [
    ["2020", "2022"],
    ["2018", "2020"],
    ["", ""],
  ]);
});

test("supplemental documents explain their annual role and never imply one document per payment", () => {
  const html = render(DividendDocuments, {
    collectionId: 1,
    documents: {
      status: "not_needed",
      documents: [],
      errors: [],
      selection: {
        method: "missing_annual_policy",
        requested_years: [],
        remaining_years: [],
      },
    },
  });
  assert.ok(html.includes("Chứng từ bổ sung xác nhận cổ tức cả năm"));
  assert.ok(html.includes("không thu thêm công bố SSC"));
  assert.ok(html.includes("vẫn chờ duyệt"));
  assert.ok(!html.includes("<table"));
});
test("unresolved annual source gaps stay explicit in the supplemental document view", () => {
  const html = render(DividendDocuments, {
    collectionId: 1,
    documents: {
      status: "collected",
      documents: [],
      errors: [],
      selection: {
        method: "missing_annual_policy",
        requested_years: [2023, 2024],
        remaining_years: [2023],
      },
    },
  });
  assert.ok(html.includes("2023, 2024"));
  assert.ok(
    html.includes("Chưa trích đủ bằng chứng tổng năm: 2023; không suy bằng 0."),
  );
  assert.ok(!html.includes("Đã tìm thấy điều khoản tổng năm"));
});

test("installment payout is visible with its scope while confirmed annual total stays absent", () => {
  const data = history();
  data.years[0] = {
    ...data.years[0],
    coverage_confirmed: false,
    annual_dps: cell(),
    calculation_scope: "announced_installments",
    reference_dps: {
      ...data.years[0].reference_dps,
      calculation_scope: "announced_installments",
    },
    payout_percent: {
      ...data.years[0].payout_percent,
      label: "DPS các đợt / EPS",
      calculation_scope: "announced_installments",
    },
  };
  const html = render(DividendHistory, { history: data });
  assert.ok(html.includes("200"));
  assert.ok(html.includes("<small>DPS các đợt / EPS</small>"));
  assert.ok(html.includes("Tăng trưởng cả năm"));
  assert.ok(html.includes("Chênh lệch các đợt đã ghi nhận"));
  assert.ok(html.includes("chưa xác nhận tổng năm"));
});
test("ordinary collection view explicitly uses VSDC and the existing SSC financial reports", () => {
  const html = render(DividendDocuments, {
    collectionId: 1,
    documents: { status: "not_requested", documents: [], errors: [] },
  });
  assert.ok(html.includes("Nguồn cổ tức: VSDC"));
  assert.ok(html.includes("BCTC dùng chung từ kho SSC"));
  assert.ok(!html.includes("<table"));
});

test("partial approval distinguishes selected cash from the matched annual source total", () => {
  const data = history();
  data.years[0] = {
    ...data.years[0],
    calculation_scope: "announced_installments",
    source_review_status: "partially_reviewed",
    annual_dps: cell(null, "not_approved"),
    components: [{ notice_id: "approved", dps_vnd: "1000" }],
    annual_reconciliation: {
      source_total_dps: "1300",
      selected_total_dps: "1000",
      confirmed_total_dps: "1300",
      status: "matched",
    },
  };
  const html = render(DividendHistory, { history: data });
  assert.ok(
    html.includes(
      "1 khoản đã duyệt thuộc dữ liệu đang xem; còn khoản chưa duyệt",
    ),
  );
  assert.ok(
    html.includes(
      "Tổng số trích nguồn: 1.300; tổng đang dùng theo chế độ duyệt: 1.000; chứng từ năm: 1.300",
    ),
  );
  assert.ok(!html.includes("Tổng các đợt chưa khớp chứng từ năm"));
});

test("restricted ESOP trading transfer explains its effect and retains the actual notice", () => {
  const n = {
    ...notice("unlock", "approved"),
    title: "SYN: Hạch toán cổ phiếu",
    source_text: "",
    reasons: [],
    share_ratio: null,
    share_change: { nature: "employee_issue" },
    share_effect: {
      kind: "trading_status_change",
      method: "explicit_restricted_share_trading",
      evidence: ["Chuyển tài khoản"],
    },
  };
  const html = render(DividendNotices, { notices: [n], collectionId: 1 });
  assert.ok(html.includes("SYN: Hạch toán cổ phiếu"));
  assert.ok(html.includes("không được dùng làm ngày phát hành"));
  assert.ok(html.includes("Đợt phát hành gốc vẫn cần được đối chiếu riêng"));
  assert.ok(!html.includes("Cần đối chiếu điều khoản phát hành và cơ sở EPS"));
});

test("payout evidence identifies the original issuance missing behind a pending coverage review", () => {
  const data = history();
  data.basis_events = [
    { notice_id: "credit", title: "SYN: Hạch toán cổ phiếu" },
  ];
  data.years[0].payout_basis = {
    status: "unavailable",
    reason: "share_basis_not_confirmed",
    reconciliation_requirements: [
      { notice_id: "credit", reason: "missing_original_share_event" },
    ],
  };
  const html = render(DividendHistory, { history: data });
  assert.ok(
    html.includes(
      "SYN: Hạch toán cổ phiếu: Chưa liên kết được thông báo hạch toán với đợt phát hành gốc",
    ),
  );
});

test("changing issuer keeps an explicitly selected year visible even outside the new source years", () => {
  const changes = [];
  const props = {
    years: [2025],
    start: "2024",
    end: "2025",
    onChange: (...range) => changes.push(range),
  };
  const html = render(YearRangeSelect, props);
  assert.ok(
    html.includes('value="2024" selected=""') &&
      html.includes("2024 · đã chọn trước đó"),
  );
  const fields = React.Children.toArray(YearRangeSelect(props).props.children);
  fields[1].props.children
    .find((c) => c?.type === "select")
    .props.onChange({ target: { value: "2025" } });
  assert.deepEqual(changes, [["2024", "2025"]]);
});
