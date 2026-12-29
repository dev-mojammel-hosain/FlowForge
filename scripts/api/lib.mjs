/**
 * Shared helpers for the B03 API checks.
 *
 * Everything here is real: the locked virtual environment path, the local
 * Supabase readiness probe and the loopback database URL. Nothing fakes a tool.
 */
import { existsSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

export const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..')
export const apiDir = path.join(root, 'services', 'api')
export const pythonPath =
  process.platform === 'win32'
    ? path.join(apiDir, '.venv', 'Scripts', 'python.exe')
    : path.join(apiDir, '.venv', 'bin', 'python')

export function fail(message) {
  console.error(`B03 FAIL: ${message}`)
  process.exit(1)
}

export function requirePython() {
  if (!existsSync(pythonPath)) {
    fail('the locked API environment is missing; create it with python -m venv services/api/.venv and install services/api/requirements.txt')
  }
  return pythonPath
}

export function databaseUrl() {
  return process.env.FF_API_TEST_DATABASE_URL ?? 'postgresql://postgres:postgres@127.0.0.1:54322/postgres'
}

/** Ensure the local Supabase stack answers; start it through the B02 profile when needed. */
export async function ensureDatabase() {
  const { startServices, statusServices } = await import('../local/services.mjs')
  const status = await statusServices({ root })
  if (status.supabase.reachable) return { started: false, detail: status.supabase.detail }
  await startServices({ root, quiet: true })
  const after = await statusServices({ root })
  if (!after.supabase.reachable) fail(`Supabase did not become ready: ${after.supabase.detail}`)
  return { started: true, detail: after.supabase.detail }
}
