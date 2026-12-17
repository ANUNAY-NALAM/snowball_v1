import { Fragment, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, diffClass, fmtDiff, fmtScore } from "../api.js";
import WhyCell from "../components/WhyCell.jsx";
import MultiSelect from "../components/MultiSelect.jsx";

const FILTERS = [
  { id: "moved", label: "Moved", test: (r) => r.status === "common" && r.diff },
  { id: "gainers", label: "Gainers", test: (r) => r.status === "common" && r.diff > 0 },
  { id: "losers", label: "Losers", test: (r) => r.status === "common" && r.diff < 0 },
  { id: "new", label: "New", test: (r) => r.status === "new" },
  { id: "dropped", label: "Dropped", test: (r) => r.status === "dropped" },
  { id: "all", label: "All", test: () => true },
];

const REASON_TYPES = [
  { id: "", label: "Any reason" },
  { id: "entered", label: "Added to a screen", kinds: ["entered", "entered_inferred"] },
  { id: "left", label: "Removed from a screen", kinds: ["left", "left_inferred", "dropped_inferred"] },
  { id: "lost", label: "Screen failed / removed", kinds: ["screen_failed", "screen_removed"] },
  { id: "weight", label: "Screen weight changed", kinds: ["weight_change"] },
  { id: "norm", label: "Total weight shift only", kinds: ["normalization"] },
];

// A row matches when one of its reasons has the chosen type AND involves the chosen screen.
const matchesReason = (row, type, screens) => {
  if (!type && !screens.length) return true;
  const kinds = REASON_TYPES.find((t) => t.id === type)?.kinds;
  return (row.reasons ?? []).some(
    (x) => (!kinds || kinds.includes(x.kind)) && (!screens.length || screens.some((id) => x.screenId === id || x.screenIds?.includes(id))),
  );
};

export default function Changes({ onSelect }) {
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [filter, setFilter] = useState("moved");
  const [search, setSearch] = useState("");
  const [screens, setScreens] = useState([]);
  const [reasonType, setReasonType] = useState("");
  const [open, setOpen] = useState(() => new Set());

  const { data: status } = useQuery({ queryKey: ["status"], queryFn: api.status });
  const dates = status?.dates ?? [];

  const diff = useQuery({
    queryKey: ["diff", from || null, to || null],
    queryFn: () => api.diff(from, to),
    retry: false,
  });

  const rows = useMemo(() => {
    const test = FILTERS.find((f) => f.id === filter).test;
    const q = search.trim().toLowerCase();
    return (diff.data?.rows ?? []).filter(
      (r) =>
        test(r) &&
        matchesReason(r, reasonType, screens) &&
        (!q || r.name.toLowerCase().includes(q) || r.code.toLowerCase().includes(q)),
    );
  }, [diff.data, filter, search, screens, reasonType]);

  const toggle = (code) =>
    setOpen((prev) => {
      const next = new Set(prev);
      next.has(code) ? next.delete(code) : next.add(code);
      return next;
    });

  const counts = useMemo(
    () => Object.fromEntries(FILTERS.map((f) => [f.id, (diff.data?.rows ?? []).filter((r) => f.test(r) && matchesReason(r, reasonType, screens)).length])),
    [diff.data, screens, reasonType],
  );

  return (
    <>
      <div className="page-head">
        <h2>What changed</h2>
        <div className="date-pickers">
          <select value={from} onChange={(e) => setFrom(e.target.value)} aria-label="From date">
            <option value="">Previous run</option>
            {dates.map((d) => <option key={d}>{d}</option>)}
          </select>
          <span className="muted">→</span>
          <select value={to} onChange={(e) => setTo(e.target.value)} aria-label="To date">
            <option value="">Latest run</option>
            {dates.map((d) => <option key={d}>{d}</option>)}
          </select>
        </div>
      </div>

      {diff.isPending && <p className="muted">Loading…</p>}
      {diff.isError && <div className="banner warn">{diff.error.message}</div>}

      {diff.data && (
        <>
          <p className="muted">
            {diff.data.date1} → {diff.data.date2}: {diff.data.summary.gainers} up, {diff.data.summary.losers} down,{" "}
            {diff.data.summary.new} new, {diff.data.summary.dropped} dropped, {diff.data.summary.unchanged} unchanged.
          </p>

          <RunReasons reasons={diff.data.runReasons} />

          <div className="toolbar">
            <div className="chips" role="tablist">
              {FILTERS.map((f) => (
                <button key={f.id} role="tab" aria-selected={filter === f.id} className={`chip ${filter === f.id ? "active" : ""}`} onClick={() => setFilter(f.id)}>
                  {f.label} <span className="muted">{counts[f.id]}</span>
                </button>
              ))}
            </div>
            <input type="search" placeholder="Search name or code" value={search} onChange={(e) => setSearch(e.target.value)} />
            {(diff.data.detailed || diff.data.inferred) && (
              <>
                <select value={reasonType} onChange={(e) => setReasonType(e.target.value)} aria-label="Filter by reason">
                  {REASON_TYPES.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
                </select>
                <MultiSelect
                  label="screens"
                  options={diff.data.screens.map((x) => ({ value: x.id, label: x.title }))}
                  selected={screens}
                  onChange={setScreens}
                />
              </>
            )}
          </div>

          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Stock</th>
                  <th className="num">Before</th>
                  <th className="num">After</th>
                  <th className="num">Δ</th>
                  <th>Why</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const expanded = open.has(r.code);
                  return (
                    <Fragment key={r.code}>
                      <tr className="clickable" onClick={() => toggle(r.code)}>
                        <td>
                          <button className="link" onClick={(e) => { e.stopPropagation(); onSelect(r); }}>{r.name}</button>{" "}
                          <span className="muted small">{r.code}</span>
                          {r.status !== "common" && <span className={`tag ${r.status}`}>{r.status}</span>}
                        </td>
                        <td className="num">{fmtScore(r.scoreBefore)}</td>
                        <td className="num">{fmtScore(r.scoreAfter)}</td>
                        <td className={`num ${diffClass(r.diff)}`}>{fmtDiff(r.diff)}</td>
                        <td><WhyCell row={r} expanded={expanded} /></td>
                      </tr>
                    </Fragment>
                  );
                })}
                {rows.length === 0 && (
                  <tr><td colSpan={5} className="muted center">Nothing in this view.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}

function RunReasons({ reasons }) {
  const [openScreen, setOpenScreen] = useState(null);
  if (!reasons?.length) return <div className="panel muted">No screen-level changes between these runs.</div>;

  const general = reasons.filter((r) => r.kind !== "membership");
  const membership = reasons.filter((r) => r.kind === "membership");

  return (
    <section className="panel">
      <h3>What changed in this run</h3>
      {general.length > 0 && (
        <ul>
          {general.map((r, i) => <li key={i} className={r.kind === "screen_failed" ? "down" : ""}>{r.text}</li>)}
        </ul>
      )}
      {membership.length > 0 && (
        <>
          <div className="muted small">Stocks joining or leaving each screen</div>
          <ul>
            {membership.map((r) => (
              <li key={r.screen}>
                <button className="link" onClick={() => setOpenScreen(openScreen === r.screen ? null : r.screen)}>{r.text}</button>
                {openScreen === r.screen && (
                  <div className="small">
                    {r.joined.length > 0 && <div><span className="up">Joined:</span> {r.joined.map((s) => s.name).join(", ")}</div>}
                    {r.left.length > 0 && <div><span className="down">Left:</span> {r.left.map((s) => s.name).join(", ")}</div>}
                  </div>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
