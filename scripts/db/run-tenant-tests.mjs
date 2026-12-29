#!/usr/bin/env node
/**
 * Run the tenant database suites against a disposable database.
 *
 * Ensures the local Supabase stack, then runs the three tenant pytest modules.
 * The suites create and drop their own database and never reset yours.
 */
import { spawnSync } from 'node:child_process'
import { apiDir, ensureDatabase, fail, pythonPath, requirePython } from '../api/lib.mjs'

requirePython()
const database = await ensureDatabase()
if (database.started) console.log('started the local Supabase stack for the tenant checks')

const result = spawnSync(
  pythonPath,
  [
    '-m',
    'pytest',
    '-q',
    'tests/test_tenant_schema.py',
    'tests/test_tenant_constraints.py',
    'tests/test_tenant_roles.py',
  ],
  {
    cwd: apiDir,
    encoding: 'utf8',
    windowsHide: true,
    timeout: 240000,
    env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' },
  },
)
const output = `${result.stdout ?? ''}\n${result.stderr ?? ''}`.trim()
if (result.error) fail(`pytest could not start: ${result.error.message}`)
if (result.status !== 0) {
  console.error(output.slice(-4000))
  fail(`tenant pytest exited ${result.status}`)
}
console.log(output.split('\n').slice(-4).join('\n'))
