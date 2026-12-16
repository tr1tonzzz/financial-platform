import type { WorkspacePage } from "./types";

export const workspaceRoutes: {
  page: WorkspacePage;
  path: string;
  label: string;
}[] = [
  { page: "home", path: "/", label: "Doanh nghiệp" },
  { page: "data", path: "/reports", label: "Báo cáo" },
  { page: "analysis", path: "/analysis", label: "Phân tích" },
  { page: "comparison", path: "/comparison", label: "So sánh" },
  { page: "dividend", path: "/dividends", label: "Cổ tức" },
  { page: "watch", path: "/watchlist", label: "Theo dõi" },
  { page: "manage", path: "/operations", label: "Vận hành dữ liệu" },
];

type WorkspaceRoute = {
  page: WorkspacePage;
  company: string;
  companies: string[];
  runId: number | null;
  notFound: boolean;
};

const tickerPattern = /^[A-Z0-9][A-Z0-9._-]{0,19}$/;

/** URL là trạng thái điều hướng, không tự chọn một công ty/kỳ thay cho link sai. */
export function parseWorkspaceRoute(href: string): WorkspaceRoute {
  const url = new URL(href, "http://workspace.local");
  const path = url.pathname.replace(/\/+$/, "") || "/";
  const report = /^\/reports\/([1-9][0-9]*)$/.exec(path);
  const runId = report ? Number(report[1]) : null;
  const match = workspaceRoutes.find(
    (item) => item.path === (report ? "/reports" : path),
  );
  const company = (url.searchParams.get("company") || "").toUpperCase();
  const companies = (url.searchParams.get("companies") || "")
    .toUpperCase()
    .split(",")
    .filter(Boolean);
  const invalid = Boolean(
    (company && !tickerPattern.test(company)) ||
    companies.length > 5 ||
    companies.some((ticker) => !tickerPattern.test(ticker)) ||
    (runId !== null && !Number.isSafeInteger(runId)),
  );
  return {
    page: match?.page ?? "home",
    company,
    companies: [...new Set(companies)],
    runId,
    notFound: !match || invalid,
  };
}

export function workspaceUrl(
  page: WorkspacePage,
  options: { company?: string; companies?: string[]; runId?: number } = {},
) {
  const base = workspaceRoutes.find((item) => item.page === page)!.path;
  const path =
    page === "data" && options.runId ? `${base}/${options.runId}` : base;
  const params = new URLSearchParams();
  if (options.company) params.set("company", options.company);
  if (options.companies?.length)
    params.set("companies", options.companies.join(","));
  return path + (params.size ? `?${params}` : "");
}

export function navigateWorkspace(href: string, replace = false) {
  const target = new URL(href, window.location.origin);
  if (target.origin !== window.location.origin) return;
  const next = target.pathname + target.search;
  if (next === window.location.pathname + window.location.search) return;
  window.history[replace ? "replaceState" : "pushState"](null, "", next);
  window.dispatchEvent(new Event("workspace:navigate"));
}
