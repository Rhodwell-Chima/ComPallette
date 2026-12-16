import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

const apiTarget = process.env.VITE_API_PROXY_TARGET || 'https://localhost';
const proxyHeaders = apiTarget.startsWith('https://')
  ? { Origin: apiTarget, Referer: `${apiTarget}/` }
  : undefined;

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 3000,
    proxy: {
      '/api': {
        target: apiTarget,
        changeOrigin: true,
        secure: false,
        headers: proxyHeaders,
      },
      '/health': {
        target: apiTarget,
        changeOrigin: true,
        secure: false,
        headers: proxyHeaders,
      },
    },
  },
});
