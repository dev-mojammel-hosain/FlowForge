#!/usr/bin/env node
/** Production build gate for the Next.js foundation (no server is started). */
import { spawnSync } from 'node:child_process'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..')
const nextBin = path.join(root, 'node_modules', 'next', 'dist', 'bin', 'next')
const result = spawnSync(process.execPath, [nextBin, 'build'], {
  cwd: path.join(root, 'apps', 'web'),
  stdio: 'inherit',
  windowsHide: true,
  timeout: 600_000,
  env: { ...process.env, NEXT_TELEMETRY_DISABLED: '1' },
})
process.exitCode = typeof result.status === 'number' ? result.status : 1
