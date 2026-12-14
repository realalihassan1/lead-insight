"use client";

import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { usePathname } from "next/navigation";
import { AppStateProvider } from "@/lib/app-state";
import { AppShell } from "@/components/shell";
import { ToastProvider } from "@/components/toast";
import { AuthProvider } from "@/components/auth-provider";
import { applyAppearance, APPEARANCE_KEY, DEFAULT_APPEARANCE } from "@/lib/appearance";
import { useAuth } from "@/components/auth-provider";
import { applyLayout, DEFAULT_LAYOUT, LAYOUT_KEY } from "@/lib/layout";

export default function Providers({ children }: { children: ReactNode }) {
  return (
    <AuthProvider>
      <Frame>{children}</Frame>
    </AuthProvider>
  );
}

/**
 * Auth screens are full-bleed: no sidebar, no intro, and no AppStateProvider.
 * That last part matters — AppStateProvider loads protected endpoints
 * (/api/stats, /api/jobs) on mount, which would 401 and bounce a signed-out
 * visitor straight back to /login in a loop.
 */
function Frame({ children }: { children: ReactNode }) {
  const pathname = usePathname() || "/";
  const { user } = useAuth();
  const [appearanceKey, setAppearanceKey] = useState<string | null>(null);

  useEffect(() => {
    const key = `${APPEARANCE_KEY}.${user?.id ?? "local"}`;
    setAppearanceKey(key);
    try {
      const saved = localStorage.getItem(key);
      const appearance = saved ? { ...DEFAULT_APPEARANCE, ...JSON.parse(saved) } : DEFAULT_APPEARANCE;
      applyAppearance(user?.role === "user" ? DEFAULT_APPEARANCE : appearance);
    } catch {
      applyAppearance(DEFAULT_APPEARANCE);
    }
  }, [user?.id, user?.role]);

  useEffect(() => {
    const key = `${LAYOUT_KEY}.${user?.id ?? "local"}`;
    try {
      const raw = localStorage.getItem(key);
      const layout = raw ? { ...DEFAULT_LAYOUT, ...JSON.parse(raw) } : DEFAULT_LAYOUT;
      applyLayout(layout);
    } catch { applyLayout(DEFAULT_LAYOUT); }
  }, [user?.id]);

  useEffect(() => {
    if (!appearanceKey) return;
    let appearance = DEFAULT_APPEARANCE;
    try {
      const stored = localStorage.getItem(appearanceKey);
      appearance = stored ? { ...DEFAULT_APPEARANCE, ...JSON.parse(stored) } : DEFAULT_APPEARANCE;
    } catch { return; }
    if (appearance.mode !== "system") return;
    if (user?.role === "user") return;
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const update = () => applyAppearance(appearance);
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, [appearanceKey, user?.role]);

  if (pathname === "/login" || pathname === "/signup") return <>{children}</>;

  return (
    <AppStateProvider>
      <ToastProvider>
        <div className="app-root"><AppShell>{children}</AppShell></div>
      </ToastProvider>
    </AppStateProvider>
  );
}
