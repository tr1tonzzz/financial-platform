import type { ComparisonGroup } from "../../analytics";

type Company = { ticker: string; name: string };

/** Chọn nhóm tham khảo, số lượng và từng doanh nghiệp cần so sánh. */
export function ComparisonSelection({
  companies,
  groups,
  groupId,
  groupError,
  companyCount,
  companyLimit,
  tickers,
  onGroupChange,
  onCountChange,
  onTickersChange,
}: {
  companies: Company[];
  groups: ComparisonGroup[];
  groupId: string;
  groupError: string;
  companyCount: number;
  companyLimit: number;
  /** Mỗi vị trí là một ô chọn; chuỗi rỗng là ô chưa chọn. */
  tickers: string[];
  onGroupChange: (id: string) => void;
  onCountChange: (count: number) => void;
  onTickersChange: (tickers: string[]) => void;
}) {
  const group = groups.find((item) => item.id === groupId);
  const selected = tickers.filter(Boolean);
  const missing =
    group?.tickers.filter(
      (ticker) => !companies.some((company) => company.ticker === ticker),
    ) ?? [];
  return (
    <>
      <div className="analysis-actions">
        <label>
          Nhóm ngành tham khảo
          <select
            aria-label="Nhóm ngành so sánh"
            value={groupId}
            onChange={(e) => onGroupChange(e.target.value)}
          >
            <option value="">Tự chọn từ tất cả doanh nghiệp</option>
            {groups.map((item) => (
              <option key={item.id} value={item.id}>
                {item.label}
              </option>
            ))}
          </select>
        </label>
        <label>
          Số lượng doanh nghiệp
          <select
            aria-label="Số lượng doanh nghiệp so sánh"
            value={companyCount}
            onChange={(e) => onCountChange(Number(e.target.value))}
          >
            {Array.from({ length: companyLimit - 1 }, (_, i) => i + 2).map(
              (n) => (
                <option key={n} value={n}>
                  {n} doanh nghiệp
                </option>
              ),
            )}
          </select>
        </label>
      </div>
      {groupError && (
        <p role="alert" className="error">
          {groupError}
        </p>
      )}
      {group && (
        <p className="support-text">
          {group.note} Chọn từng doanh nghiệp bên dưới.
          {missing.length > 0 && (
            <> Chưa có BCTC hợp nhất trong kho: {missing.join(", ")}.</>
          )}
        </p>
      )}
      {companies.length < 2 && (
        <p>Cần ít nhất hai doanh nghiệp có dữ liệu trong nhóm để so sánh.</p>
      )}
      <div className="analysis-version-grid">
        {Array.from({ length: companyCount }, (_, i) => (
          <label key={i}>
            Doanh nghiệp {i + 1}
            <select
              aria-label={`Doanh nghiệp so sánh ${i + 1}`}
              value={tickers[i] || ""}
              onChange={(e) => {
                const next = Array.from(
                  { length: companyCount },
                  (_, j) => tickers[j] || "",
                );
                next[i] = e.target.value;
                onTickersChange(next);
              }}
            >
              <option value="">Chọn doanh nghiệp</option>
              {companies.map(({ ticker: t, name }) => (
                <option
                  key={t}
                  value={t}
                  disabled={selected.includes(t) && tickers[i] !== t}
                >
                  {t} · {name}
                </option>
              ))}
            </select>
          </label>
        ))}
      </div>
    </>
  );
}
