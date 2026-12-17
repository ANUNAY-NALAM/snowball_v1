import { diffClass, fmtDiff } from "../api.js";

const KIND_CLASS = {
  entered: "up",
  left: "down",
  screen_failed: "down",
  screen_removed: "down",
  weight_change: "",
  normalization: "",
  entered_inferred: "up",
  left_inferred: "down",
  dropped_inferred: "down",
  legacy: "muted",
};

/** The "why" for one diff row: one line per reason, with the screen-effect /
 *  normalization-effect split underneath when expanded. */
export default function WhyCell({ row, expanded }) {
  const reasons = row.reasons ?? [];
  const shown = expanded ? reasons : reasons.slice(0, 3);

  if (reasons.length === 0) {
    return <span className="muted">{row.diff ? "Rounding only" : "No change"}</span>;
  }

  return (
    <div className="why">
      {shown.map((r, i) => (
        <div key={i} className={`why-line ${r.impact != null ? diffClass(r.impact) : KIND_CLASS[r.kind] ?? ""}`}>{r.text}</div>
      ))}
      {!expanded && reasons.length > shown.length && <div className="muted small">+{reasons.length - shown.length} more</div>}
      {expanded && row.screenEffect != null && (
        <div className="split small">
          <span>Screen effect <b className={diffClass(row.screenEffect)}>{fmtDiff(row.screenEffect)}</b></span>
          <span>Normalization <b className={diffClass(row.normalizationEffect)}>{fmtDiff(row.normalizationEffect)}</b></span>
        </div>
      )}
    </div>
  );
}
