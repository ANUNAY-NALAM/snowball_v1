import { useState } from "react";
import { NavLink } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, fmtDateTime } from "../api.js";

export default function Header() {
  const queryClient = useQueryClient();
  const [showLog, setShowLog] = useState(false);
  const [withAi, setWithAi] = useState(false); // optional, paid OpenAI fraud/growth scoring

  const { data: status } = useQuery({
    queryKey: ["status"],
    queryFn: api.status,
    // poll fast while a run is in progress, slowly otherwise
    refetchInterval: (query) => (query.state.data?.running ? 2000 : 30000),
  });

  const run = useMutation({
    mutationFn: () => api.runNow(withAi),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["status"] }),
  });

  // When a run finishes, refresh everything that depends on the snapshots.
  const [wasRunning, setWasRunning] = useState(false);
  if (status && status.running !== wasRunning) {
    setWasRunning(status.running);
    if (!status.running && wasRunning) {
      queryClient.invalidateQueries({ queryKey: ["scores"] });
      queryClient.invalidateQueries({ queryKey: ["diff"] });
    }
  }

  const last = status?.last;
  const running = status?.running;

  return (
    <header className="topbar">
      <div className="topbar-row">
        <h1 className="brand">Snowball</h1>
        <nav>
          <NavLink to="/" end>Today</NavLink>
          <NavLink to="/changes">Changes</NavLink>
        </nav>
        <div className="spacer" />
        <div className="run-meta">
          <span className={`pill ${running ? "running" : last?.status || ""}`}>
            {running ? "Running…" : last ? `Last run ${last.status}` : "No runs yet"}
          </span>
          <span className="muted small">
            {last ? `${fmtDateTime(last.finishedAt)} · ` : ""}next {fmtDateTime(status?.nextRun)}
          </span>
        </div>
        <button className="btn" onClick={() => setShowLog((v) => !v)}>Log</button>
        <label className="small" title="Also score new companies for fraud history and 5-year growth with OpenAI (uses your API key and costs money; scores are cached for 30 days)">
          <input type="checkbox" checked={withAi} onChange={(e) => setWithAi(e.target.checked)} disabled={running} /> AI scores
        </label>
        <button className="btn primary" disabled={running || run.isPending} onClick={() => run.mutate()}>
          Run now
        </button>
      </div>
      {run.isError && <div className="banner error">{run.error.message}</div>}
      {last?.status === "failed" && !running && <div className="banner error">Last run failed: {last.error}</div>}
      {last?.summary?.failedScreens?.length > 0 && (
        <div className="banner warn">
          {last.summary.failedScreens.length} screen(s) failed to fetch in the last run; scores are normalized without them.
        </div>
      )}
      {showLog && <pre className="log">{status?.log?.length ? status.log.join("\n") : "No log output for this session yet."}</pre>}
    </header>
  );
}
