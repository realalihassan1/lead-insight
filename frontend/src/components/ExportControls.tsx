"use client";

import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { ExportScope } from "@/lib/types";
import { Alert, Button, cx, inputCls } from "./ui";
import { useToast } from "./toast";

const SCOPE_LABELS: Record<ExportScope, string> = {
  qualified: "Qualified leads (QUALIFIED / READY)",
  all: "All leads (original Streamlit export)",
  sendable: "Ready to send (eligible)",
  sent: "Already emailed",
};

const BUTTON_LABELS: Record<ExportScope, string> = {
  qualified: "Export Qualified Leads to Excel",
  all: "Export All Leads to Excel",
  sendable: "Export Ready-to-Send Leads to Excel",
  sent: "Export Sent Leads to Excel",
};

export function ExportControls({
  defaultScope = "qualified",
  selectedIds,
  compact,
}: {
  defaultScope?: ExportScope;
  selectedIds?: number[];
  compact?: boolean;
}) {
  const [scope, setScope] = useState<ExportScope>(defaultScope);
  const [busy, setBusy] = useState<"scope" | "selected" | null>(null);
  const [msg, setMsg] = useState<{ tone: "success" | "error"; text: string } | null>(null);
  const toast = useToast();

  const run = async (kind: "scope" | "selected") => {
    setBusy(kind);
    setMsg(null);
    try {
      const { filename, rows } =
        kind === "selected" ? await api.exportLeads(scope, selectedIds) : await api.exportLeads(scope);
      const text = `Excel exported: ${filename} (${rows} lead${rows === 1 ? "" : "s"})${rows === 0 ? " — the file contains only the header row." : ""}`;
      setMsg({ tone: "success", text });
      toast.success(text, "Export ready");
    } catch (e) {
      const text = `Excel export failed: ${e instanceof ApiError ? e.message : String(e)}`;
      setMsg({ tone: "error", text });
      toast.error(text, "Export failed");
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className={cx("space-y-2", compact ? "" : "w-full")}>
      <div className="flex flex-wrap items-center gap-2">
        <select
          aria-label="Export scope"
          className={cx(inputCls, "w-auto")}
          value={scope}
          onChange={(e) => setScope(e.target.value as ExportScope)}
        >
          {(Object.keys(SCOPE_LABELS) as ExportScope[]).map((s) => (
            <option key={s} value={s}>
              {SCOPE_LABELS[s]}
            </option>
          ))}
        </select>
        <Button variant="success" onClick={() => run("scope")} loading={busy === "scope"} data-testid="export-button">
          ⬇ {BUTTON_LABELS[scope]}
        </Button>
        {selectedIds && selectedIds.length > 0 && (
          <Button variant="secondary" onClick={() => run("selected")} loading={busy === "selected"}>
            Export {selectedIds.length} selected
          </Button>
        )}
      </div>
      {msg && (
        <Alert tone={msg.tone} onClose={() => setMsg(null)}>
          <span data-testid="export-message">{msg.text}</span>
        </Alert>
      )}
    </div>
  );
}
