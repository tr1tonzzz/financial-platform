import { lazy, Suspense, useCallback, useMemo, useRef, useState } from "react";
import { useEffect } from "react";
import { get, post } from "./api";
import { ApplicationShell } from "./modules/ApplicationShell";
import { CompanyWorkspace } from "./modules/CompanyWorkspace";
import { ModuleLink } from "./components/ModuleLink";
import { useWorkspaceRoute } from "./hooks/useWorkspaceRoute";
import {
  navigateWorkspace,
  workspaceRoutes,
  workspaceUrl,
} from "./workspaceRoutes";
import { LoginScreen } from "./components/LoginScreen";
import { useReportCatalog } from "./hooks/useReports";
import type { WorkspacePage, ReportSummary } from "./types";

// Từng module chỉ tải mã khi được mở; trạng thái vẫn được giữ khi chuyển link.
const DividendWorkspace = lazy(() =>
  import("./components/DividendWorkspace").then((module) => ({
    default: module.DividendWorkspace,
  })),
);
const AnalyticsWorkspace = lazy(() =>
  import("./components/AnalyticsWorkspace").then((module) => ({
    default: module.AnalyticsWorkspace,
  })),
);
const ReportsWorkspace = lazy(() =>
  import("./components/ReportsWorkspace").then((module) => ({
    default: module.ReportsWorkspace,
  })),
);
const WatchWorkspace = lazy(() =>
  import("./components/WatchWorkspace").then((module) => ({
    default: module.WatchWorkspace,
  })),
);

type AuthUser = { username: string; role: "operator" | "investor" };
type AuthSession = {
  configured: boolean;
  user: AuthUser | null;
  csrf_token: string | null;
};

export function App() {
  const route = useWorkspaceRoute();
  const page = route.page;
  const [auth, setAuth] = useState<AuthSession | null>(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [authError, setAuthError] = useState("");
  const [authAttempt, setAuthAttempt] = useState(0);
  const [logoutError, setLogoutError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    setAuthLoading(true);
    setAuthError("");
    get<AuthSession>("/auth/session", controller.signal)
      .then((session) => {
        if (controller.signal.aborted) return;
        setAuth(session);
      })
      .catch((error: Error) => {
        if (!controller.signal.aborted) setAuthError(error.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setAuthLoading(false);
      });
    return () => controller.abort();
  }, [authAttempt]);
  useEffect(() => {
    const requireLogin = () =>
      setAuth((current) =>
        current ? { ...current, user: null, csrf_token: null } : current,
      );
    window.addEventListener("fdp:unauthorized", requireLogin);
    return () => window.removeEventListener("fdp:unauthorized", requireLogin);
  }, []);
  const [visited, setVisited] = useState<WorkspacePage[]>([page]);
  useEffect(() => {
    setVisited((previous) =>
      previous.includes(page) ? previous : [...previous, page],
    );
  }, [page]);
  useEffect(() => {
    if (auth?.user?.role === "investor" && page === "manage") {
      navigateWorkspace(workspaceUrl("data"), true);
    }
  }, [auth?.user?.role, page]);
  const [dividendManageRequest, setDividendManageRequest] = useState(0);
  const [analysisRequest, setAnalysisRequest] = useState<{
    report: ReportSummary;
    request: number;
  } | null>(null);
  const request = useRef(0);
  const openedRun = useMemo(
    () =>
      route.runId ? { runId: route.runId, request: route.navigationId } : null,
    [route.runId, route.navigationId],
  );
  const catalog = useReportCatalog(Boolean(auth?.user));
  const routeReport = route.runId
    ? catalog.reports.find((report) => report.run_id === route.runId)
    : undefined;
  const contextCompany =
    routeReport?.ticker || route.company || route.companies[0] || "";
  useEffect(() => {
    const label = workspaceRoutes.find((item) => item.page === page)!.label;
    document.title = `${label}${contextCompany ? ` · ${contextCompany}` : ""} — Financial Data Platform`;
    if (routeReport && route.company !== routeReport.ticker) {
      navigateWorkspace(
        workspaceUrl("data", {
          runId: routeReport.run_id,
          company: routeReport.ticker,
        }),
        true,
      );
    }
  }, [page, contextCompany, routeReport, route.company]);
  const [dividendRevision, setDividendRevision] = useState(0);
  const [industryRevision, setIndustryRevision] = useState(0);
  const dividendChanged = useCallback(
    () => setDividendRevision((r) => r + 1),
    [],
  );
  const navigate = useCallback(
    (target: WorkspacePage) => {
      const next =
        target === "manage" && auth?.user?.role !== "operator"
          ? "data"
          : target;
      navigateWorkspace(
        workspaceUrl(next, { company: route.company || undefined }),
      );
    },
    [auth?.user?.role, route.company],
  );
  const openDividendManagement = useCallback(() => {
    if (auth?.user?.role !== "operator") {
      navigate("data");
      return;
    }
    setDividendManageRequest((r) => r + 1);
    navigate("manage");
  }, [auth?.user?.role, navigate]);
  const openSource = useCallback(
    (runId: number) => {
      navigateWorkspace(
        workspaceUrl("data", {
          runId,
          company: catalog.reports.find((report) => report.run_id === runId)
            ?.ticker,
        }),
      );
    },
    [catalog.reports],
  );
  const openAnalysis = useCallback(
    (report: ReportSummary) => {
      setAnalysisRequest({ report, request: ++request.current });
      navigateWorkspace(workspaceUrl("analysis", { company: report.ticker }));
    },
    [navigate],
  );
  const refreshReports = useCallback(
    () => catalog.setRevision((r) => r + 1),
    [catalog.setRevision],
  );
  if (authLoading) {
    return (
      <main className="auth-page" role="status">
        Đang kiểm tra phiên đăng nhập…
      </main>
    );
  }
  if (authError) {
    return (
      <main className="auth-page auth-recovery">
        <section className="auth-card" aria-labelledby="session-error-title">
          <h1 id="session-error-title">Chưa kết nối được hệ thống</h1>
          <p role="alert">{authError}</p>
          <p>Kiểm tra kết nối và thử lại để tiếp tục đăng nhập.</p>
          <button
            className="button primary"
            onClick={() => setAuthAttempt((attempt) => attempt + 1)}
          >
            Thử kết nối lại
          </button>
        </section>
      </main>
    );
  }
  if (!auth?.user) {
    return (
      <LoginScreen
        configured={auth?.configured ?? false}
        onLogin={(user) => {
          setAnalysisRequest(null);
          setLogoutError("");
          setAuth({ configured: true, user, csrf_token: null });
          setVisited([page]);
        }}
      />
    );
  }
  const logout = async () => {
    try {
      await post<{ ok: boolean }>("/auth/logout", {});
      setAuth({ configured: auth.configured, user: null, csrf_token: null });
      setAnalysisRequest(null);
      setVisited([page]);
    } catch (error) {
      setLogoutError((error as Error).message);
    }
  };
  return (
    <ApplicationShell
      page={page}
      company={contextCompany}
      user={auth.user}
      onLogout={logout}
    >
      <Suspense
        fallback={
          <p role="status" className="module-loading">
            Đang mở module…
          </p>
        }
      >
        {route.notFound ? (
          <section className="module-not-found">
            <h1>Không tìm thấy module</h1>
            <p>Đường dẫn không hợp lệ hoặc module chưa được hỗ trợ.</p>
            <ModuleLink href="/">Về danh mục doanh nghiệp</ModuleLink>
          </section>
        ) : (
          <>
            {visited.includes("home") && (
              <div hidden={page !== "home"}>
                <CompanyWorkspace
                  reports={catalog.reports}
                  loading={catalog.listLoading}
                  error={catalog.listError}
                  company={page === "home" ? route.company : ""}
                />
              </div>
            )}
            {logoutError && (
              <p role="alert">Chưa đăng xuất được: {logoutError}</p>
            )}
            {/* Mỗi workspace chỉ mount lần đầu truy cập. Đổi tab chỉ ẩn/hiện wrapper, giữ cả yêu cầu đang chạy và kết quả. */}
            {auth.user.role === "operator" && visited.includes("manage") && (
              <div hidden={page !== "manage"}>
                <ReportsWorkspace
                  dividendManageRequest={dividendManageRequest}
                  onDividendChanged={dividendChanged}
                  onIndustryChanged={() =>
                    setIndustryRevision((revision) => revision + 1)
                  }
                  page="manage"
                  catalog={catalog}
                  onNavigate={navigate}
                  onOpenData={openSource}
                />
              </div>
            )}
            {page === "data" &&
              route.runId &&
              catalog.listReady &&
              !catalog.listError &&
              !catalog.reports.some(
                (report) => report.run_id === route.runId,
              ) && (
                <section className="module-not-found">
                  <h1>Không tìm thấy bản báo cáo #{route.runId}</h1>
                  <p>Bản này không có trong danh mục được phép truy cập.</p>
                  <ModuleLink href="/reports">Về module Báo cáo</ModuleLink>
                </section>
              )}
            {visited.includes("data") &&
              !(
                page === "data" &&
                route.runId &&
                catalog.listReady &&
                !catalog.listError &&
                !catalog.reports.some((report) => report.run_id === route.runId)
              ) && (
                <div hidden={page !== "data"}>
                  <ReportsWorkspace
                    page="data"
                    canManage={auth.user.role === "operator"}
                    catalog={catalog}
                    onNavigate={navigate}
                    onOpenData={openSource}
                    onAnalyze={openAnalysis}
                    openedRun={openedRun}
                    routeCompany={page === "data" ? route.company : undefined}
                  />
                </div>
              )}
            {(["analysis", "comparison"] as const).map(
              (kind) =>
                visited.includes(kind) && (
                  <div key={kind} hidden={page !== kind}>
                    <AnalyticsWorkspace
                      kind={kind}
                      routeTickers={
                        page === kind
                          ? kind === "analysis"
                            ? route.company
                              ? [route.company]
                              : []
                            : route.companies
                          : undefined
                      }
                      onCompanyChange={(tickers) =>
                        navigateWorkspace(
                          workspaceUrl(
                            kind,
                            kind === "analysis"
                              ? { company: tickers[0] }
                              : { companies: tickers },
                          ),
                        )
                      }
                      industryRevision={industryRevision}
                      reports={catalog.reports}
                      loading={catalog.listLoading}
                      error={catalog.listError}
                      onOpen={openSource}
                      selectionRequest={
                        kind === "analysis" ? analysisRequest : null
                      }
                    />
                  </div>
                ),
            )}
            {visited.includes("dividend") && (
              <div hidden={page !== "dividend"}>
                <DividendWorkspace
                  routeCompany={page === "dividend" ? route.company : undefined}
                  onCompanyChange={(company) =>
                    navigateWorkspace(workspaceUrl("dividend", { company }))
                  }
                  onManage={openDividendManagement}
                  dataRevision={dividendRevision}
                  reports={catalog.reports}
                  loading={catalog.listLoading}
                  error={catalog.listError}
                  onOpen={openSource}
                />
              </div>
            )}
            {visited.includes("watch") && (
              <div hidden={page !== "watch"}>
                <WatchWorkspace
                  canManage={auth.user.role === "operator"}
                  reports={catalog.reports}
                  onOpen={openSource}
                  onAnalyze={openAnalysis}
                  onChanged={refreshReports}
                />
              </div>
            )}
          </>
        )}
      </Suspense>
    </ApplicationShell>
  );
}
