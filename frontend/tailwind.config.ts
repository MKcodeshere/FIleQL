import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        // Warm modern palette (Notion/Arc-inspired)
        background: "#FAFAF8",
        surface: "#F5F3EF",
        "surface-hover": "#EDEAE4",
        border: "#E5E2DB",
        "text-primary": "#1A1A1A",
        "text-secondary": "#6B6B6B",
        "text-muted": "#9B9B9B",
        accent: {
          DEFAULT: "#E16B4C",
          hover: "#D05A3B",
          light: "#FDF0ED",
        },
        teal: {
          DEFAULT: "#4A90A4",
          hover: "#3D7A8C",
          light: "#EDF5F8",
        },
        success: "#4CAF50",
        warning: "#FF9800",
        error: "#EF5350",
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "sans-serif"],
        mono: ["JetBrains Mono", "Fira Code", "monospace"],
      },
      borderRadius: {
        card: "12px",
        button: "8px",
        input: "20px",
      },
      boxShadow: {
        soft: "0 2px 8px rgba(0, 0, 0, 0.06)",
        medium: "0 4px 16px rgba(0, 0, 0, 0.08)",
        lifted: "0 8px 32px rgba(0, 0, 0, 0.10)",
      },
    },
  },
  plugins: [],
};

export default config;
