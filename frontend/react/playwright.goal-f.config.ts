import { defineConfig } from '@playwright/test';
import { fileURLToPath } from 'node:url';
import { randomUUID } from 'node:crypto';

const run = new Date().toISOString().replace(/[:.]/g, '-') + '-' + randomUUID().slice(0, 8);

// This config never starts a server. The parent owns the isolated TLS lab.
export default defineConfig({
  testDir: './tests',
  testMatch: 'pilot/goal-f-live.live.ts',
  outputDir: fileURLToPath(new URL('../../build/goal-f/live-browser/' + run, import.meta.url)),
  preserveOutput: 'always',
  workers: 1,
  fullyParallel: false,
  retries: 0,
  repeatEach: 1,
  timeout: 60_000,
  reporter: [['line']],
  projects: [{
    name: 'goal-f-localhost-chromium',
    use: { browserName: 'chromium', channel: process.env.COMPALLETTE_PLAYWRIGHT_CHANNEL || undefined },
  }],
  use: {
    baseURL: 'https://localhost:16443',
    // Dedicated localhost lab exception; this does not verify installation trust.
    ignoreHTTPSErrors: true,
    trace: 'off',
    video: 'off',
    screenshot: 'off',
    serviceWorkers: 'block',
    viewport: { width: 1440, height: 1000 },
    actionTimeout: 7_500,
    navigationTimeout: 15_000,
  },
});
