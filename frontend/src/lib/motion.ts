"use client";

// Motion primitives shared across the app. Everything here is SSR-safe and
// respects the user's reduced-motion preference.

import { useEffect, useRef, useState } from "react";

/** SSR-safe `prefers-reduced-motion` preference (false during SSR/first paint). */
export function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState(false);
  useEffect(() => {
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const update = () => setReduced(mq.matches);
    update();
    mq.addEventListener("change", update);
    return () => mq.removeEventListener("change", update);
  }, []);
  return reduced;
}

/**
 * Animate a number from its previously displayed value to the next one.
 * Returns the value to render. Never mutates the source data — it only
 * interpolates for display, so business totals are unaffected.
 */
export function useCountUp(target: number, opts?: { duration?: number; from?: number }): number {
  const reduced = useReducedMotion();
  const duration = opts?.duration ?? 900;
  // `from` is only read on the first render, so later prop changes never reset it.
  const initial = useRef(opts?.from ?? target);
  const [display, setDisplay] = useState(initial.current);
  const displayRef = useRef(initial.current);
  const rafRef = useRef<number | null>(null);

  useEffect(() => {
    if (reduced || !Number.isFinite(target)) {
      displayRef.current = target;
      setDisplay(target);
      return;
    }
    const from = displayRef.current;
    if (from === target) return;

    const start = performance.now();
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - t, 3); // easeOutCubic
      const value = from + (target - from) * eased;
      displayRef.current = value;
      setDisplay(value);
      if (t < 1) {
        rafRef.current = requestAnimationFrame(tick);
      } else {
        displayRef.current = target;
        setDisplay(target);
      }
    };
    rafRef.current = requestAnimationFrame(tick);
    return () => {
      if (rafRef.current) cancelAnimationFrame(rafRef.current);
    };
  }, [target, duration, reduced]);

  return display;
}

/**
 * Observe an element and report when it first enters the viewport.
 * Used to trigger entrance animations without layout shift.
 */
export function useInView<T extends HTMLElement = HTMLDivElement>(opts?: {
  once?: boolean;
  rootMargin?: string;
}): { ref: React.RefObject<T | null>; inView: boolean } {
  const ref = useRef<T | null>(null);
  const [inView, setInView] = useState(false);
  const once = opts?.once ?? true;
  const rootMargin = opts?.rootMargin ?? "0px 0px -8% 0px";

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (typeof IntersectionObserver === "undefined") {
      setInView(true);
      return;
    }
    const obs = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) {
          setInView(true);
          if (once) obs.disconnect();
        } else if (!once) {
          setInView(false);
        }
      },
      { rootMargin },
    );
    obs.observe(el);
    return () => obs.disconnect();
  }, [once, rootMargin]);

  return { ref, inView };
}

/** Format an animated number for display (thousands separators, fixed decimals). */
export function formatCount(value: number, decimals = 0): string {
  if (!Number.isFinite(value)) return "–";
  return value.toLocaleString("en-US", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}
