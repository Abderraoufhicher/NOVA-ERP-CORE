import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  Field, Badge, statusTone, cardStyle, formStyle, cellStyle,
  fmtDate, fmtDateTime, shortId,
} from "../OperationsShared";
import { filterRows, paginate } from "../services/operationsPaths";
import { sortRows } from "./projectHelpers";
import { enumLabel } from "./projectLabels";

export { Field, cardStyle, formStyle, cellStyle, fmtDate, fmtDateTime, shortId };

// Async state for a screen: loading / error / data + refresh. Errors
// keep the server message; a failed optional load can pass fallback.
export function useAsync(loader, deps = []) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const result = await loader();
      setData(result);
      setError("");
      return result;
    } catch (err) {
      setError(err.message || String(err));
      return null;
    } finally {
      setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => { refresh(); }, [refresh]);
  return { data, setData, loading, error, setError, refresh };
}

// Run a mutation with busy/success/error surfacing + refresh after.
export function useAction(t, onDone) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const run = useCallback(async (action, successText) => {
    setBusy(true); setError(""); setSuccess("");
    try {
      const result = await action();
      setSuccess(successText || t.saved);
      if (onDone) await onDone(result);
      return result;
    } catch (err) {
      setError(err.message || t.error);
      return null;
    } finally {
      setBusy(false);
    }
  }, [t, onDone]);
  return { busy, error, success, run, setError };
}

export function Notices({ t, loading, error, success }) {
  return (
    <>
      {loading && <p aria-live="polite">{t.loading}</p>}
      {error && <div role="alert" style={{ color: "#b3261e" }}>{error}</div>}
      {success && (
        <div role="status" style={{ color: "#1e7d32" }}>{success}</div>
      )}
    </>
  );
}

export function StatusBadge({ t, value, prefix = "st" }) {
  if (!value) return "—";
  return <Badge value={enumLabel(t, prefix, value)}
    tone={statusTone(value)} />;
}

export function Bar({ percent, danger }) {
  const value = Math.max(0, Math.min(100, Number(percent) || 0));
  return (
    <div style={{
      height: 8, borderRadius: 4, background: "rgba(127,127,127,.25)",
      minWidth: 80, overflow: "hidden",
    }}>
      <div style={{
        height: "100%", width: `${value}%`,
        background: danger ? "#c0392b" : "#2e7d6b",
      }} />
    </div>
  );
}

// Search + sort + pagination over fetched rows (server filters applied
// by callers). Columns: {key,label,render?,sortKey?}.
export function SortableTable({
  t, rows, columns, searchKeys, rowKey = (row) => row.id,
  emptyText, pageSize = 10,
}) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [sort, setSort] = useState({ key: null, direction: "asc" });
  const filtered = useMemo(
    () => filterRows(rows || [], search, searchKeys || []),
    [rows, search, searchKeys]);
  const sorted = useMemo(
    () => sortRows(filtered, sort.key, sort.direction),
    [filtered, sort]);
  const view = paginate(sorted, page, pageSize);
  const toggleSort = (column) => {
    const key = column.sortKey || column.key;
    setSort((prev) => (prev.key === key
      ? { key, direction: prev.direction === "asc" ? "desc" : "asc" }
      : { key, direction: "asc" }));
  };
  return (
    <div style={{ display: "grid", gap: 8 }}>
      {searchKeys && (
        <Field label={t.search}>
          <input type="search" value={search}
            onChange={(e) => { setSearch(e.target.value); setPage(1); }} />
        </Field>
      )}
      <div style={{ overflowX: "auto" }}>
        <table style={{ borderCollapse: "collapse", width: "100%" }}>
          <thead><tr>
            {columns.map((column) => (
              <th key={column.key} style={cellStyle}>
                {column.sortable === false ? column.label : (
                  <button type="button" onClick={() => toggleSort(column)}
                    style={{
                      background: "none", border: "none", cursor: "pointer",
                      color: "inherit", font: "inherit", padding: 0,
                      fontWeight: 700,
                    }}>
                    {column.label}
                    {sort.key === (column.sortKey || column.key)
                      ? (sort.direction === "asc" ? " ↑" : " ↓") : ""}
                  </button>
                )}
              </th>
            ))}
          </tr></thead>
          <tbody>
            {view.rows.map((row, index) => (
              <tr key={rowKey(row, index)}>
                {columns.map((column) => (
                  <td key={column.key} style={cellStyle}>
                    {column.render ? column.render(row)
                      : (row[column.key] ?? "—")}
                  </td>
                ))}
              </tr>
            ))}
            {!view.rows.length && (
              <tr><td style={cellStyle} colSpan={columns.length}>
                {emptyText || t.empty}
              </td></tr>
            )}
          </tbody>
        </table>
      </div>
      {view.totalPages > 1 && (
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <button type="button" disabled={view.page <= 1}
            onClick={() => setPage(view.page - 1)}>{t.previous}</button>
          <span>{t.page} {view.page} {t.of} {view.totalPages}
            {" "}({view.total})</span>
          <button type="button" disabled={view.page >= view.totalPages}
            onClick={() => setPage(view.page + 1)}>{t.next}</button>
        </div>
      )}
    </div>
  );
}

// Confirm dialog for critical actions, optionally collecting a
// reason/comment/override + extra fields via children render prop.
export function ConfirmDialog({
  t, title, message, confirmLabel, busy, onCancel, onConfirm,
  reasonLabel, reasonRequired, children,
}) {
  const [reason, setReason] = useState("");
  const [extra, setExtra] = useState({});
  const invalid = reasonRequired && reason.trim().length < 3;
  return (
    <div role="dialog" aria-modal="true" aria-label={title || t.confirmTitle}
      style={{
        position: "fixed", inset: 0, background: "rgba(0,0,0,.45)",
        display: "grid", placeItems: "center", zIndex: 60, padding: 16,
      }}>
      <div style={{
        ...cardStyle, background: "var(--ds-color-surface, #fff)",
        color: "inherit", maxWidth: 520, width: "100%",
      }}>
        <h3 style={{ margin: 0 }}>{title || t.confirmTitle}</h3>
        {message && <p style={{ margin: 0 }}>{message}</p>}
        {reasonLabel && (
          <Field label={reasonLabel}>
            <textarea rows={3} value={reason} required={reasonRequired}
              onChange={(e) => setReason(e.target.value)} />
          </Field>
        )}
        {children && children(extra, setExtra)}
        <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
          <button type="button" disabled={busy} onClick={onCancel}>
            {t.cancel}
          </button>
          <button type="button" disabled={busy || invalid}
            onClick={() => onConfirm(reason.trim(), extra)}>
            {confirmLabel || t.confirm}
          </button>
        </div>
      </div>
    </div>
  );
}

export function SelectField({
  label, value, onChange, options, required, includeEmpty = true,
  emptyLabel,
}) {
  return (
    <Field label={label}>
      <select value={value ?? ""} required={required}
        onChange={(e) => onChange(e.target.value)}>
        {includeEmpty && <option value="">{emptyLabel || "—"}</option>}
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </Field>
  );
}

// Rows come from the project member-picker endpoint:
// {membership_id, user_id, name, company_role, department}.
export const memberOptions = (members) => (members || [])
  .map((member) => ({
    value: member.membership_id,
    label: `${member.name || shortId(member.membership_id)}`
      + ` (${member.company_role})`
      + (member.department ? ` — ${member.department}` : ""),
  }));

export const namedOptions = (rows, render) => (rows || []).map((row) => ({
  value: row.id, label: render(row),
}));

// Trigger a browser download for a fetched blob (documents, CSV).
export function saveBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

// Optional picker data: a role without access gets [] + unavailable
// flag instead of breaking the screen (server still enforces).
export async function optional(loader) {
  try {
    return { rows: await loader(), available: true };
  } catch {
    return { rows: [], available: false };
  }
}
