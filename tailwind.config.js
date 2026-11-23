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
          light: '#DDE6C2',
          DEFAULT: '#7A8450',
          dark: '#5C6638',
        },
        sylvan: {
          DEFAULT: '#6F9129',
          dark: '#3F5A12',
        },
        vanilla: '#F8EFDA',
        paper: '#FFFDF6',
        tan: '#E4D9BB',
        ink: '#2A2E16',
        muted: '#5A5E3C',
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
            bg: '#DDE6C2',
            text: '#2E3A10',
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
