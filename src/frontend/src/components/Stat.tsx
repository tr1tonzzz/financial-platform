export function Stat({
  label,
  value,
  note,
  warm = false,
}: {
  label: string;
  value: string;
  note: string;
  warm?: boolean;
}) {
  return (
    <section className={`stat ${warm ? "warm" : ""}`}>
      <div className="stat-label">{label}</div>
      <strong>{value}</strong>
      <p>{note}</p>
    </section>
  );
}
