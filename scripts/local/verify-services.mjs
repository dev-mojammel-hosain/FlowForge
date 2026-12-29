/**
 * B02 live proof: real readiness and a real restart probe.
 *
 * This command refuses to pretend. It runs the doctor first, starts the local
 * Supabase stack and the persistent Temporal dev server, waits until both
 * answer on loopback, restarts both, and checks that the Temporal dev database
 * file is the same and did not shrink. It stops the services again unless
 * --keep is passed, then writes sanitized evidence next to the batch report.
 */
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { loadProfile } from './profile.mjs'
import { runDoctor } from './doctor.mjs'
import { probeSupabaseStack, probeTemporal } from './detect.mjs'
import { restartServices, startServices, statusServices, stopServices } from './services.mjs'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..')
const profile = loadProfile(process.env)

function fail(message) {
  console.error(`LIVE FAIL: ${message}`)
  process.exit(1)
}

async function waitClosed(label, probe, timeoutMs = 30000) {
  const deadline = Date.now() + timeoutMs
  let last = await probe()
  while (last.reachable && Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 500))
    last = await probe()
  }
  if (last.reachable) fail(`${label} still answers after stop (${last.detail})`)
}

const doctor = await runDoctor({ root })
const coreIssues = doctor.checks.filter((check) => check.group === 'core' && check.status === 'fail')
if (coreIssues.length > 0) {
  console.error('LIVE FAIL: core prerequisites are not ready.')
  for (const issue of coreIssues) {
    console.error(`  FAIL ${issue.id}: ${issue.detail}${issue.action ? ` → ${issue.action}` : ''}`)
  }
  console.error('Install the missing tools per docs/local-setup.md, then re-run npm run verify -- B02')
  process.exit(1)
}

const started = await startServices({ root })
const before = await statusServices({ root })
if (!before.temporal.reachable) fail(`Temporal did not answer after start (${before.temporal.detail})`)
if (!before.supabase.reachable) fail(`Supabase did not answer after start (${before.supabase.detail})`)
if (!before.temporal.dbExists) fail(`Temporal dev database was not created at ${before.temporal.dbFile}`)

const dbBytesBefore = before.temporal.dbBytes
const restarted = await restartServices({ root })
const after = await statusServices({ root })
if (!after.temporal.reachable) fail(`Temporal did not answer after the restart (${after.temporal.detail})`)
if (!after.supabase.reachable) fail(`Supabase did not answer after the restart (${after.supabase.detail})`)
if (!after.temporal.dbExists) fail('Temporal dev database disappeared across the restart; persistence is not proven')
if (after.temporal.dbBytes < dbBytesBefore) fail('Temporal dev database shrank across the restart; persistence is not proven')

const keep = process.argv.includes('--keep')
if (!keep) {
  await stopServices({ root, quiet: true })
  await waitClosed('Temporal', () => probeTemporal(profile))
  await waitClosed('Supabase', () => probeSupabaseStack(profile))
}

const evidenceDir = path.join(root, 'evidence', 'B02')
fs.mkdirSync(evidenceDir, { recursive: true })
const report = {
  batch: 'B02',
  generatedAt: new Date().toISOString(),
  profile: profile.name,
  host: profile.host,
  doctor: {
    ok: doctor.ok,
    counts: doctor.counts,
    checks: doctor.checks.map(({ id, group, status }) => ({ id, group, status })),
  },
  started: started.started,
  restarted: restarted.started,
  temporal: {
    reachableAfterStart: before.temporal.reachable,
    reachableAfterRestart: after.temporal.reachable,
    dbFile: path.relative(root, after.temporal.dbFile).replaceAll('\\', '/'),
    dbBytesBefore,
    dbBytesAfter: after.temporal.dbBytes,
    persistent: after.temporal.dbExists && after.temporal.dbBytes >= dbBytesBefore,
  },
  supabase: {
    reachableAfterStart: before.supabase.reachable,
    reachableAfterRestart: after.supabase.reachable,
  },
  stopped: !keep,
}
const target = path.join(evidenceDir, 'live-services.json')
const temp = `${target}.${process.pid}.tmp`
fs.writeFileSync(temp, `${JSON.stringify(report, null, 2)}\n`, { flag: 'wx' })
fs.renameSync(temp, target)

console.log(`LIVE PASS: Temporal and Supabase answered after start and restart; dev database ${dbBytesBefore} → ${after.temporal.dbBytes} bytes`)
console.log(`Evidence: evidence/B02/live-services.json`)
