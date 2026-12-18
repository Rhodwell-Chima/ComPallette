import { defineConfig, type Plugin } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

const stripImpeccableLiveOnBuild: Plugin = {
  name: 'strip-impeccable-live-on-build',
  apply: 'build',
  transformIndexHtml(html) {
    return html.replace(/\s*<!--\s*impeccable-live-start\s*-->[\s\S]*?<!--\s*impeccable-live-end\s*-->\s*/g, '\n');
  },
};

const apiTarget = process.env.VITE_API_PROXY_TARGET || 'https://localhost';
const proxyHeaders = apiTarget.startsWith('https://')
  ? { Origin: apiTarget, Referer: `${apiTarget}/` }
  : undefined;

export default defineConfig({
  plugins: [react(), tailwindcss(), stripImpeccableLiveOnBuild],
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
