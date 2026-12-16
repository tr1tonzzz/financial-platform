import { apiUrl } from "../api";
import type { DividendDisclosures } from "../dividends";

export function DividendDocuments({
  documents,
  collectionId,
}: {
  documents?: DividendDisclosures | null;
  collectionId: number;
}) {
  if (!documents) return null;
  if (documents.status === "not_requested")
    return (
      <p className="support-text">
        Nguồn cổ tức: VSDC. BCTC dùng chung từ kho SSC; không thu thêm nghị
        quyết hoặc báo cáo thường niên trong lần thu này. Các đợt đã công bố vẫn
        được phân tích theo dữ liệu hiện có.
      </p>
    );
  return (
    <section className="analysis-section">
      <h3>Chứng từ bổ sung xác nhận cổ tức cả năm</h3>
      <p>
        {documents.documents.length} chứng từ trong bộ dữ liệu này, dùng để đối
        chiếu tổng cổ tức năm hoặc quyết định không trả tiền mặt. Đây là chứng
        từ bổ sung cho thông báo VSDC, không phải các đợt trả cổ tức hay BCTC
        cần duyệt thêm. Ngày họp và ngày công bố không thay năm lợi nhuận.
      </p>
      {documents.status === "not_needed" && (
        <p>
          Thông báo VSDC đã có điều khoản tổng năm khớp các đợt đã thu; không
          thu thêm công bố SSC. Các số liệu vẫn chờ duyệt theo bộ nguồn.
        </p>
      )}
      {documents.selection &&
        documents.selection.requested_years.length > 0 && (
          <p className="support-text">
            Tìm bổ sung cho năm lợi nhuận{" "}
            {documents.selection.requested_years.join(", ")}.
            {documents.selection.remaining_years.length > 0
              ? ` Chưa trích đủ bằng chứng tổng năm: ${documents.selection.remaining_years.join(", ")}; không suy bằng 0.`
              : " Đã tìm thấy điều khoản tổng năm; cần người quản lý đối chiếu và duyệt."}
          </p>
        )}
      {documents.status === "incomplete" && (
        <p role="status" className="notice">
          Lần thu chứng từ SSC chưa đầy đủ; {documents.errors.length} lỗi cần
          thu lại. Bộ thông báo VSDC vẫn giữ nguồn và trạng thái riêng.
        </p>
      )}
      {documents.errors.map((error, index) => (
        <p key={index} className="support-text">
          {documents.documents.find((d) => d.document_id === error.document_id)
            ?.title || error.section}
          :{" "}
          {error.reason === "empty_attachment"
            ? "SSC trả tệp rỗng, chưa có tài liệu để đọc."
            : error.reason === "invalid_pdf"
              ? "Tệp tải về chưa qua kiểm tra định dạng PDF."
              : "Chưa thu đầy đủ tài liệu hoặc tệp đính kèm; cần thu lại."}
        </p>
      ))}
      {documents.status === "not_configured" && (
        <p>Chưa cấu hình nhóm công bố SSC cho lần thu này.</p>
      )}
      {documents.documents.length > 0 && (
        <div className="analysis-table-scroll">
          <table className="analysis-table">
            <thead>
              <tr>
                <th>Ngày công bố</th>
                <th>Tài liệu</th>
                <th>Chứng từ đã lưu</th>
              </tr>
            </thead>
            <tbody>
              {documents.documents.map((document) => (
                <tr key={document.document_id}>
                  <td>{document.published_date}</td>
                  <td>
                    {document.title}
                    <p className="support-text">{document.report_type}</p>
                  </td>
                  <td>
                    {document.attachments.map((file) => (
                      <p key={file.sha256}>
                        <a
                          href={apiUrl(
                            `/dividend-collections/${collectionId}/sources/${file.sha256}`,
                          )}
                          target="_blank"
                          rel="noreferrer"
                        >
                          {file.filename}
                        </a>
                      </p>
                    ))}
                    {document.attachments.length === 0 && (
                      <p>Chưa tải được tệp đính kèm</p>
                    )}
                    {!document.attachments.some(
                      (f) => f.sha256 === document.source.sha256,
                    ) && (
                      <a
                        href={apiUrl(
                          `/dividend-collections/${collectionId}/sources/${document.source.sha256}`,
                        )}
                        target="_blank"
                        rel="noreferrer"
                      >
                        Biểu mẫu SSC đã lưu
                      </a>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
