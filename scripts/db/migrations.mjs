#!/usr/bin/env node
/**
 * Prove the tenant schema applies twice in disposable databases.
 *
 * Creates two throwaway databases, applies every migration, fingerprints the
 * catalog and compares. Existing databases are never touched.
 */
import { spawnSync } from 'node:child_process'
import { apiDir, databaseUrl, fail, pythonPath, requirePython } from '../api/lib.mjs'

requirePython()
const result = spawnSync(
  pythonPath,
  ['-m', 'tools.db_admin', 'verify', '--maintenance-dsn', databaseUrl()],
  {
    cwd: apiDir,
    encoding: 'utf8',
    windowsHide: true,
    timeout: 240000,
    env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' },
  },
)
const output = `${result.stdout ?? ''}\n${result.stderr ?? ''}`.trim()
if (result.error) fail(`db_admin could not start: ${result.error.message}`)
if (result.status !== 0) {
  console.error(output.slice(-4000))
  fail(`db_admin verify exited ${result.status}`)
}
const summary = JSON.parse(output)
if (!summary.identical) fail('the two disposable databases produced different catalogs')
const tables = summary.fingerprint.tables.length
const policies = summary.fingerprint.policies.length
const functions = summary.fingerprint.functions.length
console.log(`ok 1 - migrations apply twice with an identical catalog (${summary.migrations.length} files)`)
console.log(`ok 2 - catalog fingerprint covers ${tables} tables, ${policies} policies and ${functions} functions`)
console.log(`databases: ${summary.databases.join(', ')} (created and dropped)`)
