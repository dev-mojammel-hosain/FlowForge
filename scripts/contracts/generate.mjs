#!/usr/bin/env node
/**
 * Deterministic contract generation and drift detection for B03.
 *
 *   node scripts/contracts/generate.mjs            verify snapshot and client
 *   node scripts/contracts/generate.mjs --write    regenerate both
 *
 * The snapshot is the FastAPI OpenAPI document rendered with sorted keys; the
 * client is that snapshot converted by the pinned openapi-typescript. Both
 * outputs are compared byte for byte (after LF normalization), so a stale
 * snapshot or a hand-edited generated file fails verification.
 */
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { spawnSync } from 'node:child_process'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..')
const apiDir = path.join(root, 'services', 'api')
const snapshotFile = path.join(root, 'packages', 'contracts', 'openapi', 'openapi.json')
const generatedFile = path.join(root, 'packages', 'contracts', 'src', 'generated', 'openapi.ts')
const pythonPath =
  process.platform === 'win32'
    ? path.join(apiDir, '.venv', 'Scripts', 'python.exe')
    : path.join(apiDir, '.venv', 'bin', 'python')
const cliPath = path.join(root, 'node_modules', 'openapi-typescript', 'bin', 'cli.js')

function fail(message) {
  console.error(`CONTRACTS FAIL: ${message}`)
  process.exit(1)
}

function run(command, args, cwd) {
  const result = spawnSync(command, args, {
    cwd,
    encoding: 'utf8',
    windowsHide: true,
    timeout: 120000,
    env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' },
  })
  if (result.error) fail(`${command} could not start: ${result.error.message}`)
  if (result.status !== 0) {
    const output = `${result.stdout ?? ''}\n${result.stderr ?? ''}`.trim().slice(-900)
    fail(`${command} ${args.join(' ')} exited ${result.status}: ${output}`)
  }
  return `${result.stdout ?? ''}${result.stderr ?? ''}`
}

const normalize = (text) => text.replace(/\r\n/g, '\n')

if (!existsSync(pythonPath)) {
  fail('the locked API environment is missing; create it with python -m venv services/api/.venv and install services/api/requirements.txt')
}
if (!existsSync(cliPath)) {
  fail('openapi-typescript is missing; run npm ci')
}

const work = mkdtempSync(path.join(os.tmpdir(), 'flowforge-contracts-'))
try {
  const rawSnapshot = path.join(work, 'openapi.json')
  run(pythonPath, ['-m', 'app.export_openapi', rawSnapshot], apiDir)
  const snapshot = normalize(readFileSync(rawSnapshot, 'utf8'))

  const renderedTypes = path.join(work, 'openapi.ts')
  run(process.execPath, [cliPath, rawSnapshot, '--output', renderedTypes], root)
  const types = normalize(readFileSync(renderedTypes, 'utf8'))

  if (process.argv.includes('--write')) {
    mkdirSync(path.dirname(snapshotFile), { recursive: true })
    mkdirSync(path.dirname(generatedFile), { recursive: true })
    writeFileSync(snapshotFile, snapshot, 'utf8')
    writeFileSync(generatedFile, types, 'utf8')
    console.log(`wrote ${path.relative(root, snapshotFile)} and ${path.relative(root, generatedFile)}`)
  } else {
    const drift = []
    if (!existsSync(snapshotFile)) drift.push(`${path.relative(root, snapshotFile)} is missing`)
    else if (normalize(readFileSync(snapshotFile, 'utf8')) !== snapshot) drift.push(`${path.relative(root, snapshotFile)} is stale`)
    if (!existsSync(generatedFile)) drift.push(`${path.relative(root, generatedFile)} is missing`)
    else if (normalize(readFileSync(generatedFile, 'utf8')) !== types) drift.push(`${path.relative(root, generatedFile)} is stale`)
    if (drift.length > 0) {
      console.error(`CONTRACTS FAIL: ${drift.join('; ')}`)
      console.error('Regenerate with: node scripts/contracts/generate.mjs --write')
      process.exit(1)
    }
    console.log('CONTRACTS OK: OpenAPI snapshot and typed client match the app')
  }
} finally {
  rmSync(work, { recursive: true, force: true })
}
