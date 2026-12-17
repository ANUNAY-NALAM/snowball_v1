import { useEffect, useMemo, useRef, useState } from "react";

// Dropdown with a checkbox list. An empty selection means "no filter".
export default function MultiSelect({ label, options, selected, onChange, footer }) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const ref = useRef(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e) => ref.current && !ref.current.contains(e.target) && setOpen(false);
    const onKey = (e) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    return q ? options.filter((o) => o.label.toLowerCase().includes(q)) : options;
  }, [options, query]);

  const toggle = (value) =>
    onChange(selected.includes(value) ? selected.filter((v) => v !== value) : [...selected, value]);

  const text =
    selected.length === 0
      ? `All ${label}`
      : selected.length === 1
        ? options.find((o) => o.value === selected[0])?.label ?? selected[0]
        : `${selected.length} ${label}`;

  return (
    <div className="ms" ref={ref}>
      <button
        type="button"
        className={`ms-button ${selected.length ? "active" : ""}`}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={`Filter by ${label}`}
        onClick={() => setOpen((v) => !v)}
      >
        <span className="ms-text">{text}</span> <span className="muted">▾</span>
      </button>
      {open && (
        <div className="ms-pop">
          <div className="ms-head">
            {options.length > 8 && (
              <input type="search" placeholder={`Find ${label}`} value={query} onChange={(e) => setQuery(e.target.value)} autoFocus />
            )}
            <button type="button" className="link small" disabled={!selected.length} onClick={() => onChange([])}>
              Clear
            </button>
          </div>
          <ul className="ms-list" role="listbox" aria-multiselectable="true">
            {visible.map((o) => (
              <li key={o.value}>
                <label className="ms-item">
                  <input type="checkbox" checked={selected.includes(o.value)} onChange={() => toggle(o.value)} />
                  <span>{o.label}</span>
                </label>
              </li>
            ))}
            {visible.length === 0 && <li className="muted small ms-empty">No matches</li>}
          </ul>
          {footer && <div className="ms-foot">{footer}</div>}
        </div>
      )}
    </div>
  );
}
