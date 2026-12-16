import { ExternalLink } from "lucide-react";
import { apiUrl } from "../../api";
import { date } from "../../display";
import { safeLink, sourceName } from "../../formatting";
import type { Report } from "../../types";

/** Thông tin nguồn, liên kết chứng từ và độ đầy đủ chỉ tiêu nền của một BCTC ở tab Báo cáo. */
export function SourceDetails({
  report,
  onOpenData,
}: {
  report: Report;
  onOpenData: (runId: number) => void;
}) {
  const counts = report.counts;
  const coverage =
    counts.total > 0 ? Math.min(100, (counts.present / counts.total) * 100) : 0;
  const disclosureUrl = safeLink(report.source.disclosure_url);
  return (
    <div className="details-grid">
      <section className="panel">
        <h2>Thông tin nguồn & phiên bản</h2>
        <dl>
          <dt>Ngày công bố</dt>
          <dd>{date(report.published_at)}</dd>
          <dt>Ngày thu thập</dt>
          <dd>{date(report.retrieved_at)}</dd>
          <dt>Phương pháp đọc</dt>
          <dd>{sourceName(report.pipeline)}</dd>
          <dt>SHA-256 nguồn</dt>
          <dd className="hash">{report.sha256}</dd>
        </dl>
        <a
          className="text-button"
          href={apiUrl(`/reports/${report.run_id}/source`)}
          target="_blank"
          rel="noreferrer"
        >
          Truy xuất bản nguồn đã lưu <ExternalLink size={14} />
        </a>
        {disclosureUrl && (
          <a
            className="text-button attachment-link"
            href={disclosureUrl}
            target="_blank"
            rel="noreferrer"
          >
            Mở công bố và PDF trên SSC <ExternalLink size={14} />
          </a>
        )}
        {/* Bản RDP mở PDF qua trang công bố SSC ở trên; bản cũ có PDF đính kèm đã lưu trong kho. */}
        {!report.pipeline.startsWith("rdp_") && report.has_attachment && (
          <a
            className="text-button attachment-link"
            href={apiUrl(`/reports/${report.run_id}/source?attachment=true`)}
            target="_blank"
            rel="noreferrer"
          >
            PDF đính kèm <ExternalLink size={14} />
          </a>
        )}
      </section>
      <section className="panel">
        <h2>Tình trạng chỉ tiêu nền</h2>
        <div className="coverage">
          <strong>
            {counts.present}
            <span>/{counts.total}</span>
          </strong>
          <div>
            <p>Có giá trị chuẩn hóa</p>
            <small>
              {counts.approved} đã duyệt · {counts.pending} chờ duyệt ·{" "}
              {counts.missing} thiếu / chưa rõ
            </small>
          </div>
        </div>
        <div className="progress-track">
          <div style={{ width: `${coverage}%` }} />
        </div>
        <p className="support-text">
          Độ đầy đủ phản ánh số đã trích. Không thay thế đối chiếu số liệu hoặc
          xác nhận chất lượng OCR.
        </p>
        <button
          className="text-button"
          onClick={() => onOpenData(report.run_id)}
        >
          Đọc các bảng tài chính{" "}
        </button>
      </section>
    </div>
  );
}
