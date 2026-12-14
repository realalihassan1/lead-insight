"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import type { ReactNode } from "react";
import { api, ApiError, type RegistrationRequest } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";
import { useToast } from "@/components/toast";
import { Button, Drawer, Modal, cx } from "@/components/ui";
import { formatDate } from "@/lib/format";

/**
 * Registration-approval notification center.
 *
 * One provider owns the pending list so the header bell, its badge and the
 * dashboard popup always agree. Only administrators fetch or act on requests;
 * the backend enforces the same rule independently.
 */

type NotificationsValue = {
  pending: RegistrationRequest[];
  loading: boolean;
  error: string | null;
  refresh: () => Promise<void>;
  panelOpen: boolean;
  openPanel: () => void;
  closePanel: () => void;
  approve: (request: RegistrationRequest) => Promise<void>;
  reject: (request: RegistrationRequest, reason: string) => Promise<void>;
  decidingId: number | null;
};

const NotificationsContext = createContext<NotificationsValue | null>(null);

const POLL_MS = 60_000;

export function NotificationsProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const toast = useToast();
  const isAdmin = user?.role === "admin";
  const [pending, setPending] = useState<RegistrationRequest[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [panelOpen, setPanelOpen] = useState(false);
  const [decidingId, setDecidingId] = useState<number | null>(null);
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const refresh = useCallback(async () => {
    if (!isAdmin) {
      setPending([]);
      return;
    }
    setLoading(true);
    try {
      const { requests } = await api.registrationRequests();
      if (mounted.current) {
        setPending(requests);
        setError(null);
      }
    } catch (e) {
      if (mounted.current) setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      if (mounted.current) setLoading(false);
    }
  }, [isAdmin]);

  useEffect(() => {
    if (!isAdmin) {
      setPending([]);
      setPanelOpen(false);
      return;
    }
    void refresh();
    const timer = window.setInterval(() => void refresh(), POLL_MS);
    const onFocus = () => void refresh();
    window.addEventListener("focus", onFocus);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", onFocus);
    };
  }, [isAdmin, refresh]);

  const approve = useCallback(
    async (request: RegistrationRequest) => {
      setDecidingId(request.id);
      try {
        await api.approveRegistration(request.id);
        setPending((list) => list.filter((r) => r.id !== request.id));
        toast.success(`${displayName(request)} can now sign in.`, "Account approved");
      } catch (e) {
        const message = e instanceof ApiError ? e.message : String(e);
        toast.error(message, "Could not approve");
        // A 409 means another administrator already decided; resync the list.
        await refresh();
      } finally {
        setDecidingId(null);
      }
    },
    [refresh, toast],
  );

  const reject = useCallback(
    async (request: RegistrationRequest, reason: string) => {
      setDecidingId(request.id);
      try {
        await api.rejectRegistration(request.id, reason);
        setPending((list) => list.filter((r) => r.id !== request.id));
        toast.success(`${displayName(request)} was rejected.`, "Registration rejected");
      } catch (e) {
        const message = e instanceof ApiError ? e.message : String(e);
        toast.error(message, "Could not reject");
        await refresh();
      } finally {
        setDecidingId(null);
      }
    },
    [refresh, toast],
  );

  const value = useMemo<NotificationsValue>(
    () => ({
      pending,
      loading,
      error,
      refresh,
      panelOpen,
      openPanel: () => setPanelOpen(true),
      closePanel: () => setPanelOpen(false),
      approve,
      reject,
      decidingId,
    }),
    [pending, loading, error, refresh, panelOpen, approve, reject, decidingId],
  );

  return (
    <NotificationsContext.Provider value={value}>
      {children}
      {isAdmin && <NotificationPanel />}
    </NotificationsContext.Provider>
  );
}

export function useNotifications() {
  const value = useContext(NotificationsContext);
  if (!value) throw new Error("useNotifications must be used inside NotificationsProvider");
  return value;
}

export function displayName(user: { full_name?: string | null; username: string }) {
  return (user.full_name || "").trim() || user.username;
}

/** Bell button with the pending count. Rendered in the dashboard header. */
export function NotificationBell() {
  const { user } = useAuth();
  const { pending, openPanel, panelOpen } = useNotifications();
  if (user?.role !== "admin") return null;
  const count = pending.length;

  return (
    <button
      type="button"
      onClick={openPanel}
      aria-label={
        count > 0
          ? `Registration requests: ${count} pending`
          : "Registration requests: none pending"
      }
      aria-haspopup="dialog"
      aria-expanded={panelOpen}
      data-testid="notification-bell"
      className="relative inline-flex h-9 w-9 items-center justify-center rounded-lg text-brand-700 ring-1 ring-inset ring-slate-300 transition hover:bg-brand-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
    >
      <BellIcon />
      {count > 0 && (
        <span
          data-testid="notification-badge"
          className="absolute -right-1.5 -top-1.5 flex h-5 min-w-[1.25rem] items-center justify-center rounded-full bg-red-600 px-1 text-[11px] font-bold leading-none text-white ring-2 ring-white"
        >
          {count > 99 ? "99+" : count}
        </span>
      )}
    </button>
  );
}

function NotificationPanel() {
  const { pending, loading, error, panelOpen, closePanel, approve, reject, decidingId, refresh } =
    useNotifications();
  const [rejecting, setRejecting] = useState<RegistrationRequest | null>(null);
  const [reason, setReason] = useState("");

  const closeReject = () => {
    setRejecting(null);
    setReason("");
  };

  return (
    <>
      <Drawer
        open={panelOpen}
        title={
          <span className="flex items-center gap-2">
            Registration requests
            {pending.length > 0 && (
              <span className="rounded-full bg-red-600/10 px-2 py-0.5 text-xs font-semibold text-red-700">
                {pending.length} pending
              </span>
            )}
          </span>
        }
        onClose={closePanel}
        width="lg"
      >
        <div data-testid="notification-panel" className="space-y-3">
          <div className="flex items-center justify-between gap-2">
            <p className="text-xs text-slate-500">
              Newest first. Approving lets the person sign in; rejecting keeps them out.
            </p>
            <button
              type="button"
              onClick={() => void refresh()}
              className="shrink-0 text-xs font-medium text-brand-700 hover:underline"
              data-testid="refresh-requests"
            >
              Refresh
            </button>
          </div>

          {error && (
            <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-[#7f1d1d]">
              {error}
            </p>
          )}

          {loading && pending.length === 0 && (
            <p className="py-8 text-center text-sm text-slate-500">Loading requests…</p>
          )}

          {!loading && pending.length === 0 && !error && (
            <div
              data-testid="notification-empty"
              className="rounded-xl border border-dashed border-slate-300 px-4 py-10 text-center"
            >
              <p className="text-sm font-medium text-slate-700">No pending requests</p>
              <p className="mt-1 text-xs text-slate-500">
                New registrations will appear here for review.
              </p>
            </div>
          )}

          <ul className="space-y-2">
            {pending.map((request) => (
              <li
                key={request.id}
                data-testid={`request-${request.id}`}
                className="rounded-xl border border-slate-200 bg-white p-3 shadow-sm"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0">
                    <p className="truncate font-semibold text-brand-900">
                      {displayName(request)}
                    </p>
                    <p className="truncate text-xs text-slate-500">
                      @{request.username}
                      {request.email ? ` · ${request.email}` : ""}
                    </p>
                    <p className="mt-0.5 text-xs text-slate-400">
                      Requested {formatDate(request.created_at)}
                      {request.role === "admin" ? " · Administrator" : ""}
                    </p>
                  </div>
                  <div className="flex shrink-0 gap-2">
                    <Button
                      variant="success"
                      className="px-3 py-1.5 text-xs"
                      loading={decidingId === request.id}
                      disabled={decidingId !== null}
                      onClick={() => void approve(request)}
                      data-testid={`approve-request-${request.id}`}
                    >
                      Approve
                    </Button>
                    <Button
                      variant="danger"
                      className="px-3 py-1.5 text-xs"
                      disabled={decidingId !== null}
                      onClick={() => {
                        setRejecting(request);
                        setReason("");
                      }}
                      data-testid={`reject-request-${request.id}`}
                    >
                      Reject
                    </Button>
                  </div>
                </div>
              </li>
            ))}
          </ul>
        </div>
      </Drawer>

      <Modal
        open={rejecting !== null}
        title="Reject registration?"
        onClose={closeReject}
        footer={
          <>
            <Button variant="secondary" onClick={closeReject}>
              Cancel
            </Button>
            <Button
              variant="danger"
              loading={decidingId !== null}
              data-testid="confirm-reject"
              onClick={async () => {
                if (!rejecting) return;
                const target = rejecting;
                closeReject();
                await reject(target, reason);
              }}
            >
              Reject account
            </Button>
          </>
        }
      >
        {rejecting && (
          <div className="space-y-3">
            <p>
              <span className="font-semibold text-brand-900">{displayName(rejecting)}</span>{" "}
              <span className="text-slate-500">(@{rejecting.username})</span> will not be able to
              sign in. This cannot be undone from the notification panel.
            </p>
            <label htmlFor="reject-reason" className="block text-xs font-medium text-slate-600">
              Reason (optional)
            </label>
            <textarea
              id="reject-reason"
              data-testid="reject-reason"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              maxLength={500}
              rows={3}
              placeholder="Why is this request being rejected?"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-brand-400 focus:ring-2 focus:ring-brand-100"
            />
          </div>
        )}
      </Modal>
    </>
  );
}

function BellIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.8}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={cx("h-5 w-5")}
      aria-hidden="true"
    >
      <path d="M18 8a6 6 0 1 0-12 0c0 7-3 9-3 9h18s-3-2-3-9" />
      <path d="M13.7 21a2 2 0 0 1-3.4 0" />
    </svg>
  );
}
