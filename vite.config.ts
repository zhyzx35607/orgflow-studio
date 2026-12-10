import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  base: process.env.GITHUB_PAGES ? '/orgflow-studio/' : '/',
  server: {
    port: 5173,
    watch: {
      ignored: ['**/.tmp/playwright-browsers/**'],
    },
    proxy: {
      '/api': {
        target: process.env.ORGFLOW_API_TARGET || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
});
