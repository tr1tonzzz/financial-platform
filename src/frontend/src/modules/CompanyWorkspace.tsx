import { useState } from "react";
import { Search } from "lucide-react";
import { ModuleLink } from "../components/ModuleLink";
import { navigateWorkspace, workspaceUrl } from "../workspaceRoutes";
import {
  analysisCoverage,
  reportCompanies,
  type YearCoverage,
} from "../reportSelection";
import { sourceName } from "../formatting";
import { date } from "../display";
import type { ReportSummary } from "../types";

const COVERAGE_LABELS: Record<YearCoverage["state"], string> = {
  approved: "Bộ bảng đã duyệt",
  core_only: "Đã duyệt 6 chỉ tiêu nền",
  preview_only: "Chưa duyệt · chỉ xem trước",
  unavailable: "Chưa có bảng SSC dùng được",
};

/** Việc còn thiếu để năm này dùng được trong phân tích đã duyệt. */
function coverageNote(row: YearCoverage): string {
  if (row.state === "approved")
    return "Dùng được số nền và dòng bảng; ô lệch kỳ vẫn bị chặn khi phân tích.";
  if (row.state === "core_only")
    return "Biên lợi nhuận, ROE và cầu nối CFO cần duyệt toàn bộ bảng.";
  if (row.state === "preview_only")
    return "Cần người vận hành đối chiếu và duyệt.";
  return row.awaiting
    ? `Bản RDP #${row.awaiting.run_id} cần người vận hành đối chiếu với PDF công bố rồi duyệt.`
    : "PDF chỉ dùng để đối chiếu nguồn; cần thu bảng SSC.";
}

export function CompanyWorkspace({
  reports,
  loading,
  error,
  company,
}: {
  reports: ReportSummary[];
  loading: boolean;
  error: string;
  company: string;
}) {
  const [query, setQuery] = useState("");
  const companies = reportCompanies(reports);
  const chosen = company
    ? companies.find((item) => item.ticker === company)
    : companies[0];
  const matches = companies.filter((item) =>
    `${item.ticker} ${item.name}`
      .toLocaleLowerCase("vi")
      .includes(query.toLocaleLowerCase("vi")),
  );
  const versions = chosen
    ? reports.filter((report) => report.ticker === chosen.ticker)
    : [];
  const coverage = chosen ? analysisCoverage(reports, chosen.ticker) : [];
  return (
    <section className="company-workspace">
      <header className="company-page-heading">
        <div>
          <h1>Doanh nghiệp</h1>
          <p>Chọn công ty, đọc báo cáo và đi sâu vào số liệu.</p>
        </div>
        <span>{companies.length} doanh nghiệp trong kho</span>
      </header>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {loading && <p role="status">Đang tải danh mục doanh nghiệp…</p>}
      <div className="company-browser">
        <aside className="company-directory" aria-label="Danh mục doanh nghiệp">
          <label className="company-mobile-picker">
            Doanh nghiệp
            <select
              value={chosen?.ticker || ""}
              onChange={(event) =>
                navigateWorkspace(
                  workspaceUrl("home", { company: event.target.value }),
                )
              }
              aria-label="Chọn doanh nghiệp"
            >
              <option value="" disabled>
                Chọn doanh nghiệp
              </option>
              {companies.map((item) => (
                <option key={item.ticker} value={item.ticker}>
                  {item.ticker} · {item.name}
                </option>
              ))}
            </select>
          </label>
          <label className="company-search">
            <Search size={18} aria-hidden="true" />
            <input
              aria-label="Tìm doanh nghiệp"
              placeholder="Mã hoặc tên doanh nghiệp…"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
          </label>
          <div className="company-list">
            {matches.map((item) => (
              <ModuleLink
                key={item.ticker}
                className="company-list-item"
                href={workspaceUrl("home", { company: item.ticker })}
                aria-current={
                  chosen?.ticker === item.ticker ? "true" : undefined
                }
              >
                <span>
                  <strong>{item.ticker}</strong>
                  <small>{item.name}</small>
                </span>
              </ModuleLink>
            ))}
          </div>
          {!loading && !matches.length && (
            <p className="company-no-results">
              Không có doanh nghiệp khớp tìm kiếm.
            </p>
          )}
        </aside>
        {chosen ? (
          <div className="company-detail">
            <header className="company-identity subject-heading">
              <h2>
                <span className="subject-ticker">{chosen.ticker}</span>
                <span className="subject-name">{chosen.name}</span>
              </h2>
            </header>
            <div className="company-coverage">
              <div>
                <span>Kỳ có dữ liệu</span>
                <strong>{coverage.map((row) => row.year).join(" / ")}</strong>
              </div>
              <div>
                <span>Bản báo cáo đã thu</span>
                <strong>{versions.length} bản</strong>
              </div>
              <div>
                <span>Cập nhật trong kho</span>
                <strong>
                  {date(
                    versions.reduce(
                      (latest, report) =>
                        report.created_at > latest ? report.created_at : latest,
                      "",
                    ),
                  )}
                </strong>
              </div>
            </div>
            <nav
              className="company-tools"
              aria-label={`Làm việc với ${chosen.ticker}`}
            >
              <ModuleLink
                href={workspaceUrl("data", { company: chosen.ticker })}
              >
                Đọc báo cáo
              </ModuleLink>
              <ModuleLink
                href={workspaceUrl("analysis", { company: chosen.ticker })}
              >
                Phân tích tài chính
              </ModuleLink>
              <ModuleLink
                href={workspaceUrl("comparison", {
                  companies: [chosen.ticker],
                })}
              >
                So sánh
              </ModuleLink>
              <ModuleLink
                href={workspaceUrl("dividend", { company: chosen.ticker })}
              >
                Cổ tức
              </ModuleLink>
            </nav>
            <section className="company-report-list">
              <div className="company-section-heading">
                <div>
                  <h3>Dữ liệu dùng cho phân tích</h3>
                  <p>
                    Mỗi năm dùng bản nào và đã đủ duyệt để phân tích chưa. Bản
                    mới chưa duyệt vẫn được giữ để đối chiếu, không tự thay số
                    đã duyệt.
                  </p>
                </div>
              </div>
              <div
                className="company-report-scroll"
                role="region"
                aria-label="Dữ liệu phân tích theo năm"
                tabIndex={0}
              >
                <table>
                  <thead>
                    <tr>
                      <th>Kỳ báo cáo</th>
                      <th>Bản dùng cho phân tích</th>
                      <th>Mức dùng được</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {coverage.map((row) => {
                      const target = row.analysis ?? row.awaiting ?? row.latest;
                      return (
                        <tr key={row.year}>
                          <th>{row.year}</th>
                          <td>
                            {row.analysis ? (
                              <>
                                {sourceName(row.analysis.pipeline)}
                                <small>Bản #{row.analysis.run_id}</small>
                              </>
                            ) : (
                              "Chưa có"
                            )}
                          </td>
                          <td>
                            <span
                              className={`report-state ${row.state === "approved" ? "approved" : "pending"}`}
                            >
                              {COVERAGE_LABELS[row.state]}
                            </span>
                            <small>{coverageNote(row)}</small>
                          </td>
                          <td>
                            <ModuleLink
                              href={workspaceUrl("data", {
                                runId: target.run_id,
                                company: chosen.ticker,
                              })}
                              aria-label={`Mở báo cáo ${chosen.ticker} ${row.year} bản ${target.run_id}`}
                            >
                              Mở báo cáo{" "}
                            </ModuleLink>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </section>
          </div>
        ) : (
          !loading && (
            <div className="company-detail company-missing">
              <h2>
                {company
                  ? `Chưa có ${company} trong kho dữ liệu`
                  : "Chưa có báo cáo trong kho"}
              </h2>
              <p>
                {company
                  ? "Chọn một doanh nghiệp trong danh mục để tiếp tục."
                  : "Người vận hành có thể thu thập báo cáo tại module Vận hành dữ liệu."}
              </p>
              <ModuleLink href="/">Về danh mục doanh nghiệp</ModuleLink>
            </div>
          )
        )}
      </div>
    </section>
  );
}
