import { defineConfig } from '@playwright/test'

/**
 * Browser proof for the D01 gallery and the signed-in shell. One web server on
 * loopback, one worker so screenshots are deterministic, and no traces/reports
 * retained on success. Environment values (local Supabase keys, the FastAPI
 * origin and the synthetic proof account) come from the caller and are passed
 * through to `next dev`; nothing is defaulted or invented here.
 */

const childEnv = Object.fromEntries(
  Object.entries(process.env).filter((entry): entry is [string, string] => typeof entry[1] === 'string'),
)

export default defineConfig({
  testDir: './tests',
  timeout: 90_000,
  expect: {
    timeout: 10_000,
    toHaveScreenshot: { maxDiffPixels: 80, animations: 'disabled' },
  },
  fullyParallel: false,
  workers: 1,
  reporter: [['list']],
  outputDir: './test-results',
  use: {
    baseURL: 'http://127.0.0.1:3100',
    viewport: { width: 1440, height: 960 },
    colorScheme: 'light',
    trace: 'off',
    screenshot: 'off',
  },
  webServer: {
    command: 'npm run dev -- --port 3100',
    url: 'http://127.0.0.1:3100/gallery',
    reuseExistingServer: false,
    timeout: 240_000,
    env: { ...childEnv, NEXT_TELEMETRY_DISABLED: '1' },
  },
})
