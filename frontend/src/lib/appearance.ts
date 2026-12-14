export const APPEARANCE_KEY = "onexa.appearance";

export const UI_STYLES = [
  ["minimalist", "Minimalist", "Clean, spacious, and focused."],
  ["glassmorphism", "Glassmorphism", "Translucent panels with gentle blur."],
  ["liquid-glass", "Liquid Glass", "Layered glass with soft reflections."],
  ["liquid-morphism", "Liquid Morphism", "Fluid surfaces and flowing gradients."],
  ["claymorphism", "Claymorphism", "Soft, dimensional surfaces."],
  ["neumorphism", "Neumorphism", "Embossed surfaces and inset details."],
  ["neobrutalism", "Neobrutalism", "Bold borders and expressive shadows."],
  ["flat", "Flat Design", "Simple surfaces and minimal elevation."],
  ["material", "Material Design", "Structured surfaces and clear hierarchy."],
  ["enterprise", "Modern Enterprise", "Balanced, professional SaaS styling."],
  ["cyberpunk", "Cyberpunk", "Dark surfaces with vivid neon accents."],
  ["premium", "Premium", "Elegant typography and refined details."],
] as const;

export const PALETTES = [
  { id: "ocean", name: "Ocean Blue", colors: ["#1d4ed8", "#0891b2", "#38bdf8", "#f1f7fc", "#ffffff", "#ffffff", "#102b49", "#ffffff", "#15283d", "#61748b", "#d8e2ed", "#16805d", "#b77912", "#c43d4b", "#2670c9"] },
  { id: "emerald", name: "Emerald Green", colors: ["#047857", "#059669", "#6ee7b7", "#f1f8f4", "#ffffff", "#ffffff", "#123a2c", "#ffffff", "#18372c", "#657c70", "#d7e5dc", "#16805d", "#b77912", "#c43d4b", "#2670c9"] },
  { id: "purple", name: "Royal Purple", colors: ["#6d28d9", "#8b5cf6", "#c4b5fd", "#f7f4fc", "#ffffff", "#ffffff", "#291b43", "#ffffff", "#2c2340", "#766b87", "#e4dced", "#16805d", "#b77912", "#c43d4b", "#2670c9"] },
  { id: "crimson", name: "Crimson Red", colors: ["#b42336", "#dc3545", "#fb7185", "#fcf4f5", "#ffffff", "#ffffff", "#431a25", "#ffffff", "#3d2028", "#80676d", "#ecdadd", "#16805d", "#b77912", "#c43d4b", "#2670c9"] },
  { id: "sunset", name: "Sunset Orange", colors: ["#c2410c", "#ea580c", "#fbbf24", "#fff8ef", "#ffffff", "#ffffff", "#492913", "#ffffff", "#38281d", "#81705e", "#eee0cf", "#16805d", "#b77912", "#c43d4b", "#2670c9"] },
  { id: "rose", name: "Rose Pink", colors: ["#be185d", "#e11d73", "#f9a8d4", "#fff5f9", "#ffffff", "#ffffff", "#481b36", "#ffffff", "#3d2434", "#806b79", "#eedce6", "#16805d", "#b77912", "#c43d4b", "#2670c9"] },
  { id: "midnight", name: "Midnight Dark", colors: ["#60a5fa", "#818cf8", "#22d3ee", "#10141d", "#1a202c", "#202735", "#10141d", "#171c27", "#f1f5f9", "#a0aec0", "#343e4c", "#34d399", "#fbbf24", "#fb7185", "#38bdf8"] },
  { id: "arctic", name: "Arctic Light", colors: ["#2563eb", "#0284c7", "#67e8f9", "#f3f8fc", "#ffffff", "#ffffff", "#e9f1f8", "#ffffff", "#132a40", "#637a8e", "#d8e4ed", "#16805d", "#b77912", "#c43d4b", "#2670c9"] },
  { id: "slate", name: "Slate Grey", colors: ["#475569", "#64748b", "#94a3b8", "#f4f6f8", "#ffffff", "#ffffff", "#26313d", "#ffffff", "#25313c", "#687582", "#dce1e6", "#16805d", "#b77912", "#c43d4b", "#2670c9"] },
  { id: "teal", name: "Teal", colors: ["#0f766e", "#0d9488", "#5eead4", "#f0f8f7", "#ffffff", "#ffffff", "#123e3c", "#ffffff", "#163734", "#617c78", "#d5e5e2", "#16805d", "#b77912", "#c43d4b", "#2670c9"] },
  { id: "gold", name: "Golden Luxury", colors: ["#a87922", "#c49a45", "#e5c779", "#171717", "#222222", "#282828", "#151515", "#1d1d1d", "#f5f0e5", "#bdb3a0", "#49433a", "#75b798", "#e7b84e", "#e77d82", "#75a9df"] },
  { id: "neon", name: "Cyber Neon", colors: ["#38bdf8", "#a855f7", "#a3e635", "#0b0d14", "#151824", "#1b2030", "#090b12", "#11141e", "#f5f7ff", "#9ba5bb", "#30374a", "#a3e635", "#facc15", "#fb4f83", "#38bdf8"] },
  { id: "forest", name: "Forest", colors: ["#365c43", "#5d8062", "#a3b18a", "#f3f6f0", "#ffffff", "#ffffff", "#203a2a", "#ffffff", "#26382b", "#6c7c6d", "#dce4d9", "#3d8b5e", "#ad7d2c", "#be4e4e", "#3577b4"] },
  { id: "mono", name: "Monochrome", colors: ["#111827", "#4b5563", "#9ca3af", "#f5f5f5", "#ffffff", "#ffffff", "#111827", "#ffffff", "#171717", "#737373", "#d4d4d4", "#404040", "#737373", "#171717", "#525252"] },
  { id: "custom", name: "Custom Colors", colors: ["#1d4a80", "#35619b", "#5a81b6", "#f4f6fa", "#ffffff", "#ffffff", "#081931", "#ffffff", "#0d2440", "#61748c", "#d9e4f1", "#16805d", "#b77912", "#c43d4b", "#2670c9"] },
] as const;

export const COLOR_NAMES = ["Primary", "Secondary", "Accent", "Background", "Surface", "Card", "Sidebar", "Header", "Text Primary", "Text Secondary", "Border", "Success", "Warning", "Danger", "Info"] as const;
export type ColorIndex = (typeof COLOR_NAMES)[number];
export type Appearance = { style: string; palette: string; mode: "light" | "dark" | "system"; customColors: string[] };
export const DEFAULT_APPEARANCE: Appearance = { style: "enterprise", palette: "ocean", mode: "light", customColors: [...PALETTES.find(p => p.id === "custom")!.colors] };

export function paletteColors(appearance: Appearance): readonly string[] {
  if (appearance.palette === "custom") return appearance.customColors;
  return [...(PALETTES.find(p => p.id === appearance.palette)?.colors || PALETTES[0].colors)];
}

export function applyAppearance(appearance: Appearance) {
  const root = document.documentElement;
  const colorMap = ["primary", "secondary", "accent", "background", "surface", "card", "sidebar", "header", "text-primary", "text-secondary", "border", "success", "warning", "danger", "info"];
  root.dataset.uiStyle = appearance.style;
  root.dataset.palette = appearance.palette;
  root.dataset.themeMode = appearance.mode;
  const styleTokens: Record<string, { radius: string; controlRadius: string; font: string; headingWeight: string; letter: string; shadow: string; surfaceAlpha: string; borderWidth: string; buttonTransform: string; texture: string }> = {
    minimalist: { radius: "8px", controlRadius: "6px", font: 'Inter, ui-sans-serif, system-ui, sans-serif', headingWeight: "600", letter: "-.025em", shadow: "none", surfaceAlpha: "1", borderWidth: "1px", buttonTransform: "none", texture: "none" },
    glassmorphism: { radius: "18px", controlRadius: "12px", font: 'Inter, ui-sans-serif, system-ui, sans-serif', headingWeight: "600", letter: "-.02em", shadow: "0 14px 40px rgba(15,35,62,.16)", surfaceAlpha: ".68", borderWidth: "1px", buttonTransform: "none", texture: "radial-gradient(at 10% 10%, color-mix(in srgb, var(--theme-primary) 28%, transparent), transparent 42%), radial-gradient(at 90% 90%, color-mix(in srgb, var(--theme-accent) 20%, transparent), transparent 42%)" },
    "liquid-glass": { radius: "22px", controlRadius: "14px", font: 'Inter, ui-sans-serif, system-ui, sans-serif', headingWeight: "600", letter: "-.025em", shadow: "0 18px 48px rgba(10,22,42,.2)", surfaceAlpha: ".62", borderWidth: "1px", buttonTransform: "none", texture: "radial-gradient(ellipse at 25% -15%, color-mix(in srgb, var(--theme-surface) 74%, transparent), transparent 48%), radial-gradient(ellipse at 90% 90%, color-mix(in srgb, var(--theme-primary) 28%, transparent), transparent 48%)" },
    "liquid-morphism": { radius: "28px 16px 30px 18px", controlRadius: "20px 12px 22px 14px", font: 'Inter, ui-sans-serif, system-ui, sans-serif', headingWeight: "600", letter: "-.03em", shadow: "0 18px 45px color-mix(in srgb,var(--theme-primary) 18%,transparent)", surfaceAlpha: ".92", borderWidth: "1px", buttonTransform: "none", texture: "radial-gradient(ellipse at 10% 0%, color-mix(in srgb,var(--theme-primary) 18%,transparent), transparent 45%), radial-gradient(ellipse at 90% 95%, color-mix(in srgb,var(--theme-accent) 20%,transparent), transparent 45%)" },
    claymorphism: { radius: "22px", controlRadius: "16px", font: 'Nunito, Inter, ui-sans-serif, system-ui, sans-serif', headingWeight: "800", letter: "-.02em", shadow: "8px 9px 18px color-mix(in srgb,var(--theme-text-primary) 14%,transparent), -7px -7px 18px color-mix(in srgb,var(--theme-surface) 85%,transparent)", surfaceAlpha: "1", borderWidth: "0px", buttonTransform: "translateY(2px)", texture: "radial-gradient(at 18% 12%, color-mix(in srgb,var(--theme-surface) 90%,transparent), transparent 46%)" },
    neumorphism: { radius: "18px", controlRadius: "12px", font: 'Inter, ui-sans-serif, system-ui, sans-serif', headingWeight: "600", letter: "-.015em", shadow: "7px 7px 14px color-mix(in srgb,var(--theme-text-primary) 14%,transparent), -7px -7px 14px color-mix(in srgb,var(--theme-surface) 92%,transparent)", surfaceAlpha: "1", borderWidth: "0px", buttonTransform: "translateY(2px)", texture: "none" },
    neobrutalism: { radius: "4px", controlRadius: "3px", font: 'Arial, Helvetica, sans-serif', headingWeight: "900", letter: "-.04em", shadow: "5px 5px 0 var(--theme-text-primary)", surfaceAlpha: "1", borderWidth: "2px", buttonTransform: "translate(3px,3px)", texture: "linear-gradient(135deg,color-mix(in srgb,var(--theme-accent) 12%,transparent) 25%,transparent 25%,transparent 50%,color-mix(in srgb,var(--theme-accent) 12%,transparent) 50%,color-mix(in srgb,var(--theme-accent) 12%,transparent) 75%,transparent 75%)" },
    flat: { radius: "6px", controlRadius: "5px", font: 'Inter, ui-sans-serif, system-ui, sans-serif', headingWeight: "600", letter: "-.015em", shadow: "none", surfaceAlpha: "1", borderWidth: "0px", buttonTransform: "none", texture: "none" },
    material: { radius: "12px", controlRadius: "8px", font: 'Roboto, Inter, ui-sans-serif, system-ui, sans-serif', headingWeight: "600", letter: "-.015em", shadow: "0 2px 5px rgba(0,0,0,.14),0 8px 18px rgba(0,0,0,.08)", surfaceAlpha: "1", borderWidth: "1px", buttonTransform: "translateY(1px)", texture: "none" },
    enterprise: { radius: "16px", controlRadius: "9px", font: 'Inter, ui-sans-serif, system-ui, sans-serif', headingWeight: "650", letter: "-.02em", shadow: "0 1px 3px rgba(15,35,62,.08),0 8px 24px rgba(15,35,62,.05)", surfaceAlpha: "1", borderWidth: "1px", buttonTransform: "translateY(1px)", texture: "none" },
    cyberpunk: { radius: "8px", controlRadius: "5px", font: 'Inter, ui-sans-serif, system-ui, sans-serif', headingWeight: "750", letter: ".02em", shadow: "0 0 16px color-mix(in srgb,var(--theme-accent) 28%,transparent)", surfaceAlpha: ".95", borderWidth: "1px", buttonTransform: "translateY(1px)", texture: "linear-gradient(rgba(0,0,0,.08) 1px,transparent 1px),linear-gradient(90deg,rgba(0,0,0,.08) 1px,transparent 1px),radial-gradient(at 20% 0%,color-mix(in srgb,var(--theme-primary) 16%,transparent),transparent 45%)" },
    premium: { radius: "13px", controlRadius: "8px", font: 'Georgia, "Times New Roman", serif', headingWeight: "600", letter: ".005em", shadow: "0 12px 35px rgba(15,35,62,.1)", surfaceAlpha: "1", borderWidth: "1px", buttonTransform: "translateY(1px)", texture: "radial-gradient(at 100% 0%,color-mix(in srgb,var(--theme-accent) 10%,transparent),transparent 42%)" },
  };
  const selectedStyle = styleTokens[appearance.style] || styleTokens.enterprise;
  Object.entries(selectedStyle).forEach(([name, value]) => root.style.setProperty(`--style-${name}`, value));
  const dark = appearance.mode === "dark" || (appearance.mode === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  const colors = [...paletteColors(appearance)];
  if (dark && appearance.mode !== "dark" && appearance.palette !== "midnight" && appearance.palette !== "neon" && appearance.palette !== "gold") {
    colors[3] = "#111820"; colors[4] = "#19232d"; colors[5] = "#202b36"; colors[6] = "#10171f"; colors[7] = "#17212b";
    colors[8] = "#f1f5f9"; colors[9] = "#a5b1bd"; colors[10] = "#34414d";
  }
  colors.forEach((color, index) => root.style.setProperty(`--theme-${colorMap[index]}`, color));
  if (appearance.mode === "light" && (appearance.palette === "midnight" || appearance.palette === "neon")) {
    root.style.setProperty("--theme-background", appearance.palette === "neon" ? "#f6f4fc" : "#f1f4f8");
    root.style.setProperty("--theme-surface", "#ffffff");
    root.style.setProperty("--theme-card", "#ffffff");
    root.style.setProperty("--theme-header", "#ffffff");
    root.style.setProperty("--theme-sidebar", appearance.palette === "neon" ? "#11141e" : "#26313d");
    root.style.setProperty("--theme-text-primary", "#17212b");
    root.style.setProperty("--theme-text-secondary", "#64748b");
    root.style.setProperty("--theme-border", "#d6dde6");
  } else if (appearance.mode === "dark" && !["midnight", "neon", "gold"].includes(appearance.palette)) {
    root.style.setProperty("--theme-background", "#111820");
    root.style.setProperty("--theme-surface", "#19232d");
    root.style.setProperty("--theme-card", "#202b36");
    root.style.setProperty("--theme-header", "#17212b");
    root.style.setProperty("--theme-sidebar", "#10171f");
    root.style.setProperty("--theme-text-primary", "#f1f5f9");
    root.style.setProperty("--theme-text-secondary", "#a5b1bd");
    root.style.setProperty("--theme-border", "#34414d");
  }
  root.style.setProperty("--theme-status-success", appearance.palette === "custom" ? colors[11] : PALETTES[0].colors[11]);
  root.style.setProperty("--theme-status-warning", appearance.palette === "custom" ? colors[12] : PALETTES[0].colors[12]);
  root.style.setProperty("--theme-status-danger", appearance.palette === "custom" ? colors[13] : PALETTES[0].colors[13]);
  root.style.setProperty("--theme-status-info", appearance.palette === "custom" ? colors[14] : PALETTES[0].colors[14]);
  root.dataset.resolvedTheme = dark ? "dark" : "light";
}
