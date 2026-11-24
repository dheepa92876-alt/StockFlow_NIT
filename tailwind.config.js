/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    './templates/**/*.html',
    './core/templates/**/*.html',
    './masters/templates/**/*.html',
    './inventory/templates/**/*.html',
    './production/templates/**/*.html',
    './sales/templates/**/*.html',
    './reports/templates/**/*.html',
    './static/**/*.js',
  ],
  theme: {
    extend: {
      colors: {
        matcha: {
          light: '#BAC8DA',
          DEFAULT: '#395078',
          dark: '#273958',
        },
        sylvan: {
          DEFAULT: '#2E68B2',
          dark: '#1C3E68',
        },
        vanilla: '#DBD7D5',
        paper: '#FFFFFF',
        tan: '#C2BCB8',
        ink: '#1A2332',
        muted: '#505E72',
        status: {
          danger: {
            bg: '#FEE2E2',
            text: '#7F1D1D',
          },
          warning: {
            bg: '#FDE3B0',
            text: '#6B4208',
          },
          ok: {
            bg: '#D1E7DD',
            text: '#14532D',
          },
        },
      },
      fontFamily: {
        sans: ['Inter', 'system-ui', '-apple-system', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'ui-monospace', 'SFMono-Regular', 'Menlo', 'Monaco', 'Consolas', 'monospace'],
      },
      borderRadius: {
        'card': '12px',
      },
      borderWidth: {
        '0.5': '0.5px',
      },
      minHeight: {
        'tap': '48px',
      },
      minWidth: {
        'tap': '48px',
      },
    },
  },
  plugins: [],
};
