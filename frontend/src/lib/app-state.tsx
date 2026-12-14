"use client";

// Shared UI state, equivalent to the Streamlit sidebar + session_state:
// the search criteria (also used by QUALIFY for scoring), Dry Run and
// Max emails/run, plus live dashboard stats and backend config.

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { api, ApiError } from "./api";
import type { Job, PublicConfig, Stats } from "./types";

export interface Criteria {
  keyword: string;
  country: string;
  state: string;
  county: string;
  province?: string;
  emirate?: string;
  administrative_region?: string;
  district?: string;
  city: string;
  zip_code: string;
  limit: number;
  quantity_enabled?: boolean;
}

export const DEFAULT_CRITERIA: Criteria = {
  keyword: "",
  country: "United States",
  state: "",
  county: "",
  province: "",
  emirate: "",
  administrative_region: "",
  district: "",
  city: "",
  zip_code: "",
  limit: 20,
  quantity_enabled: false,
};

interface AppState {
  criteria: Criteria;
  setCriteria: (c: Partial<Criteria>) => void;

  dryRun: boolean;
  setDryRun: (v: boolean) => void;
  maxSend: number;
  setMaxSend: (v: number) => void;

  stats: Stats | null;
  statsError: string | null;
  refreshStats: () => Promise<void>;

  config: PublicConfig | null;
  configError: string | null;

  jobIds: { qualify?: string; send?: string; drafts?: string; discover?: string };
  setJobId: (kind: "qualify" | "send" | "drafts" | "discover", id: string | undefined) => void;

  /** Bumped after any data-changing operation so tables can refetch. */
  dataVersion: number;
  bumpData: () => void;
}

const Ctx = createContext<AppState | null>(null);

function load<T>(key: string, fallback: T): T {
  try {
    const raw = window.localStorage.getItem(key);
    return raw ? { ...fallback, ...JSON.parse(raw) } : fallback;
  } catch {
    return fallback;
  }
}

function save(key: string, value: unknown) {
  try {
    window.localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* storage unavailable: state stays in memory */
  }
}

export function AppStateProvider({ children }: { children: ReactNode }) {
  const [criteria, setCriteriaState] = useState<Criteria>(DEFAULT_CRITERIA);
  const [dryRun, setDryRunState] = useState<boolean>(true);
  const [maxSend, setMaxSendState] = useState<number>(100);
  const [stats, setStats] = useState<Stats | null>(null);
  const [statsError, setStatsError] = useState<string | null>(null);
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [configError, setConfigError] = useState<string | null>(null);
  const [jobIds, setJobIds] = useState<{ qualify?: string; send?: string; drafts?: string; discover?: string }>({});
  const [dataVersion, setDataVersion] = useState(0);
  const runSettingsLoaded = useRef(false);

  // Restore persisted UI state (browser only).
  useEffect(() => {
    setCriteriaState(load("cubix.criteria", DEFAULT_CRITERIA));
    setJobIds(load("cubix.jobs", {}));
  }, []);

  const refreshStats = useCallback(async () => {
    try {
      setStats(await api.stats());
      setStatsError(null);
    } catch (e) {
      setStatsError(e instanceof ApiError ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    refreshStats();
  }, [refreshStats, dataVersion]);

  useEffect(() => {
    api
      .config()
      .then((c) => {
        setConfig(c);
        setConfigError(null);
        // Original: Dry Run checkbox defaults to settings.dry_run,
        // Max emails/run defaults to the configured cap (at most 100).
        if (!runSettingsLoaded.current) {
          const saved = load<{ dryRun?: boolean; maxSend?: number }>("cubix.run", {});
          setDryRunState(saved.dryRun ?? c.dry_run_default);
          setMaxSendState(Math.min(c.max_emails_per_run, 100));
          runSettingsLoaded.current = true;
        }
      })
      .catch((e) => setConfigError(e instanceof ApiError ? e.message : String(e)));
  }, []);

  // Pick up a job that is still running on the backend (e.g. after reload).
  useEffect(() => {
    api
      .jobs()
      .then(({ active }) => {
        if (active && (active.type === "qualify" || active.type === "send" || active.type === "drafts")) {
          setJobIds((prev) => {
            const next = { ...prev, [active.type]: active.id };
            save("cubix.jobs", next);
            return next;
          });
        }
      })
      .catch(() => undefined);
  }, []);

  const setCriteria = useCallback((c: Partial<Criteria>) => {
    setCriteriaState((prev) => {
      const next = { ...prev, ...c };
      save("cubix.criteria", next);
      return next;
    });
  }, []);

  const setDryRun = useCallback(
    (v: boolean) => {
      setDryRunState(v);
      save("cubix.run", { dryRun: v, maxSend });
    },
    [maxSend],
  );

  const setMaxSend = useCallback(
    (v: number) => {
      const clamped = Math.max(1, Math.min(100, Math.round(v || 1)));
      setMaxSendState(clamped);
      save("cubix.run", { dryRun, maxSend: clamped });
    },
    [dryRun],
  );

  const setJobId = useCallback((kind: "qualify" | "send" | "drafts" | "discover", id: string | undefined) => {
    setJobIds((prev) => {
      const next = { ...prev, [kind]: id };
      save("cubix.jobs", next);
      return next;
    });
  }, []);

  const bumpData = useCallback(() => setDataVersion((v) => v + 1), []);

  const value = useMemo<AppState>(
    () => ({
      criteria,
      setCriteria,
      dryRun,
      setDryRun,
      maxSend,
      setMaxSend,
      stats,
      statsError,
      refreshStats,
      config,
      configError,
      jobIds,
      setJobId,
      dataVersion,
      bumpData,
    }),
    [criteria, setCriteria, dryRun, setDryRun, maxSend, setMaxSend, stats, statsError, refreshStats, config, configError, jobIds, setJobId, dataVersion, bumpData],
  );

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAppState(): AppState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAppState must be used inside <AppStateProvider>");
  return v;
}

/**
 * Poll a backend job until it finishes. Calls onDone once when it does.
 * Calls onMissing if the backend no longer knows the job (jobs live in
 * memory, so a backend restart forgets them).
 */
export function useJob<R>(
  jobId: string | undefined,
  onDone?: (job: Job<R>) => void,
  onMissing?: () => void,
) {
  const [job, setJob] = useState<Job<R> | null>(null);
  const [progressSnapshot, setProgressSnapshot] = useState<Job<R> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const doneRef = useRef<string | null>(null);
  const lastProgressPaint = useRef(0);
  const onDoneRef = useRef(onDone);
  onDoneRef.current = onDone;
  const onMissingRef = useRef(onMissing);
  onMissingRef.current = onMissing;

  useEffect(() => {
    if (!jobId) {
      setJob(null);
      setProgressSnapshot(null);
      setError(null);
      return;
    }
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const tick = async () => {
      try {
        const j = await api.job<R>(jobId);
        if (cancelled) return;
        const now = Date.now();
        const terminal = j.status === "succeeded" || j.status === "failed";
        if (terminal || now - lastProgressPaint.current >= 250) {
          lastProgressPaint.current = now;
          setProgressSnapshot(j);
          setJob(j);
        }
        setError(null);
        if (j.status === "succeeded" || j.status === "failed") {
          if (doneRef.current !== j.id) {
            doneRef.current = j.id;
            onDoneRef.current?.(j);
          }
          return;
        }
      } catch (e) {
        if (cancelled) return;
        setError(e instanceof ApiError ? e.message : String(e));
        if (e instanceof ApiError && e.status === 404) {
          // backend restarted: forget the stale job id
          onMissingRef.current?.();
          return;
        }
      }
      timer = setTimeout(tick, 1000);
    };

    tick();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [jobId]);

  const visibleJob = job && (job.status === "succeeded" || job.status === "failed") ? job : progressSnapshot || job;
  const running = !!job && (job.status === "queued" || job.status === "running");
  return { job: visibleJob, error, running };
}
