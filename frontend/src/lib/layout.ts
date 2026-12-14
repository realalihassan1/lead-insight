export const LAYOUT_KEY = "onexa.layout";

export type LayoutConfig = { position: "top"; workspaceTabs: boolean };
export const DEFAULT_LAYOUT: LayoutConfig = { position: "top", workspaceTabs: true };

export function applyLayout(layout: LayoutConfig) {
  const root = document.documentElement;
  // ONEXA uses one persistent horizontal navigation architecture.
  // `position` is retained in storage for older clients, but no longer changes the shell.
  root.dataset.navPosition = "top";
}
