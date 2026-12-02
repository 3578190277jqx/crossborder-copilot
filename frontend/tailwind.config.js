/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        brand: {
          50: "#edf7f7",
          100: "#d8eded",
          200: "#b6dddd",
          300: "#8bc5cb",
          500: "#218092",
          600: "#176879",
          700: "#115461",
        },
      },
    },
  },
  plugins: [],
};
