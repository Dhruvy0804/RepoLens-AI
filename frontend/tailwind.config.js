/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        brand: {
          50: '#eff9f3', 100: '#d8efe4', 200: '#b3dac8', 300: '#81bca4',
          400: '#429b7b', 500: '#16866b', 600: '#08745e', 700: '#075d4c',
          800: '#164a3e', 900: '#12362f',
        },
      },
      fontFamily: {
        sans: ['Inter', 'Segoe UI', 'sans-serif'],
        mono: ['JetBrains Mono', 'Fira Code', 'Menlo', 'monospace'],
      },
    },
  },
  plugins: [],
}
