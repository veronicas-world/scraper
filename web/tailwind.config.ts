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
          primary: "#f7f4ec",
          secondary: "#fcfaf4",
          tertiary: "#f0ece2",
        },
        ink: {
          DEFAULT: "#15110d",
          2: "#2c261f",
          3: "#3a342b",
        },
        sepia: {
          DEFAULT: "#6b6155",
          2: "#9a9082",
          3: "#a89d8c",
        },
        faint: "#c0b5a1",
        line: "rgba(21, 17, 13, 0.14)",
        "line-soft": "rgba(21, 17, 13, 0.12)",
      },
      fontFamily: {
        serif: ['"Times New Roman"', "Times", "Georgia", "serif"],
      },
      fontSize: {
        label: "11px",
        body: "17px",
        lede: "30px",
      },
      letterSpacing: {
        label: "0.14em",
        wide: "0.12em",
      },
    },
  },
  plugins: [],
};
export default config;
