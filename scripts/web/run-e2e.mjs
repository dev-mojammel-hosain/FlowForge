#!/usr/bin/env node
/**
 * Run the Playwright browser proof for the D01 gallery.
 *
 * The config starts `next dev` on loopback port 3100 and fails loudly when the
 * port is already held; nothing here stubs a browser.
 */
import { spawnSync } from 'node:child_process'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { checkPortFree } from '../local/detect.mjs'
import { loadProfile } from '../local/profile.mjs'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..')
const profile = loadProfile(process.env)
const port = 3100
const free = await checkPortFree(profile.host, port)
if (!free.free) {
  console.error(`B06 FAIL: port ${port} ${free.reason}; stop the holder before the browser proof`)
  process.exit(1)
}

const cli = path.join(root, 'node_modules', '@playwright', 'test', 'cli.js')
const result = spawnSync(process.execPath, [cli, 'test', '--config', 'apps/web/playwright.config.ts'], {
  cwd: root,
  stdio: 'inherit',
  windowsHide: true,
  timeout: 600_000,
  env: { ...process.env, NEXT_TELEMETRY_DISABLED: '1' },
})
process.exitCode = typeof result.status === 'number' ? result.status : 1
