import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api.js";
import StockTable from "../components/StockTable.jsx";
import MultiSelect from "../components/MultiSelect.jsx";

export default function Today({ onSelect }) {
  const [search, setSearch] = useState("");
  const [sectors, setSectors] = useState([]);
  const [screens, setScreens] = useState([]);
  const [matchAll, setMatchAll] = useState(false);
  const [hideFraud, setHideFraud] = useState(false);
  const [minScreens, setMinScreens] = useState(1); // 1 = show every stock

  const scores = useQuery({ queryKey: ["scores", null], queryFn: () => api.scores() });
  // Δ vs the previous snapshot; fine if there's only one snapshot so far.
  const diff = useQuery({ queryKey: ["diff", null, null], queryFn: () => api.diff(), retry: false });

  const stocks = useMemo(() => {
    if (!scores.data) return [];
    const byCode = Object.fromEntries((diff.data?.rows ?? []).map((r) => [r.code, r]));
    return scores.data.stocks.map((s) => {
      const d = byCode[s.code];
      return { ...s, delta: d?.diff ?? null, isNew: d?.status === "new" };
    });
  }, [scores.data, diff.data]);

  const sectorOptions = useMemo(
    () => [...new Set(stocks.map((s) => s.sector).filter(Boolean))].sort().map((x) => ({ value: x, label: x })),
    [stocks],
  );

  const screenOptions = useMemo(
    () =>
      [...(scores.data?.screens ?? [])]
        .sort((a, b) => a.title.localeCompare(b.title))
        .map((x) => ({ value: x.id, label: `${x.title} (${x.stockCount})` })),
    [scores.data],
  );

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const inScreen = (s, id) => s.screens?.includes(id);
    return stocks.filter(
      (s) =>
        (s.appearances ?? 0) >= minScreens &&
        (!hideFraud || s.fraudScore !== 0) &&
        (!sectors.length || sectors.includes(s.sector)) &&
        (!screens.length || (matchAll ? screens.every((id) => inScreen(s, id)) : screens.some((id) => inScreen(s, id)))) &&
        (!q || s.name.toLowerCase().includes(q) || s.code.toLowerCase().includes(q)),
    );
  }, [stocks, search, sectors, screens, matchAll, hideFraud, minScreens]);

  const maxAppearances = useMemo(() => Math.max(1, ...stocks.map((s) => s.appearances ?? 0)), [stocks]);

  if (scores.isPending) return <p className="muted">Loading…</p>;
  if (scores.isError) return <div className="banner error">{scores.error.message}</div>;

  const d = scores.data;
  const failed = d.screens.filter((s) => s.status !== "ok").length;
  const s = diff.data?.summary;

  return (
    <>
      <div className="page-head">
        <h2>Scores for {d.date}</h2>
        {diff.data && <span className="muted">vs {diff.data.date1}</span>}
      </div>

      <div className="tiles">
        <Tile label="Unique stocks" value={d.stocks.length} />
        <Tile label="Screens" value={d.detailed ? `${d.screens.length - failed} ok${failed ? ` · ${failed} failed` : ""}` : "–"} />
        <Tile label="New today" value={s ? s.new : "–"} />
        <Tile label="Dropped today" value={s ? s.dropped : "–"} />
      </div>

      <div className="toolbar">
        <input type="search" placeholder="Search name or code" value={search} onChange={(e) => setSearch(e.target.value)} />
        <MultiSelect label="sectors" options={sectorOptions} selected={sectors} onChange={setSectors} />
        {d.screens.length > 0 && (
          <MultiSelect
            label="screens"
            options={screenOptions}
            selected={screens}
            onChange={setScreens}
            footer={
              <label className="ms-item">
                <input type="checkbox" checked={matchAll} onChange={(e) => setMatchAll(e.target.checked)} />
                <span>Match all selected screens</span>
              </label>
            }
          />
        )}
        <select value={minScreens} onChange={(e) => setMinScreens(Number(e.target.value))} aria-label="Minimum number of screens">
          <option value={1}>Any number of screens</option>
          {Array.from({ length: maxAppearances - 1 }, (_, i) => i + 2).map((n) => (
            <option key={n} value={n}>{n}+ screens</option>
          ))}
        </select>
        {screens.length > 1 &&<span className="muted small">{matchAll ? "in every selected screen" : "in any selected screen"}</span>}
        {stocks.some((x) => x.fraudScore != null) && (
          <label className="small">
            <input type="checkbox" checked={hideFraud} onChange={(e) => setHideFraud(e.target.checked)} /> Hide fraud-flagged
          </label>
        )}
        <span className="muted small">{filtered.length} shown</span>
      </div>

      <StockTable stocks={filtered} onSelect={onSelect} />
    </>
  );
}

function Tile({ label, value }) {
  return (
    <div className="tile">
      <div className="tile-value">{value}</div>
      <div className="muted small">{label}</div>
    </div>
  );
}
