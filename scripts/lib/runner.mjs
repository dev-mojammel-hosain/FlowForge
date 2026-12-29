/**
 * FlowForge verification runner.
 *
 * Reads one ledger row, requires a live run token, executes the registered real
 * commands with checked exit status, refuses skipped tests and a changed token,
 * and publishes evidence/Bnn/verification.json atomically on success only.
 *
 * The runner never edits FLOWFORGE.md. Checking off a batch is the controller's
 * job, and a stale success is deleted before any check starts.
 */
import { spawnSync } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { parseRow, readLedger, requireActive, requireDone } from './ledger.mjs'
import { assertCheckShape } from './registry.mjs'

// The real API suite now takes about nine minutes on this workstation (B17 added
// the scenario tests and B18 the simulation tests), so a five minute ceiling
// would time out a healthy run. The limit stays finite: a hung check still fails.
const DEFAULT_TIMEOUT_MS = 900000

/** Treat "node" as the current executable so the runner is shell- and OS-agnostic. */
function resolveCommand(command) {
  return command === 'node' ? process.execPath : command
}

/** Read Node's TAP reporter output without trusting a single summary line. */
export function parseTap(stdout) {
  const lines = String(stdout ?? '').split(/\r?\n/)
  const summary = (label) => {
    const hit = lines.filter((line) => new RegExp(`^#\\s*${label}\\s+(\\d+)$`).test(line)).pop()
    return hit ? Number(hit.match(new RegExp(`^#\\s*${label}\\s+(\\d+)$`))[1]) : null
  }
  const okLines = lines.filter((line) => /^ok \d+ - /.test(line))
  const skipMarks = lines.filter((line) => /^ok \d+ - .*#\s*SKIP\b/.test(line) || /^#\s*SKIP\b/.test(line))
  const tests = summary('tests')
  const skipped = summary('skipped')
  return {
    testsRun: tests ?? okLines.length,
    skipped: Math.max(skipped ?? 0, skipMarks.length),
    failed: summary('fail') ?? lines.filter((line) => /^not ok \d+ - /.test(line)).length,
  }
}

/** Run one registered check and capture its real result. */
function runCheck(root, check, timeoutMs) {
  const startedAt = Date.now()
  // A check must never inherit a parent test-runner context: Node would swap the
  // child to its serialized child reporter, hiding TAP results and skipped tests.
  const env = { ...process.env }
  delete env.NODE_TEST_CONTEXT
  delete env.NODE_TEST_ISOLATION
  const result = spawnSync(resolveCommand(check.command), check.args, {
    cwd: root,
    encoding: 'utf8',
    timeout: timeoutMs,
    windowsHide: true,
    maxBuffer: 16 * 1024 * 1024,
    env,
  })
  const stdout = result.stdout ?? ''
  const stderr = result.stderr ?? ''
  const tap = parseTap(stdout + '\n' + stderr)
  const exitCode = typeof result.status === 'number' ? result.status : 1
  return {
    name: check.name.trim(),
    assertions: check.assertions.map((assertion) => String(assertion).trim()).filter(Boolean),
    command: [check.command, ...check.args].join(' '),
    exitCode,
    testsRun: tap.testsRun,
    failed: tap.failed,
    skipped: tap.skipped,
    durationMs: Date.now() - startedAt,
    signal: result.signal ?? null,
    timedOut: Boolean(result.error && result.error.code === 'ETIMEDOUT'),
    outputTail: (stdout + stderr).trim().slice(-1200),
  }
}

/** Publish only on success, and never leave a half-written report behind. */
function writeReportAtomically(dir, report) {
  fs.mkdirSync(dir, { recursive: true })
  const target = path.join(dir, 'verification.json')
  const temp = path.join(dir, `.verification.${randomBytes(6).toString('hex')}.tmp`)
  fs.writeFileSync(temp, JSON.stringify(report, null, 2) + '\n', { flag: 'wx' })
  fs.renameSync(temp, target)
  return target
}

/**
 * Run a batch.
 *
 * @param {object} options
 * @param {string} options.root workspace root holding FLOWFORGE.md
 * @param {string} options.id batch ID such as "B01"
 * @param {"verify"|"check"} [options.mode] verify publishes evidence, check replays
 * @param {Array} options.checks registered checks for this batch
 * @param {number} [options.timeoutMs] per-check timeout
 */
export function runBatch({ root, id, mode = 'verify', checks, timeoutMs = DEFAULT_TIMEOUT_MS }) {
  if (mode !== 'verify' && mode !== 'check') throw new Error(`Unknown mode: ${mode}`)
  const ledger = readLedger(root)
  const row = parseRow(ledger.text, id)
  const closing = mode === 'verify' ? requireActive(row) : requireDone(row)

  if (!Array.isArray(checks) || checks.length === 0) throw new Error(`No checks registered for ${id}`)
  checks.forEach((check, index) => assertCheckShape(id, check, index))

  const evidenceDir = path.join(root, 'evidence', id)
  const reportFile = path.join(evidenceDir, 'verification.json')

  // Invalidate any stale success first: a crash must never leave an old pass.
  if (mode === 'verify') fs.rmSync(reportFile, { force: true })

  const results = checks.map((check) => runCheck(root, check, timeoutMs))

  // Read the run token again before publication.
  const current = parseRow(readLedger(root).text, id)
  if (current.token !== closing.token) {
    throw new Error(`Run token changed during verification for ${id}; refusing to publish a stale success`)
  }

  const broken = results.filter((result) => result.exitCode !== 0)
  if (broken.length > 0) {
    const detail = broken.map((r) => `${r.name} (exit ${r.exitCode}${r.timedOut ? ', timed out' : ''})`).join('; ')
    throw new Error(`Check failed: ${detail}`)
  }
  const skipped = results.filter((result) => result.skipped > 0)
  if (skipped.length > 0) {
    const detail = skipped.map((r) => `${r.name} (${r.skipped} skipped)`).join('; ')
    throw new Error(`Required test was skipped: ${detail}`)
  }

  const report = {
    batch: id,
    run: closing.token,
    passed: true,
    state: current.state,
    mode,
    checkedAt: new Date().toISOString(),
    checks: results.map(({ outputTail, ...rest }) => rest),
    totals: {
      checks: results.length,
      testsRun: results.reduce((sum, result) => sum + result.testsRun, 0),
      skipped: results.reduce((sum, result) => sum + result.skipped, 0),
      durationMs: results.reduce((sum, result) => sum + result.durationMs, 0),
    },
  }

  if (mode === 'verify') writeReportAtomically(evidenceDir, report)
  return report
}
