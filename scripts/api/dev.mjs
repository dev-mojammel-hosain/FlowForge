#!/usr/bin/env node
/**
 * Boot the FastAPI boundary on loopback for development.
 *
 * Uses the locked virtual environment and the local database URL, and refuses
 * to start when the environment is missing. No reload watcher is assumed.
 */
import { spawn } from 'node:child_process'
import { apiDir, databaseUrl, pythonPath, requirePython } from './lib.mjs'

requirePython()
const port = process.env.FF_API_PORT ?? '8000'
const child = spawn(
  pythonPath,
  [
    '-m',
    'uvicorn',
    'app.main:app',
    '--host',
    '127.0.0.1',
    '--port',
    port,
    '--loop',
    'app.platform_compat:selector_loop',
  ],
  {
    cwd: apiDir,
    stdio: 'inherit',
    env: {
      ...process.env,
      FF_API_DATABASE_URL: databaseUrl(),
      FF_API_ALLOWED_ORIGINS: process.env.FF_API_ALLOWED_ORIGINS ?? JSON.stringify(['http://127.0.0.1:3000']),
      PYTHONIOENCODING: 'utf-8',
    },
  },
)
child.on('exit', (code) => {
  process.exitCode = code ?? 0
})
for (const signal of ['SIGINT', 'SIGTERM']) {
  process.on(signal, () => child.kill(signal))
}
