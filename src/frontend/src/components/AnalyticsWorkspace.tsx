import { memo, useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronUp } from "lucide-react";
import { get, post } from "../api";
import type { AnalysisResult, ComparisonGroup } from "../analytics";
import type { ReportSummary } from "../types";
import { ReportVersions } from "./ReportVersions";
import {
  reportCompanies,
  reportPeriods,
  selectedReport,
  retainAnalysisSelection,
  isSscReport,
} from "../reportSelection";
import { YearRangeSelect } from "./YearRangeSelect";
import { RoeComparison } from "./RoeComparison";
import { RoeAnalysis } from "./RoeAnalysis";
import { CashFlowAnalysis } from "./CashFlowAnalysis";
import { resultLabels } from "./analytics/values";
import { ComparisonSelection } from "./analytics/ComparisonSelection";
import { CompanyLibrary } from "./analytics/CompanyLibrary";
import { ResultToolbar, type DetailView } from "./analytics/ResultToolbar";
import { TrendSection, PROFIT_CASHFLOW } from "./analytics/TrendSection";
import { YearTable, ComparisonTable } from "./analytics/MetricTables";
import { FormulaTrace } from "./analytics/FormulaTrace";
import { AnalysisNote } from "./analytics/AnalysisNote";
import { SavedAnalyses } from "./analytics/SavedAnalyses";
import { KeyFigures } from "./analytics/KeyFigures";

/**
 * Trang phân tích một doanh nghiệp và so sánh nhiều doanh nghiệp. Component này giữ lựa chọn,
 * tự gửi yêu cầu phân tích khi lựa chọn hợp lệ và chọn phần kết quả cần hiện; phần giao diện
 * nằm trong thư mục analytics/.
 */
export const AnalyticsWorkspace = memo(function AnalyticsWorkspace({
  kind,
  reports,
  loading,
  error,
  onOpen,
  selectionRequest,
  industryRevision = 0,
  routeTickers,
  onCompanyChange,
}: {
  kind: "analysis" | "comparison";
  reports: ReportSummary[];
  loading: boolean;
  error: string;
  onOpen: (run: number) => void;
  selectionRequest?: { report: ReportSummary; request: number } | null;
  industryRevision?: number;
  routeTickers?: string[];
  onCompanyChange?: (tickers: string[]) => void;
}) {
  const [tickers, setTickers] = useState<string[]>(routeTickers || []);
  const [selectionCollapsed, setSelectionCollapsed] = useState(
    Boolean(routeTickers?.length),
  );
  const selectionPanel = useRef<HTMLElement>(null);
  const [versions, setVersions] = useState<Record<string, number>>({});
  // Đường dẫn mở sẵn nhiều doanh nghiệp phải đặt đúng số lượng, nếu không phép so sánh không bao giờ chạy.
  const [companyCount, setCompanyCount] = useState(
    Math.max(2, routeTickers?.length || 0),
  );
  const [startYear, setStartYear] = useState("");
  const [endYear, setEndYear] = useState("");
  const [mode, setMode] = useState<"approved" | "preview">("approved");
  // Mở trang từ URL đã có danh sách doanh nghiệp thì lấy doanh nghiệp đầu làm mốc ngay;
  // nếu để trống, yêu cầu so sánh không được gửi vì mốc không thuộc nhóm đang chọn.
  const [baseline, setBaseline] = useState(routeTickers?.[0] || "");
  const [running, setRunning] = useState(false);
  const [failure, setFailure] = useState("");
  const [result, setResult] = useState<AnalysisResult | null>(null);
  const resultPresented = useRef(false);
  useEffect(() => {
    // Lần đầu có kết quả thì nhường chỗ cho biểu đồ. Sau đó giữ lựa chọn mở/đóng của người dùng.
    if (result && !resultPresented.current) {
      resultPresented.current = true;
      const moveFocus = selectionPanel.current?.contains(
        document.activeElement,
      );
      setSelectionCollapsed(true);
      if (moveFocus)
        requestAnimationFrame(() =>
          document
            .getElementById(`${kind}-results`)
            ?.focus({ preventScroll: true }),
        );
    }
  }, [result, kind]);
  const [metric, setMetric] = useState(
    kind === "analysis" ? PROFIT_CASHFLOW : "net_income_total",
  );
  const [tableYear, setTableYear] = useState("");
  const [note, setNote] = useState("");
  const [noteSnapshot, setNoteSnapshot] = useState<string | null>(null);
  const [savedRefresh, setSavedRefresh] = useState(0);
  const [detailView, setDetailView] = useState<DetailView>("overview");
  const [groups, setGroups] = useState<ComparisonGroup[]>([]);
  const [maximumCompanies, setMaximumCompanies] = useState<number | null>(null);
  const [groupId, setGroupId] = useState("");
  const [groupError, setGroupError] = useState("");
  const group = groups.find((item) => item.id === groupId);
  const routeTickerKey = routeTickers?.join(",");
  useEffect(() => {
    if (routeTickerKey === undefined) return;
    if (tickers.filter(Boolean).join(",") === routeTickerKey) return;
    const next = routeTickerKey ? routeTickerKey.split(",") : [];
    const retained = retainAnalysisSelection(next, baseline, versions);
    setTickers(next);
    setVersions(retained.versions);
    setBaseline(retained.baseline);
    if (kind === "comparison" && next.length > 2) setCompanyCount(next.length);
    setResult(null);
    setFailure("");
  }, [routeTickerKey, kind]);
  useEffect(() => {
    if (!selectionRequest || kind !== "analysis") return;
    const report = selectionRequest.report;
    setTickers([report.ticker]);
    setStartYear(String(report.fiscal_year));
    setEndYear(String(report.fiscal_year));
    setVersions({ [`${report.ticker}:${report.fiscal_year}`]: report.run_id });
    setResult(null);
    setFailure("");
  }, [selectionRequest, kind]);
  useEffect(() => {
    if (kind !== "comparison") return;
    const controller = new AbortController();
    get<{ groups: ComparisonGroup[]; max_companies: number }>(
      "/comparison-groups",
      controller.signal,
    )
      .then((data) => {
        if (!controller.signal.aborted) {
          setGroups(data.groups);
          setGroupId((id) =>
            data.groups.some((item) => item.id === id) ? id : "",
          );
          setMaximumCompanies(data.max_companies);
          setGroupError("");
        }
      })
      .catch((e: Error) => {
        if (!controller.signal.aborted) setGroupError(e.message);
      });
    return () => controller.abort();
  }, [kind, reports, industryRevision]);
  const sourceReports = reports.filter(isSscReport);
  const companies = reportCompanies(sourceReports).filter(
    (company) =>
      kind !== "comparison" || !group || group.tickers.includes(company.ticker),
  );
  const selectedTickers = tickers.filter(Boolean);
  const companyLimit = Math.max(
    2,
    Math.min(companies.length, maximumCompanies ?? 2),
  );
  useEffect(() => {
    // Chỉ cắt bớt khi đã biết giới hạn thật từ máy chủ và danh sách doanh nghiệp; trước đó giới hạn
    // tạm là 2 sẽ làm mất doanh nghiệp thứ ba của đường dẫn so sánh.
    if (
      kind !== "comparison" ||
      maximumCompanies === null ||
      !companies.length ||
      companyCount <= companyLimit
    )
      return;
    const count = companyLimit;
    setCompanyCount(count);
    setTickers((previous) => previous.slice(0, count));
    setResult(null);
  }, [kind, companyLimit, companyCount, maximumCompanies, companies.length]);
  const availableYears = [
    ...new Set(
      sourceReports
        .filter((r) => selectedTickers.includes(r.ticker))
        .map((r) => r.fiscal_year),
    ),
  ].sort((a, b) => a - b);
  const periods = reportPeriods(
    sourceReports,
    selectedTickers,
    startYear,
    endYear,
  );
  const chosen = periods
    .map((row) => selectedReport(row, versions))
    .filter((id) => id > 0);
  const validCompanies =
    kind === "analysis"
      ? selectedTickers.length === 1
      : tickers.length === companyCount &&
        selectedTickers.length === companyCount &&
        new Set(selectedTickers).size === companyCount;
  const validPeriod =
    (!startYear && !endYear) ||
    (Boolean(startYear) &&
      Boolean(endYear) &&
      Number(startYear) <= Number(endYear));
  const inputsDisabled = loading;
  const serializedRequest = JSON.stringify({
    kind,
    mode,
    run_ids: chosen,
    start_year: startYear ? Number(startYear) : null,
    end_year: endYear ? Number(endYear) : null,
    baseline: kind === "comparison" ? baseline : null,
    comparison_group: kind === "comparison" && groupId ? groupId : null,
  });
  // Chuỗi ổn định tránh tải lại khi chỉ đổi biểu đồ, ghi chú hoặc chuyển tab.
  const automaticRequest =
    !loading &&
    validCompanies &&
    validPeriod &&
    chosen.length &&
    (kind !== "comparison" || selectedTickers.includes(baseline))
      ? serializedRequest
      : null;
  useEffect(() => {
    setResult(null);
    setFailure("");
    setRunning(Boolean(automaticRequest));
    if (!automaticRequest) return;
    const controller = new AbortController();
    // Hủy yêu cầu cũ khi đổi lựa chọn để kết quả cũ không ghi đè doanh nghiệp mới.
    post<AnalysisResult>(
      "/analytics",
      JSON.parse(automaticRequest),
      controller.signal,
    )
      .then((data) => {
        if (controller.signal.aborted) return;
        setResult(data);
        setTableYear((current) =>
          data.years.includes(Number(current))
            ? current
            : String(data.years.at(-1)),
        );
      })
      .catch((e: Error) => {
        if (!controller.signal.aborted) setFailure(e.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setRunning(false);
      });
    return () => controller.abort();
  }, [automaticRequest, kind, reports]);
  function invalidate() {
    setResult(null);
    setFailure("");
  }
  function choose(next: string[]) {
    const retained = retainAnalysisSelection(next, baseline, versions);
    setTickers(next);
    setVersions(retained.versions);
    setBaseline(retained.baseline);
    invalidate();
    onCompanyChange?.(next.filter(Boolean));
  }
  const labels = result ? resultLabels(result) : {};
  const unit = result?.series[0].points[0].ratios[metric]?.unit || "VND";
  const selectedYear = result?.years.includes(Number(tableYear))
    ? Number(tableYear)
    : result?.years.at(-1);
  const periodControls = (
    <div className="analysis-actions">
      <YearRangeSelect
        years={availableYears}
        start={startYear}
        end={endYear}
        onChange={(from, to) => {
          setStartYear(from);
          setEndYear(to);
          invalidate();
        }}
      />
    </div>
  );
  return (
    <div className="content analytics-workspace">
      <div className="page-heading">
        {result ? (
          // Khi đã có kết quả, mã doanh nghiệp là tiêu đề: người dùng biết ngay đang đọc ai.
          <div className="subject-heading">
            <h1>
              <span className="subject-ticker">
                {result.series.map((s) => s.ticker).join(" · ")}
              </span>
              {kind === "analysis" && (
                <span className="subject-name">
                  {result.series[0].company_name}
                </span>
              )}
            </h1>
            <p>
              {kind === "analysis"
                ? "Phân tích tài chính"
                : "So sánh tài chính"}{" "}
              · BCTC năm hợp nhất ·{" "}
              {result.years.length === 1
                ? result.years[0]
                : `${result.years[0]}–${result.years.at(-1)}`}
            </p>
          </div>
        ) : (
          <div>
            <h1>
              {kind === "analysis"
                ? "Phân tích tài chính doanh nghiệp"
                : "So sánh tài chính doanh nghiệp"}
            </h1>
            <p>Báo cáo năm hợp nhất · Đơn vị ghi theo từng chỉ tiêu</p>
          </div>
        )}
      </div>
      {error && (
        <div role="alert" className="error">
          {error}
        </div>
      )}
      <div className="analysis-module-body">
        <section
          className="panel analysis-inputs"
          id={`${kind}-selection`}
          tabIndex={-1}
          ref={selectionPanel}
        >
          <div className="analysis-actions analysis-input-heading">
            <h2>
              {kind === "analysis"
                ? "Chọn doanh nghiệp phân tích"
                : "Chọn số lượng và doanh nghiệp cần so sánh"}
            </h2>
            {result && (
              <button
                className="button selection-toggle"
                type="button"
                aria-expanded={!selectionCollapsed}
                aria-controls={`${kind}-fields`}
                onClick={() => setSelectionCollapsed((collapsed) => !collapsed)}
              >
                {selectionCollapsed ? (
                  <ChevronDown size={16} />
                ) : (
                  <ChevronUp size={16} />
                )}
                {selectionCollapsed ? "Mở lựa chọn" : "Thu gọn lựa chọn"}
              </button>
            )}
            {result && !selectionCollapsed && (
              <a className="button" href={`#${kind}-results`}>
                Xem kết quả
              </a>
            )}
          </div>
          <fieldset
            id={`${kind}-fields`}
            hidden={Boolean(result) && selectionCollapsed}
            disabled={inputsDisabled}
          >
            {kind === "analysis" ? (
              <div className="analysis-company-period">
                <label>
                  Doanh nghiệp
                  <select
                    aria-label="Doanh nghiệp phân tích"
                    value={tickers[0] || ""}
                    onChange={(e) =>
                      choose(e.target.value ? [e.target.value] : [])
                    }
                  >
                    <option value="">Chọn doanh nghiệp</option>
                    {companies.map(({ ticker: t, name }) => (
                      <option key={t} value={t}>
                        {t} · {name}
                      </option>
                    ))}
                  </select>
                </label>
                {periodControls}
              </div>
            ) : (
              <ComparisonSelection
                companies={companies}
                groups={groups}
                groupId={groupId}
                groupError={groupError}
                companyCount={companyCount}
                companyLimit={companyLimit}
                tickers={tickers}
                onGroupChange={(id) => {
                  setGroupId(id);
                  choose(Array.from({ length: companyCount }, () => ""));
                }}
                onCountChange={(count) => {
                  setCompanyCount(count);
                  choose(
                    Array.from({ length: count }, (_, i) => tickers[i] || ""),
                  );
                }}
                onTickersChange={choose}
              />
            )}
            {!loading && !companies.length && (
              <p>Chưa có dữ liệu. Thu thập và duyệt BCTC hợp nhất trước.</p>
            )}
            <div className="analysis-actions">
              {kind === "comparison" && periodControls}
              <label>
                Chế độ sử dụng dữ liệu
                <select
                  aria-label="Cơ sở phân tích"
                  value={mode}
                  onChange={(e) => {
                    setMode(e.target.value as "approved" | "preview");
                    invalidate();
                  }}
                >
                  <option value="approved">Chỉ số liệu đã duyệt</option>
                  <option value="preview">Xem thử số liệu chưa duyệt</option>
                </select>
              </label>
              {kind === "comparison" && (
                <label>
                  Doanh nghiệp làm mốc
                  <select
                    aria-label="Doanh nghiệp làm mốc"
                    value={baseline}
                    onChange={(e) => {
                      setBaseline(e.target.value);
                      invalidate();
                    }}
                  >
                    {selectedTickers.map((t) => (
                      <option key={t}>{t}</option>
                    ))}
                  </select>
                </label>
              )}
            </div>
            <ReportVersions
              reports={sourceReports}
              tickers={selectedTickers}
              start={startYear}
              end={endYear}
              overrides={versions}
              onChange={(next) => {
                setVersions(next);
                invalidate();
              }}
              disabled={inputsDisabled}
            />
          </fieldset>
        </section>
        <div className="research-output">
          {running && (
            <p role="status">
              {kind === "comparison"
                ? "Đang cập nhật so sánh…"
                : "Đang tải dữ liệu phân tích…"}
            </p>
          )}
          {!loading &&
            !running &&
            companies.length > 0 &&
            !validCompanies &&
            (kind === "analysis" ? (
              <CompanyLibrary
                companies={companies}
                reports={sourceReports}
                onChoose={(ticker) => choose([ticker])}
              />
            ) : (
              <p role="status" className="analysis-empty">
                Đã chọn {selectedTickers.length}/{companyCount} doanh nghiệp.
                Chọn đủ doanh nghiệp để bắt đầu so sánh.
              </p>
            ))}
          {validCompanies && !loading && !running && !chosen.length && (
            <p role="status">
              Chưa có bản dữ liệu được chọn trong giai đoạn này. Kiểm tra khoảng
              năm hoặc lựa chọn phiên bản bên trên.
            </p>
          )}
          {!validPeriod && (
            <p role="alert">Năm bắt đầu phải nhỏ hơn hoặc bằng năm kết thúc.</p>
          )}
          {failure && (
            <div role="alert" className="error">
              {failure}
            </div>
          )}
          {result && (
            <>
              {/* Chế độ xem thử cần cảnh báo riêng; chế độ đã duyệt chỉ ghi trong dòng ngữ cảnh. */}
              {result.mode === "preview" && (
                <p className="analysis-preview" role="status">
                  XEM THỬ · Có thể chứa số chưa duyệt, chưa dùng làm kết quả đã
                  xác nhận.
                </p>
              )}
              <ResultToolbar
                kind={kind}
                result={result}
                view={detailView}
                onViewChange={setDetailView}
              />
              <p className="analysis-scroll-hint">
                Bảng nhiều cột có thể cuộn ngang. Cột tên chỉ tiêu được giữ bên
                trái.
              </p>
              {kind === "analysis" &&
              detailView === "cash_flow" &&
              result.cash_flow_analysis ? (
                <CashFlowAnalysis
                  data={result.cash_flow_analysis}
                  year={selectedYear!}
                  onYearChange={setTableYear}
                  onOpen={onOpen}
                />
              ) : kind === "analysis" &&
                detailView === "roe" &&
                result.roe_analysis ? (
                <RoeAnalysis
                  data={result.roe_analysis}
                  year={selectedYear!}
                  onYearChange={setTableYear}
                  onOpen={onOpen}
                />
              ) : kind === "comparison" &&
                detailView === "roe" &&
                result.roe_comparison ? (
                <RoeComparison
                  data={result.roe_comparison}
                  year={selectedYear!}
                  onYearChange={setTableYear}
                  onOpen={onOpen}
                />
              ) : (
                <>
                  {kind === "analysis" && (
                    <KeyFigures
                      result={result}
                      labels={labels}
                      onOpen={onOpen}
                    />
                  )}
                  <TrendSection
                    kind={kind}
                    result={result}
                    labels={labels}
                    metric={metric}
                    unit={unit}
                    onMetricChange={setMetric}
                    onOpen={onOpen}
                  />
                  {kind === "analysis" ? (
                    <YearTable result={result} labels={labels} />
                  ) : (
                    <ComparisonTable
                      result={result}
                      labels={labels}
                      year={selectedYear!}
                      onYearChange={setTableYear}
                    />
                  )}
                </>
              )}
              {detailView === "overview" && (
                <FormulaTrace
                  key={result.snapshot_id}
                  kind={kind}
                  result={result}
                  labels={labels}
                  onOpen={onOpen}
                />
              )}
              <AnalysisNote
                kind={kind}
                result={result}
                selection={
                  automaticRequest ? JSON.parse(automaticRequest) : null
                }
                note={note}
                noteSnapshot={noteSnapshot}
                onNoteChange={(text, snapshot) => {
                  setNote(text);
                  setNoteSnapshot(snapshot);
                }}
                onSaved={() => setSavedRefresh((n) => n + 1)}
              />
              <SavedAnalyses
                ticker={
                  kind === "analysis"
                    ? result.series[0].ticker
                    : result.baseline || result.series[0].ticker
                }
                refresh={savedRefresh}
              />
            </>
          )}
        </div>
      </div>
    </div>
  );
});
