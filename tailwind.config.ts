import type { Config } from "tailwindcss";

const config: Config = {
  darkMode: ["class"],
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        // Stitch "PyHacks Matte Charcoal" tokens
        canvas: "#111113",
        surface: "#111113",
        "on-surface": "#F4F4F5",
        "on-surface-variant": "#8E8E93",
        "surface-container": "#18181B",
        "surface-container-high": "#202024",
        outline: "#34343A",
        "outline-variant": "#26262A",
        "on-primary": "#111113",
        "on-secondary": "#F4F4F5",
        "accent-subtle": "#1E293B",
        success: "#22C55E",
        "success-container": "#13261B",
        "on-success-container": "#86EFAC",
        warning: "#F59E0B",
        error: "#EF4444",
        "on-error": "#111113",

        // Mapped UI primitive tokens
        border: "#26262A",
        input: "#26262A",
        ring: "#3B82F6",
        background: "#111113",
        foreground: "#F4F4F5",
        primary: {
          DEFAULT: "#F4F4F5",
          foreground: "#111113",
        },
        secondary: {
          DEFAULT: "#202024",
          foreground: "#F4F4F5",
        },
        destructive: {
          DEFAULT: "#EF4444",
          foreground: "#F4F4F5",
        },
        muted: {
          DEFAULT: "#18181B",
          foreground: "#8E8E93",
        },
        accent: {
          DEFAULT: "#3B82F6",
          foreground: "#F4F4F5",
        },
        card: {
          DEFAULT: "#18181B",
          foreground: "#F4F4F5",
        },
      },
      borderRadius: {
        sm: "4px",
        DEFAULT: "6px",
        md: "8px",
        lg: "12px",
        full: "9999px",
      },
      spacing: {
        "gutter-xs": "4px",
        "gutter-sm": "8px",
        "gutter-md": "12px",
        "gutter-lg": "16px",
        "gutter-xl": "24px",
        section: "32px",
        "page-margin": "40px",
      },
      fontFamily: {
        sans: [
          "Inter",
          "Segoe UI Variable",
          "Segoe UI",
          "system-ui",
          "sans-serif",
        ],
        mono: [
          "Spline Sans Mono",
          "Cascadia Code",
          "JetBrains Mono",
          "Consolas",
          "monospace",
        ],
      },
      fontSize: {
        "headline-lg": [
          "24px",
          { lineHeight: "32px", letterSpacing: "-0.4px", fontWeight: "600" },
        ],
        "headline-md": [
          "18px",
          { lineHeight: "26px", letterSpacing: "-0.25px", fontWeight: "600" },
        ],
        "title-md": [
          "14px",
          { lineHeight: "20px", letterSpacing: "-0.1px", fontWeight: "500" },
        ],
        "body-md": [
          "13px",
          { lineHeight: "20px", letterSpacing: "0px", fontWeight: "400" },
        ],
        "body-sm": [
          "12px",
          { lineHeight: "18px", letterSpacing: "0px", fontWeight: "400" },
        ],
        "label-lg": [
          "13px",
          { lineHeight: "18px", letterSpacing: "0px", fontWeight: "500" },
        ],
        "label-sm": [
          "12px",
          { lineHeight: "16px", letterSpacing: "0.2px", fontWeight: "500" },
        ],
        "mono-sm": [
          "12px",
          { lineHeight: "18px", letterSpacing: "0px", fontWeight: "400" },
        ],
      },
      transitionDuration: {
        "state-change": "120ms",
        "surface-enter": "180ms",
      },
      transitionTimingFunction: {
        "state-change": "ease-out",
        "surface-enter": "cubic-bezier(0.2, 0, 0, 1)",
      },
    },
  },
  plugins: [],
};

export default config;
