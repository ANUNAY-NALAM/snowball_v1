async function request(path, options) {
  const res = await fetch(path, options);
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail || detail;
    } catch {
      /* non-JSON error body */
    }
    throw new Error(detail);
  }
  return res.json();
}

export const api = {
  status: () => request("/api/status"),
  runNow: (ai = false) => request(`/api/run?ai=${ai}`, { method: "POST" }),
  scores: (date) => request(`/api/scores${date ? `?date=${date}` : ""}`),
  diff: (from, to) => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    return request(`/api/diff?${q}`);
  },
  history: (code) => request(`/api/stocks/${encodeURIComponent(code)}/history`),
};

export const fmtScore = (n) => (n == null ? "–" : n.toFixed(2));
export const fmtDiff = (n) => (n == null ? "–" : `${n > 0 ? "+" : ""}${n.toFixed(2)}`);
export const diffClass = (n) => (n == null || n === 0 ? "" : n > 0 ? "up" : "down");

export function fmtDateTime(iso) {
  if (!iso) return "–";
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}
