import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, fmtScore } from "../api.js";

export default function StockDrawer({ stock, onClose }) {
  useEffect(() => {
    if (!stock) return;
    const onKey = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [stock, onClose]);

  const { data: history } = useQuery({
    queryKey: ["history", stock?.code],
    queryFn: () => api.history(stock.code),
    enabled: !!stock,
  });

  // Screen titles/weights for the current snapshot, to name the screen ids
  const { data: scores } = useQuery({ queryKey: ["scores", null], queryFn: () => api.scores(), enabled: !!stock });
  const screenById = Object.fromEntries((scores?.screens ?? []).map((s) => [s.id, s]));
  const current = scores?.stocks.find((s) => s.code === stock?.code);

  if (!stock) return null;

  return (
    <>
      <div className="scrim" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-label={`${stock.name} details`}>
        <div className="drawer-head">
          <div>
            <h2>{stock.name}</h2>
            <div className="muted">{stock.code} · {stock.sector || "No sector"}</div>
          </div>
          <button className="btn" onClick={onClose} aria-label="Close">✕</button>
        </div>

        {current?.fraudScore != null && (
          <>
            <h3>AI assessment</h3>
            <div className="ai-block">
              <strong>Fraud: </strong>
              {current.fraudScore === 0 ? <span className="tag fraud">0 · Fraud history</span> : <span className="tag clean">1 · Clean</span>}
              <p className="small">{current.fraudReason}</p>
            </div>
            <div className="ai-block">
              <strong>5-year growth: {current.growthScore}/10</strong>
              <p className="small">{current.growthReason}</p>
            </div>
            {current.aiSources?.length > 0 && (
              <ul className="small">
                {current.aiSources.map((u) => (
                  <li key={u}><a href={u} target="_blank" rel="noreferrer noopener">{u.replace(/^https?:\/\//, "").slice(0, 60)}</a></li>
                ))}
              </ul>
            )}
            <div className="muted small">
              Scored {current.aiScoredAt?.slice(0, 10)}
              {current.aiUsage && (
                <>
                  {" "}· {(current.aiUsage.inputTokens + current.aiUsage.outputTokens).toLocaleString()} tokens
                  {current.aiCost != null && ` · ~$${current.aiCost.toFixed(4)}`}
                </>
              )}
            </div>
          </>
        )}
        <h3>Score history</h3>
        {history ? (
          <div className="chart">
            <ResponsiveContainer width="100%" height={220}>
              <LineChart data={history} margin={{ top: 8, right: 12, bottom: 0, left: -12 }}>
                <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" />
                <XAxis dataKey="date" tick={{ fontSize: 11, fill: "var(--muted)" }} tickFormatter={(d) => d.slice(5)} />
                <YAxis tick={{ fontSize: 11, fill: "var(--muted)" }} domain={["auto", "auto"]} />
                <Tooltip formatter={(v) => fmtScore(v)} contentStyle={{ background: "var(--surface)", border: "1px solid var(--border)" }} />
                <Line type="monotone" dataKey="score" stroke="var(--accent)" strokeWidth={2} dot={{ r: 2 }} connectNulls={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        ) : (
          <div className="muted">Loading…</div>
        )}

        <h3>In screens today</h3>
        {current?.screens ? (
          <ul className="screen-list">
            {current.screens.map((id) => (
              <li key={id}>
                {screenById[id]?.title ?? id} <span className="muted small">w{screenById[id]?.weight ?? "?"}</span>
              </li>
            ))}
          </ul>
        ) : scores && !current ? (
          <div className="muted">Not in the latest results.</div>
        ) : (
          <div className="muted">Screen membership isn't available for this snapshot.</div>
        )}
      </aside>
    </>
  );
}
