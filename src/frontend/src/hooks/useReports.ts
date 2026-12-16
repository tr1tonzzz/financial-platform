import { useEffect, useMemo, useState } from "react";
import { get } from "../api";
import type { Report, ReportSummary } from "../types";

export function useReportCatalog(enabled = true) {
  const [reports, setReports] = useState<ReportSummary[]>([]);
  const [listLoading, setListLoading] = useState(enabled);
  const [listReady, setListReady] = useState(false);
  const [listError, setListError] = useState("");
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    if (!enabled) {
      // Không giữ danh mục của phiên cũ trong lúc đăng xuất hoặc đổi tài khoản.
      setReports([]);
      setListError("");
      setListLoading(false);
      setListReady(false);
      return;
    }
    const controller = new AbortController();
    setListLoading(true);
    setListError("");
    get<{ reports: ReportSummary[] }>("/reports", controller.signal)
      .then((result) => {
        if (!controller.signal.aborted) setReports(result.reports);
      })
      .catch((e) => {
        if (e.name !== "AbortError") {
          setListError(e.message);
          setReports([]);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setListLoading(false);
          setListReady(true);
        }
      });
    return () => controller.abort();
  }, [enabled, revision]);
  // Danh mục và callback ổn định khi chỉ đổi tab; các workspace memo hóa không cần render lại.
  return useMemo(
    () => ({
      reports,
      listLoading,
      listReady,
      listError,
      revision,
      setRevision,
    }),
    [reports, listLoading, listReady, listError, revision],
  );
}
export type ReportCatalog = ReturnType<typeof useReportCatalog>;

/** Mỗi workspace giữ lựa chọn và bản đang xem riêng; không tải lại chỉ vì đổi tab. */
export function useReports(provided?: ReportCatalog, initialRunId?: number) {
  const own = useReportCatalog(!provided);
  const catalog = provided || own;
  const { reports, revision } = catalog;
  const [selected, setSelected] = useState<number | null>(initialRunId ?? null);
  const [report, setReport] = useState<Report | null>(null);
  const [loading, setLoading] = useState(Boolean(initialRunId));
  const [error, setError] = useState("");
  useEffect(() => {
    if (!catalog.listReady) return;
    setSelected((previous) =>
      reports.some((r) => r.run_id === previous)
        ? previous
        : (reports[0]?.run_id ?? null),
    );
  }, [reports, catalog.listReady]);
  useEffect(() => {
    const controller = new AbortController();
    setReport(null);
    setError("");
    if (selected === null) {
      setLoading(false);
      return () => controller.abort();
    }
    setLoading(true);
    get<Report>(`/reports/${selected}`, controller.signal)
      .then((result) => {
        if (!controller.signal.aborted) setReport(result);
      })
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [selected, revision]);
  return { ...catalog, selected, setSelected, report, loading, error };
}
