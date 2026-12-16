import { useEffect, useState } from "react";
import { get, post } from "../api";
import type { ComparisonGroup } from "../analytics";

type Catalog = {
  revision: number;
  groups: ComparisonGroup[];
  tickers: string[];
};

export function IndustryCatalog({
  onSaved,
  onPendingChange,
}: {
  onSaved?: () => void;
  onPendingChange: (pending: boolean) => void;
}) {
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [groups, setGroups] = useState<ComparisonGroup[]>([]);
  const [selected, setSelected] = useState("");
  const [reload, setReload] = useState(0);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const group = groups.find((item) => item.id === selected);
  const dirty =
    catalog && JSON.stringify(catalog.groups) !== JSON.stringify(groups);

  useEffect(() => {
    onPendingChange(Boolean(dirty || saving));
    return () => onPendingChange(false);
  }, [dirty, saving, onPendingChange]);

  useEffect(() => {
    const controller = new AbortController();
    get<Catalog>("/industry-catalog", controller.signal)
      .then((data) => {
        setCatalog(data);
        setGroups(data.groups);
        setSelected((id) =>
          data.groups.some((item) => item.id === id)
            ? id
            : data.groups[0]?.id || "",
        );
        setError("");
      })
      .catch((err: Error) => {
        if (!controller.signal.aborted) setError(err.message);
      });
    return () => controller.abort();
  }, [reload]);

  function update(change: Partial<ComparisonGroup>) {
    setMessage("");
    setGroups((items) =>
      items.map((item) =>
        item.id === selected ? { ...item, ...change } : item,
      ),
    );
  }

  async function save() {
    if (!catalog) return;
    setSaving(true);
    setError("");
    setMessage("");
    try {
      const data = await post<Catalog>("/industry-catalog", {
        expected_revision: catalog.revision,
        groups,
      });
      setCatalog(data);
      setGroups(data.groups);
      setMessage("Đã lưu nhóm ngành.");
      onSaved?.();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="panel">
      <h2>Nhóm ngành</h2>
      <p>
        Chọn các mã đã đăng ký nguồn để lập nhóm tham khảo cho màn hình so sánh.
      </p>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {message && <p role="status">{message}</p>}
      <button
        className="button"
        disabled={saving}
        onClick={() => {
          if (
            !dirty ||
            window.confirm("Bỏ các thay đổi chưa lưu và tải lại danh mục?")
          )
            setReload((n) => n + 1);
        }}
      >
        Tải lại danh mục
      </button>
      {!catalog && !error && <p role="status">Đang tải danh mục…</p>}
      {catalog && (
        <form
          className="review-form industry-form"
          onSubmit={(event) => {
            event.preventDefault();
            void save();
          }}
        >
          <fieldset disabled={saving}>
            <label>
              Nhóm đang sửa
              <select
                value={selected}
                onChange={(event) => setSelected(event.target.value)}
              >
                <option value="">Chọn nhóm</option>
                {groups.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.label || "Nhóm mới"}
                  </option>
                ))}
              </select>
            </label>
            <button
              className="button"
              type="button"
              disabled={groups.length >= 100}
              onClick={() => {
                const id = `g-${crypto.randomUUID()}`;
                setGroups([
                  ...groups,
                  { id, label: "", note: "", tickers: [] },
                ]);
                setSelected(id);
                setMessage("");
              }}
            >
              Thêm nhóm
            </button>
            {group && (
              <>
                <label>
                  Tên nhóm
                  <input
                    required
                    maxLength={120}
                    value={group.label}
                    onChange={(event) => update({ label: event.target.value })}
                  />
                </label>
                <label>
                  Ghi chú
                  <textarea
                    required
                    maxLength={500}
                    value={group.note}
                    onChange={(event) => update({ note: event.target.value })}
                  />
                </label>
                <fieldset className="industry-tickers">
                  <legend>Mã doanh nghiệp</legend>
                  {Array.from(new Set([...catalog.tickers, ...group.tickers]))
                    .sort()
                    .map((ticker) => (
                      <label key={ticker} className="confirmation">
                        <input
                          type="checkbox"
                          checked={group.tickers.includes(ticker)}
                          disabled={
                            !group.tickers.includes(ticker) &&
                            group.tickers.length >= 20
                          }
                          onChange={(event) =>
                            update({
                              tickers: event.target.checked
                                ? [...group.tickers, ticker].sort()
                                : group.tickers.filter(
                                    (item) => item !== ticker,
                                  ),
                            })
                          }
                        />
                        {ticker}
                        {!catalog.tickers.includes(ticker) &&
                          " (nguồn đã bị gỡ)"}
                      </label>
                    ))}
                </fieldset>
                <button
                  type="button"
                  className="button"
                  onClick={() => {
                    setGroups(groups.filter((item) => item.id !== selected));
                    setSelected("");
                    setMessage("");
                  }}
                >
                  Xóa nhóm khỏi danh mục
                </button>
              </>
            )}
            <button
              className="button primary"
              type="submit"
              disabled={
                !dirty ||
                groups.some(
                  (item) =>
                    !item.label.trim() ||
                    !item.note.trim() ||
                    !item.tickers.length,
                )
              }
            >
              {saving ? "Đang lưu…" : "Lưu nhóm ngành"}
            </button>
          </fieldset>
        </form>
      )}
    </section>
  );
}
