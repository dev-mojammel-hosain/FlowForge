/**
 * FlowForge local doctor.
 *
 * Idempotent, read-only preflight for LOCAL_ZERO: it inspects the real host,
 * never starts a service and never resets a database. Core problems exit 1 with
 * an install or fix action; deferred tools (media, local inference) only warn so
 * their owning batch stays in control.
 *
 *   npm run doctor            human report
 *   npm run doctor -- --json  the same result as JSON
 */
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { loadProfile, portEntries } from './profile.mjs'
import { verifyBindings } from './services.mjs'
import {
  checkPortFree,
  diskFree,
  fetchStatus,
  probeCommand,
  probeDockerDaemon,
  probeSupabaseStack,
  compareVersions,
} from './detect.mjs'

const GB = 1024 ** 3

/** One check row. `group` keeps core failures apart from deferred tooling. */
function row(id, label, group, status, detail, action) {
  return { id, label, group, status, detail, ...(action ? { action } : {}) }
}

function formatGb(bytes) {
  return `${(bytes / GB).toFixed(1)} GB`
}

/** Check one command tool against its pin, honouring its group's urgency. */
function inspectTool(tool, deps, pins) {
  const probe = deps.probe(tool.command, tool.versionArgs)
  const pin = pins[tool.id] ?? {}
  if (!probe.found) {
    if (tool.group === 'core') {
      return row(tool.id, tool.label, 'core', 'fail', `missing (${probe.detail})`, `Install: ${tool.install}`)
    }
    return row(
      tool.id,
      tool.label,
      tool.group,
      'defer',
      `not installed; needed by ${tool.neededBy}`,
      `Install when that batch starts: ${tool.install}`,
    )
  }
  if (pin.minimum && probe.version && compareVersions(probe.version, pin.minimum) < 0) {
    const action = `Upgrade to ${pin.minimum} or newer: ${tool.install}`
    return row(tool.id, tool.label, tool.group, tool.group === 'core' ? 'fail' : 'warn', `version ${probe.version} is older than ${pin.minimum}`, action)
  }
  return row(tool.id, tool.label, tool.group, 'pass', `version ${probe.version ?? 'unknown'}${pin.minimum ? ` (minimum ${pin.minimum})` : ''}`)
}

/** Node and npm are pinned by the workspace manifest, so check them directly. */
function inspectRuntime(deps, pins) {
  const rows = []
  const nodeVersion = deps.nodeVersion
  const nodeOk = compareVersions(nodeVersion, '24.0.0') >= 0 && compareVersions(nodeVersion, '25.0.0') < 0
  rows.push(
    nodeOk
      ? row('node', 'Node.js', 'core', 'pass', `version ${nodeVersion} (pin ${pins.node.range})`)
      : row('node', 'Node.js', 'core', 'fail', `version ${nodeVersion} is outside ${pins.node.range}`, 'Install Node.js 24 LTS; the workspace manifest pins it'),
  )

  const npm = deps.probe('npm', ['--version'])
  if (!npm.found) {
    rows.push(row('npm', 'npm', 'core', 'fail', `missing (${npm.detail})`, 'Install npm 11 with Node.js 24 LTS'))
  } else if (npm.version && (compareVersions(npm.version, '11.0.0') < 0 || compareVersions(npm.version, '12.0.0') >= 0)) {
    rows.push(row('npm', 'npm', 'core', 'fail', `version ${npm.version} is outside ${pins.npm.range}`, 'Use the npm that ships with Node.js 24 LTS'))
  } else {
    rows.push(row('npm', 'npm', 'core', 'pass', `version ${npm.version ?? 'unknown'} (pin ${pins.npm.range})`))
  }
  return rows
}

/** All declared loopback ports must be bindable before a start is attempted. */
async function inspectPorts(profile, deps) {
  const entries = portEntries(profile).filter((entry) => entry.key !== 'optionalModel')
  const results = []
  for (const entry of entries) {
    const result = await deps.portFree(entry.host, entry.port, profile.thresholds.probeTimeoutMs)
    results.push({ ...entry, ...result })
  }
  const busy = results.filter((entry) => !entry.free)
  if (busy.length === 0) {
    return row('ports', 'Loopback service ports', 'core', 'pass', `${results.length} ports bindable on ${profile.host}`)
  }
  const detail = busy.map((entry) => `${entry.port} ${entry.reason}`).join('; ')
  const action =
    'Free the port or override it with FFLOCAL_PORT_* in .env (supabase/config.jsonc or config.toml must match the Supabase ports)'
  return row('ports', 'Loopback service ports', 'core', 'fail', detail, action)
}

/** Disk space is measured, never assumed, and reported even when it is fine. */
function inspectDisk(root, profile, deps) {
  const disk = deps.disk(root)
  if (!disk.measured) {
    return {
      row: row('disk', 'Free disk space', 'core', 'warn', `could not be measured (${disk.reason})`, 'Check free space on the workspace volume manually'),
      disk,
    }
  }
  const freeGb = disk.freeBytes / GB
  const detail = `${formatGb(disk.freeBytes)} free of ${formatGb(disk.totalBytes)} (threshold ${profile.thresholds.diskFailGb} GB)`
  if (freeGb < profile.thresholds.diskFailGb) {
    return {
      row: row('disk', 'Free disk space', 'core', 'fail', detail, 'Free disk space before starting containers and the Temporal dev database'),
      disk,
    }
  }
  if (freeGb < profile.thresholds.diskWarnGb) {
    return {
      row: row('disk', 'Free disk space', 'core', 'warn', detail, `Keep at least ${profile.thresholds.diskWarnGb} GB free for container images and media`),
      disk,
    }
  }
  return { row: row('disk', 'Free disk space', 'core', 'pass', detail), disk }
}

/** The local Postgres extensions arrive with the Supabase image, not npm. */
async function inspectLocalPostgres(profile, deps) {
  const docker = deps.docker()
  if (!docker.found || !docker.reachable) {
    return row(
      'postgres',
      'Local PostgreSQL with extensions',
      'core',
      'fail',
      docker.found ? 'Docker CLI present but the daemon is not answering' : 'Docker runtime is missing',
      'Start the Docker daemon, then run: npm run services:start (Supabase ships pgvector and pgcrypto in its local image)',
    )
  }
  const stack = await deps.supabaseStack(profile)
  if (!stack.reachable) {
    return row(
      'postgres',
      'Local PostgreSQL with extensions',
      'core',
      'warn',
      `stack not running yet (${stack.detail})`,
      'Run npm run services:start; B12 creates the vector extension when it first needs embeddings',
    )
  }
  return row('postgres', 'Local PostgreSQL with extensions', 'core', 'pass', stack.detail)
}

/** Optional local inference must never fail the preflight or be invented. */
async function inspectOptionalModel(profile, deps) {
  const result = await deps.fetchStatus(`${profile.optionalModelUrl}/api/tags`, profile.thresholds.probeTimeoutMs)
  if (result.reachable) {
    return row('optionalModel', 'Optional local model API', 'inference', 'pass', `reachable on ${profile.optionalModelUrl} (HTTP ${result.status})`)
  }
  return row(
    'optionalModel',
    'Optional local model API',
    'inference',
    'defer',
    `unavailable on ${profile.optionalModelUrl} (${result.reason ?? 'no response'})`,
    'Optional until B12; the app must degrade with a real message instead of inventing a result',
  )
}

/**
 * Published ports must stay on loopback. This reads the live container bindings
 * and never starts, stops or reconfigures anything (R01 · A4-01).
 */
async function inspectPublication(profile, root, deps) {
  const report = await deps.publications(root, profile)
  if (report.status === 'pass') {
    return row(
      'bindings',
      'Loopback container publication',
      'core',
      'pass',
      `${report.findings.length} published address row(s) are loopback only across ${report.containers ?? 'the'} project container(s)`,
    )
  }
  if (report.status === 'unverifiable') {
    const idle = /not running/.test(String(report.reason ?? ''))
    return row(
      'bindings',
      'Loopback container publication',
      'core',
      idle ? 'defer' : 'fail',
      idle ? 'the local stack is not running; the bindings are verified on start' : `could not be verified (${report.reason})`,
      'Run npm run services:start, then npm run services:status to inspect the real bindings',
    )
  }
  const violations = report.violations.map((item) => `${item.hostPort} on ${item.address}`).join('; ')
  const missing = report.missing.length ? `; no loopback TCP publication for ${report.missing.join(', ')}` : ''
  return row(
    'bindings',
    'Loopback container publication',
    'core',
    'fail',
    `${violations}${missing}`,
    'See docs/local-setup.md (Loopback publication): the engine must honour the loopback default binding before the stack may run',
  )
}

/**
 * Run every preflight check. All host access comes through `deps`, so tests can
 * prove each failure mode without touching a real service.
 */
export async function runDoctor(options = {}) {
  const root = options.root ?? process.cwd()
  const profile = options.profile ?? loadProfile(options.env ?? process.env)
  const deps = {
    probe: options.probe ?? probeCommand,
    docker: options.docker ?? (() => probeDockerDaemon({ probe: options.probe ?? probeCommand })),
    supabaseStack: options.supabaseStack ?? probeSupabaseStack,
    portFree: options.portFree ?? checkPortFree,
    disk: options.disk ?? diskFree,
    fetchStatus: options.fetchStatus ?? fetchStatus,
    nodeVersion: options.nodeVersion ?? process.versions.node,
    publications: options.publications ?? ((rootDir, profile) => verifyBindings({ root: rootDir, profile })),
  }

  const checks = []
  checks.push(...inspectRuntime(deps, profile.pins))
  for (const tool of profile.tools) {
    if (tool.id === 'docker') {
      const docker = deps.docker()
      if (!docker.found) {
        checks.push(row('docker', tool.label, 'core', 'fail', `missing (${docker.detail})`, `Install: ${tool.install}`))
      } else if (!docker.reachable) {
        checks.push(row('docker', tool.label, 'core', 'fail', `CLI ${docker.version ?? 'present'} but the daemon is not answering`, 'Start Docker Desktop (or the compatible runtime) and re-run npm run doctor'))
      } else {
        checks.push(row('docker', tool.label, 'core', 'pass', `CLI ${docker.version ?? 'unknown'}, daemon reachable`))
      }
    } else {
      checks.push(inspectTool(tool, deps, profile.pins))
    }
  }
  checks.push(await inspectPorts(profile, deps))
  checks.push(await inspectLocalPostgres(profile, deps))
  checks.push(await inspectPublication(profile, root, deps))
  const disk = inspectDisk(root, profile, deps)
  checks.push(disk.row)
  checks.push(await inspectOptionalModel(profile, deps))

  const counts = { pass: 0, warn: 0, fail: 0, defer: 0 }
  for (const check of checks) counts[check.status] += 1
  return {
    profile: profile.name,
    host: profile.host,
    generatedAt: new Date().toISOString(),
    ok: counts.fail === 0,
    counts,
    checks,
    disk: {
      measured: disk.disk.measured,
      freeBytes: disk.disk.freeBytes,
      totalBytes: disk.disk.totalBytes,
    },
  }
}

const marks = { pass: 'PASS', warn: 'WARN', fail: 'FAIL', defer: 'DEFER' }

function printReport(report) {
  console.log(`FlowForge local doctor · ${report.profile} · ${report.host} only · ${report.generatedAt}`)
  for (const check of report.checks) {
    console.log(`${marks[check.status]}  ${check.id.padEnd(13)} ${check.detail}`)
    if (check.action) console.log(`      → ${check.action}`)
  }
  const { pass, warn, fail, defer } = report.counts
  console.log(`\n${pass} pass · ${warn} warn · ${fail} fail · ${defer} deferred`)
  console.log(fail === 0 ? 'Core prerequisites look ready. Next: npm run services:start' : 'Fix the FAIL lines, then re-run: npm run doctor')
}

async function main() {
  const argv = process.argv.slice(2)
  const asJson = argv.includes('--json')
  const rootFlag = argv.findIndex((arg) => arg === '--root')
  const root = rootFlag >= 0 ? argv[rootFlag + 1] : process.cwd()
  try {
    const report = await runDoctor({ root })
    if (asJson) console.log(JSON.stringify(report, null, 2))
    else printReport(report)
    process.exitCode = report.ok ? 0 : 1
  } catch (error) {
    console.error(`Doctor failed: ${error.message}`)
    process.exitCode = 2
  }
}

const invokedDirectly = process.argv[1] ? path.resolve(process.argv[1]) === fileURLToPath(import.meta.url) : false
if (invokedDirectly) await main()
