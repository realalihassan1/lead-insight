import type { Config } from "tailwindcss";

// ONEXA brand colors: navy and blue.
const config: Config = {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ["Inter", "ui-sans-serif", "system-ui", "Segoe UI", "Roboto", "sans-serif"],
      },
      colors: {
        // Navy from the ONEXA logo
        brand: {
          50: "#eef3f9",
          100: "#d9e4f1",
          200: "#b5c9e2",
          300: "#88a7cf",
          400: "#5a81b6",
          500: "#35619b",
          600: "#1d4a80",
          700: "#163b68",
          800: "#122f52",
          900: "#0d2440",
          950: "#081931",
        },
      },
      boxShadow: {
        card: "0 1px 2px rgba(13, 36, 64, 0.04), 0 4px 16px -4px rgba(13, 36, 64, 0.08)",
        lift: "0 2px 4px rgba(13, 36, 64, 0.06), 0 12px 28px -8px rgba(13, 36, 64, 0.18)",
        glow: "0 0 0 1px rgba(29, 74, 128, 0.18), 0 8px 30px -6px rgba(29, 74, 128, 0.35)",
        inset: "inset 0 1px 0 rgba(255, 255, 255, 0.06)",
      },
      // Motion tokens: one shared vocabulary for durations and easings.
      transitionDuration: {
        instant: "100ms",
        fast: "150ms",
        base: "220ms",
        slow: "320ms",
        slower: "480ms",
        cinematic: "900ms",
      },
      transitionTimingFunction: {
        standard: "cubic-bezier(0.2, 0, 0, 1)",
        entrance: "cubic-bezier(0.16, 1, 0.3, 1)",
        exit: "cubic-bezier(0.4, 0, 1, 1)",
      },
      keyframes: {
        "fade-in": { from: { opacity: "0" }, to: { opacity: "1" } },
        "fade-up": {
          from: { opacity: "0", transform: "translateY(12px)" },
          to: { opacity: "1", transform: "translateY(0)" },
        },
        "fade-down": {
          from: { opacity: "0", transform: "translateY(-12px)" },
          to: { opacity: "1", transform: "translateY(0)" },
        },
        "scale-in": {
          from: { opacity: "0", transform: "scale(0.96)" },
          to: { opacity: "1", transform: "scale(1)" },
        },
        "page-in": {
          from: { opacity: "0", transform: "translateY(6px)" },
          to: { opacity: "1", transform: "translateY(0)" },
        },
        "slide-in-right": {
          from: { transform: "translateX(100%)" },
          to: { transform: "translateX(0)" },
        },
        "slide-in-left": {
          from: { transform: "translateX(-100%)" },
          to: { transform: "translateX(0)" },
        },
        "logo-reveal": {
          from: { opacity: "0", transform: "scale(0.9) translateY(10px)", filter: "blur(10px)" },
          to: { opacity: "1", transform: "scale(1) translateY(0)", filter: "blur(0)" },
        },
        "ring-expand": {
          from: { opacity: "0.5", transform: "scale(0.7)" },
          to: { opacity: "0", transform: "scale(1.7)" },
        },
        sweep: {
          "0%": { transform: "translateX(-130%) skewX(-12deg)" },
          "100%": { transform: "translateX(130%) skewX(-12deg)" },
        },
        float: {
          "0%, 100%": { transform: "translateY(0)" },
          "50%": { transform: "translateY(-12px)" },
        },
        "pulse-soft": {
          "0%, 100%": { opacity: "0.45" },
          "50%": { opacity: "0.9" },
        },
        "gradient-pan": {
          "0%, 100%": { backgroundPosition: "0% 50%" },
          "50%": { backgroundPosition: "100% 50%" },
        },
        shimmer: { "100%": { transform: "translateX(100%)" } },
      },
      animation: {
        "fade-in": "fade-in 220ms cubic-bezier(0.2, 0, 0, 1) both",
        "fade-up": "fade-up 320ms cubic-bezier(0.16, 1, 0.3, 1) both",
        "fade-down": "fade-down 320ms cubic-bezier(0.16, 1, 0.3, 1) both",
        "scale-in": "scale-in 220ms cubic-bezier(0.16, 1, 0.3, 1) both",
        "page-in": "page-in 300ms cubic-bezier(0.16, 1, 0.3, 1) both",
        "slide-in-right": "slide-in-right 320ms cubic-bezier(0.16, 1, 0.3, 1) both",
        "slide-in-left": "slide-in-left 320ms cubic-bezier(0.16, 1, 0.3, 1) both",
        "logo-reveal": "logo-reveal 900ms cubic-bezier(0.16, 1, 0.3, 1) both",
        "ring-expand": "ring-expand 1600ms cubic-bezier(0.16, 1, 0.3, 1) infinite",
        sweep: "sweep 2200ms cubic-bezier(0.4, 0, 0.2, 1) infinite",
        float: "float 7s ease-in-out infinite",
        "pulse-soft": "pulse-soft 4s ease-in-out infinite",
        "gradient-pan": "gradient-pan 12s ease-in-out infinite",
        shimmer: "shimmer 1.4s infinite",
      },
    },
  },
  plugins: [],
};

export default config;
