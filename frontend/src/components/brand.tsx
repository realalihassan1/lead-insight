// Local helper (ui.tsx imports this file, so don't import from it).
const cx = (...parts: (string | false | null | undefined)[]) => parts.filter(Boolean).join(" ");

/** ONEXA logo assets and shared brand accents. */
export function OnexaLogo({ className, priority = false }: { className?: string; priority?: boolean }) {
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src="/onexa-logo.png"
      alt="ONEXA"
      className={cx("h-12 w-auto max-w-full object-contain", className)}
      loading={priority ? "eager" : "lazy"}
    />
  );
}

/** Three-colour accent strip in the brand colours. */
export function TriBar({ className }: { className?: string }) {
  return (
    <div className={cx("flex h-1 overflow-hidden rounded-full", className)} aria-hidden="true">
      <span className="flex-1 bg-brand-600" />
      <span className="flex-1 bg-brand-700" />
      <span className="flex-1 bg-brand-400" />
    </div>
  );
}
