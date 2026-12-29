#!/usr/bin/env node
/**
 * Run the real pytest suite for the FastAPI boundary.
 *
 * The suite needs the local Postgres, so this command first ensures the local
 * Supabase stack is running (idempotent, via the B02 profile) and then runs the
 * locked virtual environment's pytest. A missing environment or database is an
 * actionable failure, never a skip.
 */
import { spawnSync } from 'node:child_process'
import os from 'node:os'
import path from 'node:path'
import { apiDir, ensureDatabase, fail, pythonPath, requirePython } from './lib.mjs'

requirePython()
const database = await ensureDatabase()
if (database.started) console.log('started the local Supabase stack for the API checks')
else console.log(`local database already ready (${database.detail})`)

// The observation pipeline writes derived frames and OCR text under the media
// root. A deep default pytest temp directory (...\pytest-of-<user>\pytest-104\
// test_ocr_pipeline_masks_text0\...) pushes those names past the 260-character
// Windows path limit, so the child gets a short, session-scoped base temp.
const args = ['-m', 'pytest', '-q']
// Optional pytest targets, so a batch can register one focused module as its own
// check as well as the whole suite: node scripts/api/run-tests.mjs tests/test_x.py
args.push(...process.argv.slice(2))
if (process.platform === 'win32') {
  args.push(`--basetemp=${path.join(os.tmpdir(), 'ffapi')}`)
}

const result = spawnSync(pythonPath, args, {
  cwd: apiDir,
  encoding: 'utf8',
  windowsHide: true,
  // R06 added the 10,001-window paging test, so the real suite needs more than
  // the original four minutes. The limit stays finite so a hung run still fails.
  timeout: 900000,
  env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' },
})
const output = `${result.stdout ?? ''}\n${result.stderr ?? ''}`.trim()
if (result.error) fail(`pytest could not start: ${result.error.message}`)
if (result.status !== 0) {
  console.error(output.slice(-4000))
  fail(`pytest exited ${result.status}`)
}
console.log(output.split('\n').slice(-6).join('\n'))
