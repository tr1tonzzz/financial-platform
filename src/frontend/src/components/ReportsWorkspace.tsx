import { memo, useCallback, useEffect, useRef, useState } from "react";
import { RefreshCw } from "lucide-react";
import { get } from "../api";
import { DeleteRunDialog } from "./DeleteRunDialog";
import { useReports } from "../hooks/useReports";
import type { ReportCatalog } from "../hooks/useReports";
import { reportForFilters } from "../reportSelection";
import { EvidenceDrawer } from "./EvidenceDrawer";
import type {
  EvidenceSelection,
  ReportSummary,
  ReviewFocus,
  DataIssue,
  ReviewTarget,
} from "../types";
import { DocumentCatalog } from "./DocumentCatalog";
import {
  buildDocumentRows,
  filterDocumentRows,
  dividendScopeKey,
  type DocumentKind,
  type DocumentRow,
  type DividendCollectionSummary,
} from "../documentCatalog";
import { DividendManagement } from "./DividendManagement";
import { PipelineControls } from "./PipelineControls";
import { ReportReviewForm } from "./ReportReviewForm";
import { DataIssues } from "./DataIssues";
import { IndustryCatalog } from "./IndustryCatalog";
import { ManageTabs, type ManageTab } from "./reports/ManageTabs";
import { DocumentFilters } from "./reports/DocumentFilters";
import { ReviewSelector } from "./reports/ReviewSelector";
import { DataSelection } from "./reports/DataSelection";
import { PendingIssueNotice } from "./reports/PendingIssueNotice";
import { EmptyDataset } from "./reports/EmptyDataset";
import { DatasetHeading } from "./reports/DatasetHeading";
import { DataToolbar, type ValueMode } from "./reports/DataToolbar";
import { DatasetChecks } from "./reports/DatasetChecks";
import { SourceDetails } from "./reports/SourceDetails";
import { FinancialPanel, type DisplayUnit } from "./reports/FinancialPanel";

/**
 * Hai trang dùng chung một bộ dữ liệu: Quản lý dữ liệu (thu thập, đối chiếu, duyệt) và
 * Khai thác dữ liệu (đọc số, truy xuất nguồn, xuất CSV). Component này giữ trạng thái chọn
 * bản và điều phối; phần giao diện nằm trong thư mục reports/.
 */
export const ReportsWorkspace = memo(function ReportsWorkspace({
  page,
  catalog,
  onNavigate,
  onOpenData,
  onAnalyze,
  openedRun,
  routeCompany,
  onDividendChanged,
  onIndustryChanged,
  dividendManageRequest,
  canManage = false,
}: {
  page: "manage" | "data";
  canManage?: boolean;
  catalog: ReportCatalog;
  onNavigate: (page: "manage" | "data") => void;
  onOpenData: (runId: number) => void;
  onAnalyze?: (report: ReportSummary) => void;
  dividendManageRequest?: number;
  onDividendChanged?: () => void;
  onIndustryChanged?: () => void;
  openedRun?: { runId: number; request: number } | null;
  routeCompany?: string;
}) {
  const consumedRequest = useRef<number | null>(null);
  const [manageTab, setManageTab] = useState<ManageTab>("reports");
  const [selectedKind, setSelectedKind] = useState<DocumentKind>("financial");
  const [issueFocus, setIssueFocus] = useState<
    (ReviewFocus & { runId: number }) | null
  >(null);
  const [pendingReview, setPendingReview] = useState(false);
  const [pendingIssue, setPendingIssue] = useState<{
    issue: DataIssue;
    target: ReviewTarget;
  } | null>(null);
  const [typeFilter, setTypeFilter] = useState<DocumentKind | "">("");
  const [statusFilter, setStatusFilter] = useState("");
  const [collections, setCollections] = useState<DividendCollectionSummary[]>(
    [],
  );
  const [dividendLoading, setDividendLoading] = useState(false);
  const [dividendError, setDividendError] = useState("");
  const [openedCollectionId, setOpenedCollectionId] = useState<number | null>(
    null,
  );
  useEffect(() => {
    if (dividendManageRequest) {
      setSelectedKind("dividend");
      setTypeFilter("dividend");
      setTicker("");
      setYear("");
      setQuery("");
      setStatusFilter("");
      setManageTab("review");
    }
  }, [dividendManageRequest]);
  const {
    reports,
    listLoading,
    listError,
    revision,
    setRevision,
    selected,
    setSelected,
    report,
    loading,
    error,
  } = useReports(catalog, openedRun?.runId);
  useEffect(() => {
    setProof(null);
  }, [selected, revision]);
  const [ticker, setTicker] = useState(routeCompany || "");
  useEffect(() => {
    if (routeCompany !== undefined) setTicker(routeCompany);
  }, [routeCompany]);
  const [year, setYear] = useState("");
  const [query, setQuery] = useState("");
  const [tab, setTab] = useState("core");
  const [readingMode, setReadingMode] = useState(false);
  const [unit, setUnit] = useState<DisplayUnit>("VND");
  const [valueMode, setValueMode] = useState<ValueMode>("extracted");
  const [proof, setProof] = useState<EvidenceSelection | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<ReportSummary | null>(null);
  const closeProof = useCallback(() => setProof(null), []);
  const filtered = reports.filter(
    (r) =>
      (!ticker || ticker === r.ticker) &&
      (!year || year === String(r.fiscal_year)) &&
      `${r.ticker} ${r.company_name || ""}`
        .toLowerCase()
        .includes(query.toLowerCase()),
  );
  function changeFilter(nextTicker: string, nextYear: string) {
    setTicker(nextTicker);
    setYear(nextYear);
    setSelected((previous) =>
      reportForFilters(reports, previous, nextTicker, nextYear),
    );
  }
  useEffect(() => {
    if (page !== "data" || listLoading) return;
    // Giữ đúng bản người dùng chọn; chỉ đổi khi bản đó không còn thuộc bộ lọc.
    setSelected((previous) =>
      reportForFilters(reports, previous, ticker, year),
    );
  }, [page, reports, listLoading, ticker, year, selected]);
  useEffect(() => {
    if (
      page !== "data" ||
      !openedRun ||
      consumedRequest.current === openedRun.request ||
      listLoading
    )
      return;
    const chosen = reports.find((r) => r.run_id === openedRun.runId);
    if (!chosen) return;
    consumedRequest.current = openedRun.request;
    setTicker(chosen.ticker);
    setYear(String(chosen.fiscal_year));
    setSelected(chosen.run_id);
  }, [page, openedRun, reports, listLoading]);
  useEffect(() => {
    if (page !== "manage") return;
    const active = new AbortController();
    setDividendLoading(true);
    setDividendError("");
    get<{ collections: DividendCollectionSummary[] }>(
      "/dividend-collections",
      active.signal,
    )
      .then((r) => {
        if (!active.signal.aborted) setCollections(r.collections);
      })
      .catch((e) => {
        if (!active.signal.aborted) setDividendError(e.message);
      })
      .finally(() => {
        if (!active.signal.aborted) setDividendLoading(false);
      });
    return () => active.abort();
  }, [page, revision]);
  const documentRows = buildDocumentRows(reports, collections);
  const visibleRows =
    page === "manage" && (manageTab === "review" || manageTab === "issues")
      ? documentRows
      : filterDocumentRows(documentRows, {
          ticker,
          year,
          kind: typeFilter,
          status: statusFilter,
          query,
        });
  const activeCollection = collections.find((c) => c.id === openedCollectionId);
  const selectedKey =
    selectedKind === "financial"
      ? `financial:${selected}`
      : activeCollection
        ? dividendScopeKey(activeCollection)
        : "";
  const visibleKeys = visibleRows.map((r) => r.key).join("|");
  function chooseDocument(row: DocumentRow) {
    setSelectedKind(row.kind);
    setProof(null);
    if (row.report) setSelected(row.report.run_id);
    else if (row.collection) setOpenedCollectionId(row.collection.id);
  }
  useEffect(() => {
    if (
      page !== "manage" ||
      manageTab === "collect" ||
      manageTab === "issues" ||
      listLoading ||
      dividendLoading ||
      !visibleRows.length
    )
      return;
    // Giữ lựa chọn đang xem, kể cả phiên bản cũ thuộc cùng báo cáo; lọc loại không đổi workspace.
    if (!visibleRows.some((r) => r.key === selectedKey))
      chooseDocument(visibleRows[0]);
  }, [page, manageTab, visibleKeys, selectedKey, listLoading, dividendLoading]);
  const showFinancialDetails =
    page === "data" ||
    (manageTab !== "collect" &&
      manageTab !== "industry" &&
      (manageTab !== "issues" || issueFocus?.runId === selected) &&
      selectedKind === "financial" &&
      visibleRows.some((r) => r.key === selectedKey));
  const currentTable = report?.statements.find((s) => s.key === tab);
  useEffect(() => {
    if (!report || report.run_id !== selected || tab === "core") return;
    // Giữ bảng đang đọc khi đổi bản; chỉ trở về chỉ tiêu nền nếu bảng không tồn tại hoặc chưa được duyệt.
    if (
      !currentTable ||
      (page === "data" && valueMode === "approved" && !report.dataset_approved)
    )
      setTab("core");
  }, [report, selected, tab, currentTable, page, valueMode]);
  const dataYears = [
    ...new Set([
      ...reports
        .filter((r) => !ticker || r.ticker === ticker)
        .map((r) => r.fiscal_year),
      ...(year ? [Number(year)] : []),
    ]),
  ].sort((a, b) => b - a);
  const busy = listLoading || loading;
  const available =
    !busy && !listError && !error && report && report.run_id === selected;
  function openIssue(issue: DataIssue, target: ReviewTarget) {
    if (!issue.run_id) return;
    if (pendingReview && selected !== issue.run_id) {
      setPendingIssue({ issue, target });
      return;
    }
    setProof(null);
    setSelectedKind("financial");
    setSelected(issue.run_id);
    setIssueFocus({ runId: issue.run_id, target, request: Date.now() });
  }
  function selectManageTab(key: ManageTab) {
    if (key !== manageTab && pendingReview) {
      if (!window.confirm("Bỏ thay đổi chưa lưu và chuyển tab?")) return;
      setPendingReview(false);
    }
    setManageTab(key);
    setProof(null);
    setTab("core");
  }
  function discardPendingIssue() {
    if (!pendingIssue) return;
    const next = pendingIssue;
    setPendingIssue(null);
    setPendingReview(false);
    setIssueFocus(null);
    setSelectedKind("financial");
    setSelected(next.issue.run_id);
    setIssueFocus({
      runId: next.issue.run_id!,
      target: next.target,
      request: Date.now(),
    });
  }
  function resetDocumentFilters() {
    setTicker("");
    setYear("");
    setQuery("");
    setStatusFilter("");
    setTypeFilter("");
  }
  const refresh = () => setRevision((v) => v + 1);
  // Tab duyệt/lỗi đã có biểu mẫu riêng nên không lặp trạng thái và thao tác của bản dữ liệu.
  const showDatasetStatus = page === "data" || manageTab === "reports";
  const approvedOnly = page === "data" && valueMode === "approved";
  return (
    <>
      <div
        className={`content ${page === "data" ? `data-workspace${readingMode && available ? " reading-mode" : ""}` : ""}`}
      >
        <div className="page-heading">
          <div>
            <h1>
              {page === "manage"
                ? "Quản lý dữ liệu"
                : "Khai thác dữ liệu tài chính"}
            </h1>
            <p>
              {page === "manage"
                ? "Thu thập, đối chiếu và duyệt báo cáo tài chính, quyền và cổ tức trước khi khai thác."
                : "Đọc số liệu, truy xuất chứng từ nguồn và xuất bộ dữ liệu đã chọn."}
            </p>
          </div>
          <button className="button" disabled={busy} onClick={refresh}>
            <RefreshCw size={16} className={busy ? "spin" : ""} />
            Làm mới
          </button>
        </div>
        {listError ? (
          <div role="alert" className="error">
            {listError}
            <button onClick={refresh}>Thử lại</button>
          </div>
        ) : null}
        {page === "manage" && (
          <ManageTabs active={manageTab} onSelect={selectManageTab} />
        )}
        {page === "manage" && manageTab === "industry" && (
          <IndustryCatalog
            onSaved={onIndustryChanged}
            onPendingChange={setPendingReview}
          />
        )}
        {page === "manage" && manageTab === "issues" && (
          <>
            <DataIssues
              revision={revision}
              onChanged={(job) => {
                refresh();
                if (job.result?.dividend_collection_id) onDividendChanged?.();
              }}
              onReview={openIssue}
            />
            {pendingIssue && (
              <PendingIssueNotice
                onContinue={() => setPendingIssue(null)}
                onDiscard={discardPendingIssue}
              />
            )}
          </>
        )}
        {page === "manage" && manageTab === "reports" && (
          <DocumentFilters
            rows={documentRows}
            ticker={ticker}
            year={year}
            kind={typeFilter}
            status={statusFilter}
            query={query}
            dividendError={dividendError}
            onTicker={setTicker}
            onYear={setYear}
            onKind={setTypeFilter}
            onStatus={setStatusFilter}
            onQuery={setQuery}
          />
        )}
        {page === "manage" && manageTab === "review" && (
          <ReviewSelector
            rows={documentRows}
            selectedKey={selectedKey}
            loading={listLoading || dividendLoading}
            dividendError={dividendError}
            onChoose={chooseDocument}
          />
        )}
        {page === "data" && (
          <DataSelection
            reports={reports}
            matching={filtered}
            ticker={ticker}
            year={year}
            years={dataYears}
            selected={selected}
            loading={listLoading}
            hasResult={Boolean(available)}
            onFilter={changeFilter}
            onOpenData={onOpenData}
          />
        )}
        {page === "manage" && (
          <div hidden={manageTab !== "collect"}>
            <PipelineControls
              onReviewDividend={(id) => {
                setSelectedKind("dividend");
                setOpenedCollectionId(id);
                setManageTab("review");
              }}
              onReviewReport={(id) => {
                setSelectedKind("financial");
                setSelected(id);
                setManageTab("review");
              }}
              onFinished={(job) => {
                resetDocumentFilters();
                if (job.result?.dividend_collection_id) {
                  setSelectedKind("dividend");
                  setOpenedCollectionId(
                    job.result?.dividend_collection_id ?? null,
                  );
                  onDividendChanged?.();
                } else if (job.result?.database_run_id) {
                  setSelectedKind("financial");
                  setSelected(job.result.database_run_id);
                }
                refresh();
              }}
            />
          </div>
        )}
        {page === "data" && listLoading && (
          <p role="status">Đang cập nhật danh mục dữ liệu…</p>
        )}
        {page === "manage" && manageTab === "reports" && (
          <DocumentCatalog
            rows={visibleRows}
            selectedKey={selectedKey}
            loading={listLoading || dividendLoading}
            onSelect={chooseDocument}
            onReview={(row) => {
              chooseDocument(row);
              setManageTab("review");
              setTab("core");
            }}
            onDelete={setDeleteTarget}
          />
        )}
        {page === "manage" &&
          selectedKind === "dividend" &&
          openedCollectionId &&
          manageTab !== "collect" &&
          manageTab !== "issues" &&
          manageTab !== "industry" &&
          visibleRows.some((r) => r.key === selectedKey) && (
            <DividendManagement
              collectionId={openedCollectionId}
              view={manageTab === "review" ? "review" : "reports"}
              versions={collections.filter(
                (c) =>
                  activeCollection &&
                  dividendScopeKey(c) === dividendScopeKey(activeCollection),
              )}
              onVersionSelected={setOpenedCollectionId}
              onReviewRequested={() => setManageTab("review")}
              onChanged={() => {
                onDividendChanged?.();
                refresh();
              }}
              revision={revision}
            />
          )}
        {showFinancialDetails && loading && (
          <div role="status" className="panel empty">
            Đang tải bản dữ liệu đã chọn…
          </div>
        )}
        {showFinancialDetails && error && (
          <div className="error" role="alert">
            {error}
            <button onClick={refresh}>Thử lại</button>
          </div>
        )}
        {showFinancialDetails && !busy && !listError && !error && !report && (
          <EmptyDataset
            hasReports={reports.length > 0}
            showAction={reports.length > 0 || canManage || page === "manage"}
            onClearFilters={() => changeFilter("", "")}
            onManage={() => onNavigate("manage")}
          />
        )}
        {available && showFinancialDetails && (
          <>
            <DatasetHeading
              report={report}
              page={page}
              showStatus={showDatasetStatus}
              approvedOnly={approvedOnly}
              onOpenData={onOpenData}
              onAnalyze={onAnalyze}
            />
            {page === "manage" &&
              (manageTab === "review" || manageTab === "issues") && (
                <ReportReviewForm
                  key={`${manageTab}:${report.run_id}`}
                  report={report}
                  focus={
                    manageTab === "issues" &&
                    issueFocus?.runId === report.run_id
                      ? issueFocus
                      : undefined
                  }
                  onPendingChange={setPendingReview}
                  onSaved={() => {
                    if (manageTab === "issues") {
                      setIssueFocus(null);
                      setPendingIssue(null);
                    }
                    refresh();
                  }}
                />
              )}
            {page === "data" && (
              <DataToolbar
                report={report}
                readingMode={readingMode}
                onReadingModeChange={setReadingMode}
                valueMode={valueMode}
                onValueModeChange={(mode) => {
                  setValueMode(mode);
                  // Bảng nguồn chưa duyệt không có ở chế độ chỉ số đã duyệt.
                  if (mode === "approved" && !report.dataset_approved)
                    setTab("core");
                }}
                tab={tab}
                onTabChange={setTab}
              />
            )}
            <DatasetChecks
              key={`checks-${report.run_id}`}
              report={report}
              open={page === "manage"}
              showReviewSummary={showDatasetStatus}
            />
            {page === "manage" &&
              selectedKind === "financial" &&
              manageTab === "reports" && (
                <SourceDetails report={report} onOpenData={onOpenData} />
              )}
            {(page === "data" || manageTab === "review") && (
              <FinancialPanel
                report={report}
                tab={tab}
                table={currentTable}
                unit={unit}
                onUnitChange={setUnit}
                reviewing={page === "manage" && manageTab === "review"}
                metricsApprovedOnly={approvedOnly}
                tableApprovedOnly={valueMode === "approved"}
                onSelect={setProof}
                onSaved={refresh}
              />
            )}
          </>
        )}
      </div>
      {deleteTarget && (
        <DeleteRunDialog
          key={deleteTarget.run_id}
          run={deleteTarget}
          onClose={() => setDeleteTarget(null)}
          onDeleted={(runId) => {
            setDeleteTarget(null);
            setProof(null);
            setSelected((previous) => (previous === runId ? null : previous));
            refresh();
          }}
        />
      )}
      {proof && report && (
        <EvidenceDrawer
          proof={proof}
          report={report}
          canReview={page === "manage"}
          approvedOnly={approvedOnly}
          onClose={closeProof}
          onSaved={refresh}
        />
      )}
    </>
  );
});
