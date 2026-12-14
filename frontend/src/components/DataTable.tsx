"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { cx, inputCls, Spinner } from "./ui";
import { display } from "@/lib/format";

export interface Column<T> {
  key: string;
  header: string;
  render?: (row: T) => ReactNode;
  /** Value used for sorting and text search; defaults to row[key]. */
  value?: (row: T) => unknown;
  hidden?: boolean;
  className?: string;
}

interface Props<T> {
  columns: Column<T>[];
  rows: T[];
  rowKey: (row: T, index: number) => string | number;
  loading?: boolean;
  error?: string | null;
  emptyMessage?: ReactNode;
  pageSize?: number;
  searchable?: boolean;
  searchPlaceholder?: string;
  selectable?: boolean;
  selected?: Set<string | number>;
  onSelectedChange?: (s: Set<string | number>) => void;
  onRowClick?: (row: T) => void;
  toolbar?: ReactNode;
  initialSort?: { key: string; dir: "asc" | "desc" };
  testId?: string;
}

export function DataTable<T>({
  columns,
  rows,
  rowKey,
  loading,
  error,
  emptyMessage = "No rows.",
  pageSize = 25,
  searchable = true,
  searchPlaceholder = "Search…",
  selectable,
  selected,
  onSelectedChange,
  onRowClick,
  toolbar,
  initialSort,
  testId,
}: Props<T>) {
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<{ key: string; dir: "asc" | "desc" } | null>(initialSort || null);
  const [page, setPage] = useState(0);
  const [size, setSize] = useState(pageSize);
  const [visible, setVisible] = useState<Set<string>>(() => new Set(columns.filter((c) => !c.hidden).map((c) => c.key)));
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onDoc = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) setMenuOpen(false);
    };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, []);

  const valueOf = (c: Column<T>, r: T): unknown => (c.value ? c.value(r) : (r as Record<string, unknown>)[c.key]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return rows;
    return rows.filter((r) => columns.some((c) => display(valueOf(c, r)).toLowerCase().includes(q)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rows, query, columns]);

  const sorted = useMemo(() => {
    if (!sort) return filtered;
    const col = columns.find((c) => c.key === sort.key);
    if (!col) return filtered;
    const dir = sort.dir === "asc" ? 1 : -1;
    return [...filtered].sort((a, b) => {
      const va = valueOf(col, a);
      const vb = valueOf(col, b);
      if (typeof va === "number" && typeof vb === "number") return (va - vb) * dir;
      return display(va).localeCompare(display(vb), undefined, { numeric: true }) * dir;
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filtered, sort, columns]);

  const pages = Math.max(1, Math.ceil(sorted.length / size));
  const current = Math.min(page, pages - 1);
  const pageRows = sorted.slice(current * size, current * size + size);

  useEffect(() => setPage(0), [query, rows]);

  const shown = columns.filter((c) => visible.has(c.key));
  const keys = pageRows.map((r, i) => rowKey(r, current * size + i));
  const allOnPage = selectable && keys.length > 0 && keys.every((k) => selected?.has(k));

  const toggleAllOnPage = () => {
    if (!onSelectedChange) return;
    const next = new Set(selected);
    if (allOnPage) keys.forEach((k) => next.delete(k));
    else keys.forEach((k) => next.add(k));
    onSelectedChange(next);
  };

  const toggleRow = (k: string | number) => {
    if (!onSelectedChange) return;
    const next = new Set(selected);
    if (next.has(k)) next.delete(k);
    else next.add(k);
    onSelectedChange(next);
  };

  return (
    <div className="workspace-data-table" data-testid={testId}>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        {searchable && (
          <input
            className={cx(inputCls, "workspace-table-search max-w-xs")}
            placeholder={searchPlaceholder}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            aria-label="Search table"
          />
        )}
        {toolbar}
        <div className="ml-auto flex items-center gap-2">
          {selectable && selected && selected.size > 0 && (
            <span className="text-xs font-medium text-brand-700">
              {selected.size} selected
              <button className="ml-2 text-slate-500 underline" onClick={() => onSelectedChange?.(new Set())}>
                clear
              </button>
            </span>
          )}
          <span className="text-xs text-slate-500">
            {sorted.length} row{sorted.length === 1 ? "" : "s"}
          </span>
          <div className="relative" ref={menuRef}>
            <button
              className="rounded-lg px-2.5 py-1.5 text-xs font-medium text-slate-600 ring-1 ring-inset ring-slate-300 hover:bg-slate-50"
              onClick={() => setMenuOpen((v) => !v)}
            >
              Columns ({shown.length}/{columns.length})
            </button>
            {menuOpen && (
              <div className="absolute right-0 z-20 mt-1 max-h-80 w-60 overflow-auto rounded-lg border border-slate-200 bg-white p-2 shadow-lg">
                <div className="mb-1 flex justify-between px-1 text-xs">
                  <button className="text-brand-700" onClick={() => setVisible(new Set(columns.map((c) => c.key)))}>
                    Show all
                  </button>
                  <button className="text-slate-500" onClick={() => setVisible(new Set(columns.filter((c) => !c.hidden).map((c) => c.key)))}>
                    Reset
                  </button>
                </div>
                {columns.map((c) => (
                  <label key={c.key} className="flex items-center gap-2 rounded px-1 py-1 text-sm hover:bg-slate-50">
                    <input
                      type="checkbox"
                      checked={visible.has(c.key)}
                      onChange={() => {
                        const n = new Set(visible);
                        if (n.has(c.key)) n.delete(c.key);
                        else n.add(c.key);
                        setVisible(n);
                      }}
                    />
                    {c.header}
                  </label>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>

      {error && (
        <div role="alert" className="mb-3 rounded-lg border border-l-4 border-red-200/25 border-l-red-600 bg-red-50 px-4 py-3 text-sm text-[#7f1d1d]">
          {error}
        </div>
      )}

      <div className="workspace-table-frame overflow-x-auto rounded-xl border border-slate-200/80">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-brand-50/70">
            <tr>
              {selectable && (
                <th className="w-10 px-3 py-2">
                  <input type="checkbox" aria-label="Select page" checked={!!allOnPage} onChange={toggleAllOnPage} />
                </th>
              )}
              {shown.map((c) => (
                <th
                  key={c.key}
                  scope="col"
                  className="cursor-pointer select-none whitespace-nowrap px-3 py-2 text-left text-[11px] font-semibold uppercase tracking-wider text-brand-700/80 hover:text-brand-900"
                  onClick={() =>
                    setSort((s) => (s && s.key === c.key ? { key: c.key, dir: s.dir === "asc" ? "desc" : "asc" } : { key: c.key, dir: "asc" }))
                  }
                >
                  {c.header}
                  {sort?.key === c.key && <span className="ml-1 text-emerald-700">{sort.dir === "asc" ? "▲" : "▼"}</span>}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 bg-white">
            {loading && rows.length === 0 ? (
              <tr>
                <td colSpan={shown.length + (selectable ? 1 : 0)} className="px-3 py-10 text-center text-slate-500">
                  <span className="inline-flex items-center gap-2">
                    <Spinner className="h-4 w-4" /> Loading…
                  </span>
                </td>
              </tr>
            ) : pageRows.length === 0 ? (
              <tr>
                <td colSpan={shown.length + (selectable ? 1 : 0)} className="px-3 py-10 text-center text-slate-500">
                  {error ? "Could not load data." : query ? "No rows match your search." : emptyMessage}
                </td>
              </tr>
            ) : (
              pageRows.map((r, i) => {
                const k = keys[i];
                return (
                  <tr
                    key={k}
                    className={cx(onRowClick && "cursor-pointer", selected?.has(k) ? "bg-emerald-50/70" : "hover:bg-brand-50/40")}
                    onClick={() => onRowClick?.(r)}
                  >
                    {selectable && (
                      <td className="px-3 py-2" onClick={(e) => e.stopPropagation()}>
                        <input type="checkbox" aria-label="Select row" checked={!!selected?.has(k)} onChange={() => toggleRow(k)} />
                      </td>
                    )}
                    {shown.map((c) => (
                      <td key={c.key} className={cx("max-w-xs px-3 py-2 align-top text-slate-700", c.className)}>
                        {c.render ? c.render(r) : <span className="line-clamp-2 break-words">{display(valueOf(c, r))}</span>}
                      </td>
                    ))}
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {sorted.length > size && (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-sm text-slate-600">
          <div className="flex items-center gap-2">
            Rows per page
            <select className="rounded-md border-slate-300 py-1 text-sm ring-1 ring-slate-300" value={size} onChange={(e) => setSize(Number(e.target.value))}>
              {[10, 25, 50, 100].map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
          </div>
          <div className="flex items-center gap-2">
            <button className="rounded px-2 py-1 ring-1 ring-slate-300 disabled:opacity-40" disabled={current === 0} onClick={() => setPage(current - 1)}>
              Prev
            </button>
            Page {current + 1} of {pages}
            <button className="rounded px-2 py-1 ring-1 ring-slate-300 disabled:opacity-40" disabled={current >= pages - 1} onClick={() => setPage(current + 1)}>
              Next
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
