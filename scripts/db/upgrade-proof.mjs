#!/usr/bin/env node
/**
 * Populated-database upgrade proof for the tenant migrations.
 *
 * Runs `scripts/db/migration-upgrade-proof.py` in the locked API environment:
 * fresh install applied twice with identical catalogs, then an upgrade from the
 * previous populated schema with session rows, checking that the migration 18
 * backfill advances `version` exactly once, that repeated execution changes
 * nothing and that the terminal and version triggers still refuse. Disposable
 * databases only; the development database is never touched.
 */
import { spawnSync } from 'node:child_process'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..')
const python =
  process.platform === 'win32'
    ? path.join(root, 'services', 'api', '.venv', 'Scripts', 'python.exe')
    : path.join(root, 'services', 'api', '.venv', 'bin', 'python')
const script = path.join(root, 'scripts', 'db', 'migration-upgrade-proof.py')

const result = spawnSync(python, [script], {
  cwd: root,
  encoding: 'utf8',
  windowsHide: true,
  timeout: 120000,
  env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' },
})
if (result.error) {
  console.error(`upgrade proof could not start: ${result.error.message}`)
  process.exit(1)
}
process.stdout.write(`${result.stdout ?? ''}`)
if (result.status !== 0) {
  console.error(`${result.stderr ?? ''}`.slice(-2000))
  process.exit(result.status ?? 1)
}
