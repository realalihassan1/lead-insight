"use client";

// Small motion building blocks used across the app. All of them are
// presentational only — they never touch data or business logic.

import type { ReactNode } from "react";
import { formatCount, useCountUp, useInView, useReducedMotion } from "@/lib/motion";
import { cx } from "./ui";

/**
 * Fade + rise into view once, when the element scrolls into the viewport.
 * Falls back to visible immediately when reduced motion is requested.
 */
export function Reveal({
  children,
  delay = 0,
  className,
}: {
  children: ReactNode;
  delay?: number;
  className?: string;
}) {
  const reduced = useReducedMotion();
  const { ref, inView } = useInView<HTMLDivElement>();
  const show = reduced || inView;
  return (
    <div
      ref={ref}
      className={cx(show ? "animate-fade-up" : "opacity-0", className)}
      style={show && !reduced && delay ? { animationDelay: `${delay}ms` } : undefined}
    >
      {children}
    </div>
  );
}

/**
 * A number that counts up to its real value. The displayed value is only an
 * interpolation for presentation; the underlying data is never modified.
 */
export function AnimatedNumber({
  value,
  decimals = 0,
  animateOnMount = true,
  className,
}: {
  value: number;
  decimals?: number;
  animateOnMount?: boolean;
  className?: string;
}) {
  const animated = useCountUp(value, { from: animateOnMount ? 0 : undefined });
  return <span className={className}>{formatCount(animated, decimals)}</span>;
}
