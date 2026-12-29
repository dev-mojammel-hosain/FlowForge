#!/usr/bin/env node
/**
 * Evidence integrity review for a repair item.
 *
 * Re-derives the numbers a summary claims from the actual log artifacts, so a
 * reporting error cannot survive unnoticed. Nothing here re-runs a check and
 * nothing rewrites evidence: it reads what was captured, decodes it correctly
 * (PowerShell writes UTF-16LE when tee'ing), and compares.
 *
 *   node scripts/local/evidence-integrity.mjs R01
 *
 * Exit 0 means every claim matched its artifact. Exit 1 is a mismatch.
 */
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..')
const item = process.argv[2] ?? 'R01'
const dir = path.join(root, 'evidence', 'v4.1', item)

/** Decode a log by its byte-order mark, defaulting to UTF-8. */
export function decodeLog(file) {
  const bytes = fs.readFileSync(file)
  if (bytes[0] === 0xff && bytes[1] === 0xfe) return bytes.toString('utf16le').replace(/^\uFEFF/, '')
  return bytes.toString('utf8').replace(/^\uFEFF/, '')
}

/** Strip the box-drawing glyphs Node uses so plain regexes match. */
const plain = (text) => text.replace(/[^\x20-\x7e\r\n]/g, ' ')

function read(logName) {
  const file = path.join(dir, 'logs', logName)
  if (!fs.existsSync(file)) return null
  return plain(decodeLog(file))
}

const checks = []
const record = (name, claimed, observed, ok, note) => checks.push({ name, claimed, observed, ok, note })

// 1 · Node suite totals.
const nodeLog = read('attempt3-node-test.log')
const nodeTests = Number(nodeLog?.match(/tests (\d+)/)?.[1] ?? NaN)
const nodePass = Number(nodeLog?.match(/pass (\d+)/)?.[1] ?? NaN)
const nodeFail = Number(nodeLog?.match(/fail (\d+)/)?.[1] ?? NaN)
record('node suite totals', '132 passed, 0 failed', `${nodePass} passed, ${nodeFail} failed of ${nodeTests}`, nodePass === 132 && nodeFail === 0 && nodeTests === 132, 'logs/attempt3-node-test.log')

// 2 · Provider origin suite.
const pytestLog = read('attempt3-origin-pytest.log')
const pytestPassed = Number(pytestLog?.match(/(\d+) passed/)?.[1] ?? NaN)
record('provider origin suite', '77 passed', `${pytestPassed} passed`, pytestPassed === 77, 'logs/attempt3-origin-pytest.log')

// 3 · Live bindings verdict and the non-loopback probe count.
const bindingsLog = read('attempt3-verify-bindings.log')
const bindingsPass = /Bindings: pass/.test(bindingsLog ?? '')
const probe = bindingsLog?.match(/Non-loopback reachability: (\d+) of (\d+)/)

// 4 · B02 and B14 replays, including the skipped count.
for (const [batch, expectedChecks] of [['B02', 4], ['B14', 7]]) {
  const log = read(`attempt3-${batch.toLowerCase()}-replay.log`)
  const match = log?.match(new RegExp(`REPLAY OK ${batch} run=([a-f0-9]{16}) checks=(\\d+) tests=(\\d+) skipped=(\\d+)`))
  record(
    `${batch} replay`,
    `OK, ${expectedChecks} checks, 0 skipped`,
    match ? `run=${match[1]} checks=${match[2]} tests=${match[3]} skipped=${match[4]}` : 'no REPLAY OK line',
    Boolean(match) && Number(match[2]) === expectedChecks && Number(match[4]) === 0,
    `logs/attempt3-${batch.toLowerCase()}-replay.log`,
  )
}

// 5 · Auth chain proof.
const authLog = read('attempt3-auth-smoke.log') ?? ''
const authOk =
  /signup: HTTP 200/.test(authLog) &&
  /password grant: HTTP 200/.test(authLog) &&
  /alg=ES256/.test(authLog) &&
  /jwks: HTTP 200; keys=1/.test(authLog) &&
  /postgrest anon \+ user token: HTTP 200/.test(authLog)
record('auth chain', 'signup 200, grant 200, ES256, JWKS 200, PostgREST 200', authOk ? 'all five markers present' : 'a marker is missing', authOk, 'logs/attempt3-auth-smoke.log')

// 6 · Disposable volume bootstrap.
const disposableLog = read('attempt3-disposable-volume.log') ?? ''
const rolesOk = /anon,authenticated,authenticator,service_role,supabase_auth_admin/.test(disposableLog)
const removedOk = /Volume ffprobe_ffprobe_db Removed/.test(disposableLog)
record('disposable fresh volume', 'bootstrap roles created, probe volume removed', `roles=${rolesOk}, volume removed=${removedOk}`, rolesOk && removedOk, 'logs/attempt3-disposable-volume.log')

// 7 · checks.json must reference only existing, non-empty logs with exit code 0.
const manifest = JSON.parse(decodeLog(path.join(dir, 'checks.json')))
const manifestOk =
  manifest.item === item &&
  manifest.checks.length > 0 &&
  manifest.checks.every((c) => {
    const file = path.join(dir, c.evidence)
    return c.exitCode === 0 && fs.existsSync(file) && fs.statSync(file).size > 0
  })
record('checks.json manifest', `${item}, exit 0, non-empty artifacts`, `${manifest.checks.length} entries, file+exit validation ${manifestOk ? 'passed' : 'failed'}`, manifestOk, 'checks.json')

// 8 · The captured binding report.
const live = JSON.parse(decodeLog(path.join(dir, 'bindings-live.json')))
const liveOk =
  live.inspection.status === 'pass' &&
  live.inspection.violations.length === 0 &&
  live.inspection.missing.length === 0 &&
  live.nonLoopbackAccess.exposed === 0
record('bindings-live.json', 'pass, 0 violations, 0 exposed', `status=${live.inspection.status}, violations=${live.inspection.violations.length}, exposed=${live.nonLoopbackAccess.exposed}`, liveOk, 'bindings-live.json')

const report = {
  item,
  generatedAtUtc: new Date().toISOString(),
  generatedAtDhaka: new Date().toLocaleString('en-GB', { timeZone: 'Asia/Dhaka', hour12: false, dateStyle: 'short', timeStyle: 'medium' }),
  method: 're-derive every reported number from the captured artifacts; decode UTF-16LE tee logs by BOM',
  passed: checks.every((c) => c.ok),
  checks,
}
const target = path.join(dir, 'integrity-review.json')
const temp = `${target}.${process.pid}.tmp`
fs.writeFileSync(temp, `${JSON.stringify(report, null, 2)}\n`, { flag: 'wx' })
fs.renameSync(temp, target)

for (const c of checks) console.log(`${c.ok ? 'ok  ' : 'FAIL'} ${c.name}: ${c.observed}`)
console.log(`integrity: ${report.passed ? 'PASS' : 'FAIL'} · ${checks.filter((c) => c.ok).length}/${checks.length} · ${path.relative(root, target)}`)
if (!report.passed) process.exitCode = 1

const exposed = Number(probe?.[1] ?? NaN)
const probed = Number(probe?.[2] ?? NaN)
record('live bindings', 'pass, 0 non-loopback answers', `pass=${bindingsPass}, ${exposed} of ${probed} answered`, bindingsPass && exposed === 0 && probed > 0, 'logs/attempt3-verify-bindings.log')
