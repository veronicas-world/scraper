import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./app/**/*.{js,ts,jsx,tsx,mdx}",
    "./components/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        bg: {
          primary: "#f2f3f6",
          secondary: "#ffffff",
          tertiary: "#f6f7f9",
        },
        ink: {
          DEFAULT: "#171b2e",
          2: "#3d4256",
          3: "#5b6176",
        },
        sepia: {
          DEFAULT: "#5b6176",
          2: "#6e7590",
          3: "#6e7590",
        },
        faint: "#c9ccda",
        line: "rgba(23, 27, 46, 0.11)",
        "line-soft": "rgba(23, 27, 46, 0.06)",
      },
      fontFamily: {
        sans: ['var(--font-space-grotesk, "Space Grotesk")', "system-ui", "sans-serif"],
        serif: ['var(--font-space-grotesk, "Space Grotesk")', "system-ui", "sans-serif"],
        mono: ['var(--font-plex-mono, "IBM Plex Mono")', "ui-monospace", "monospace"],
      },
      fontSize: {
        label: "10px",
        body: "13.5px",
        lede: "30px",
      },
      letterSpacing: {
        label: "0.16em",
        wide: "0.12em",
      },
    },
  },
  plugins: [],
};
export default config;
