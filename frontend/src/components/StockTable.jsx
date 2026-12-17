import { useMemo, useState } from "react";
import { diffClass, fmtDiff, fmtScore } from "../api.js";

const AI_KEYS = ["fraudScore", "growthScore"];

const COLUMNS = [
  { key: "rank", label: "#", sortable: false },
  { key: "name", label: "Stock" },
  { key: "sector", label: "Sector" },
  { key: "score", label: "Score", numeric: true },
  { key: "delta", label: "Δ vs prev", numeric: true },
  { key: "appearances", label: "Screens", numeric: true },
  { key: "fraudScore", label: "Fraud" },
  { key: "growthScore", label: "Growth", numeric: true },
];

export default function StockTable({ stocks, onSelect }) {
  const [sort, setSort] = useState({ key: "score", dir: "desc" });

  // AI columns are optional: only show them once at least one stock has been AI-scored.
  const hasAi = useMemo(() => stocks.some((s) => s.fraudScore != null), [stocks]);
  const columns = hasAi ? COLUMNS : COLUMNS.filter((c) => !AI_KEYS.includes(c.key));

  const sorted = useMemo(() => {
    const factor = sort.dir === "asc" ? 1 : -1;
    return [...stocks].sort((a, b) => {
      const x = a[sort.key], y = b[sort.key];
      if (x == null && y == null) return 0;
      if (x == null) return 1; // missing values always last
      if (y == null) return -1;
      return (typeof x === "string" ? x.localeCompare(y) : x - y) * factor;
    });
  }, [stocks, sort]);

  const toggle = (key) =>
    setSort((s) => (s.key === key ? { key, dir: s.dir === "asc" ? "desc" : "asc" } : { key, dir: key === "name" || key === "sector" ? "asc" : "desc" }));

  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            {columns.map((c) => (
              <th
                key={c.key}
                className={c.numeric ? "num" : ""}
                onClick={c.sortable === false ? undefined : () => toggle(c.key)}
                aria-sort={sort.key === c.key ? (sort.dir === "asc" ? "ascending" : "descending") : undefined}
              >
                {c.label}
                {sort.key === c.key && <span className="sort">{sort.dir === "asc" ? " ▲" : " ▼"}</span>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {sorted.map((s, i) => (
            <tr key={s.code} className="clickable" onClick={() => onSelect(s)}>
              <td className="muted">{i + 1}</td>
              <td>
                <strong>{s.name}</strong> <span className="muted small">{s.code}</span>
              </td>
              <td className="muted">{s.sector || "–"}</td>
              <td className="num">{fmtScore(s.score)}</td>
              <td className={`num ${diffClass(s.delta)}`}>{s.isNew ? "new" : fmtDiff(s.delta)}</td>
              <td className="num">{s.appearances ?? "–"}</td>
              {hasAi && (
                <>
                  <td>
                    {s.fraudScore == null ? "–" : s.fraudScore === 0 ? <span className="tag fraud">Fraud</span> : <span className="tag clean">Clean</span>}
                  </td>
                  <td className="num">{s.growthScore == null ? "–" : `${s.growthScore}/10`}</td>
                </>
              )}
            </tr>
          ))}
          {sorted.length === 0 && (
            <tr>
              <td colSpan={columns.length} className="muted center">No stocks match.</td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}
