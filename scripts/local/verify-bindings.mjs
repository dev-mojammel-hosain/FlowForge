/**
 * R01 live binding proof (A4-01).
 *
 * Read-only. Inspects the real project containers, probes the loopback gateway,
 * and tests the same project ports through this machine's own non-loopback IPv4
 * addresses. Nothing is started, stopped or reconfigured, and nothing is probed
 * on another machine. Only addresses and ports are recorded, never a token, an
 * environment variable or a connection string.
 *
 *   node scripts/local/verify-bindings.mjs
 *
 * Exit 0 means every published port is loopback only and no non-loopback address
 * answered. Exit 1 is a real violation. Exit 2 means the inspection was
 * incomplete, which is never reported as a pass.
 */
import fs from 'node:fs'
import net from 'node:net'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { loadProfile, supabasePublishedPorts } from './profile.mjs'
import { inspectProjectPublications } from './bindings.mjs'
import { probeSupabaseStack } from './detect.mjs'
import { readSupabaseProjectId } from './services.mjs'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..')
const profile = loadProfile(process.env)
const evidenceDir = path.join(root, 'evidence', 'v4.1', 'R01')

function fail(message, code = 1) {
  console.error(`BINDINGS ${code === 2 ? 'INCOMPLETE' : 'FAIL'}: ${message}`)
  process.exit(code)
}

/** One TCP connect attempt with a short timeout; no payload is ever sent. */
function probe(host, port, timeoutMs = 2000) {
  return new Promise((resolve) => {
    const socket = net.connect({ host, port })
    let settled = false
    const finish = (value) => {
      if (settled) return
      settled = true
      socket.destroy()
      resolve(value)
    }
    socket.setTimeout(timeoutMs)
    socket.once('connect', () => finish('open'))
    socket.once('timeout', () => finish('timeout'))
    socket.once('error', (error) => finish(error.code === 'ECONNREFUSED' ? 'refused' : String(error.code ?? 'error')))
  })
}

/** Every usable non-loopback IPv4 address on this machine, with its interface. */
function localAddresses() {
  const found = []
  for (const [name, addresses] of Object.entries(os.networkInterfaces())) {
    for (const address of addresses ?? []) {
      if (address.family !== 'IPv4' || address.internal) continue
      if (address.address.startsWith('169.254.')) continue
      if (address.address.startsWith('127.')) continue
      found.push({ interface: name, address: address.address })
    }
  }
  return found
}

const projectId = readSupabaseProjectId(root)
if (!projectId) fail('the Supabase project id could not be read from supabase/config.jsonc', 2)

const expectedPorts = supabasePublishedPorts(profile)
const report = inspectProjectPublications({ projectId, expectedPorts })
const health = await probeSupabaseStack(profile)
const addresses = localAddresses()

const negative = []
for (const entry of addresses) {
  for (const port of expectedPorts) {
    negative.push({ via: entry.interface, address: entry.address, port, result: await probe(entry.address, port) })
  }
}
const exposedRows = negative.filter((row) => row.result === 'open')

const evidence = {
  item: 'R01',
  defect: 'A4-01',
  generatedAt: new Date().toISOString(),
  profile: profile.name,
  host: profile.host,
  projectId,
  expectedPorts,
  inspection: {
    status: report.status,
    reason: report.reason ?? null,
    containers: report.containers ?? 0,
    violations: report.violations ?? [],
    missing: report.missing ?? [],
    // A sanitized table only: container name, container port, host port, address.
    findings: (report.findings ?? []).map(({ container, source, hostPort, address, allowed }) => ({
      container,
      source,
      hostPort,
      address,
      allowed,
    })),
  },
  loopbackGateway: { reachable: health.reachable, detail: health.detail },
  nonLoopbackAccess: {
    interfaces: addresses.map((entry) => entry.interface),
    probes: negative,
    exposed: exposedRows.length,
  },
}

fs.mkdirSync(evidenceDir, { recursive: true })
const target = path.join(evidenceDir, 'bindings-live.json')
const temp = `${target}.${process.pid}.tmp`
fs.writeFileSync(temp, `${JSON.stringify(evidence, null, 2)}\n`, { flag: 'wx' })
fs.renameSync(temp, target)

console.log(`Bindings: ${report.status}${report.reason ? ` (${report.reason})` : ''}`)
if (report.findings?.length) {
  for (const row of report.findings) {
    console.log(`  ${row.allowed ? 'ok  ' : 'FAIL'} ${row.hostPort} ${row.address} ← ${row.container} ${row.source}`)
  }
}
if (negative.length === 0) console.log('Non-loopback reachability: no local non-loopback IPv4 address to test')
else console.log(`Non-loopback reachability: ${exposedRows.length} of ${negative.length} probe(s) answered`)
console.log(`Evidence: evidence/v4.1/R01/bindings-live.json`)

if (report.status === 'unverifiable') fail(report.reason ?? 'the inspection was incomplete', 2)
if (report.status !== 'pass') fail('published project ports are reachable outside loopback')
if (exposedRows.length > 0) fail('a project port answered on a non-loopback address')
