/**
 * Loopback publication policy for the local Supabase stack (R01 · A4-01).
 *
 * The LOCAL_ZERO profile may not publish a project port on a public interface.
 * This module reads only the running state, the network mode and the port table
 * of an explicit container inventory. It never reads environment variables,
 * mount data or connection strings, so nothing secret can reach evidence.
 *
 * Absence is never success. A stopped container, a host or container network
 * mode, a missing port table, an empty or wildcard host address, an unknown
 * address or a missing expected TCP port all fail closed. The evaluator is pure
 * so the doctor, the start guard and the tests share one policy.
 */
import { spawnSync } from 'node:child_process'

/** Addresses an engine may report for a loopback-only publication. */
export const LOOPBACK_HOSTS = Object.freeze(new Set(['127.0.0.1', '::1']))
/** Wildcard addresses: published on every interface, including the LAN. */
export const WILDCARD_HOSTS = Object.freeze(new Set(['0.0.0.0', '::', '[::]']))
/** Network modes that never publish a containable host port. */
export const UNSAFE_MODES = Object.freeze(new Set(['host', 'none']))

/** The label the Supabase CLI puts on every container of one project. */
export function projectFilter(projectId) {
  if (typeof projectId !== 'string' || !/^[A-Za-z0-9_.-]{1,64}$/.test(projectId)) {
    throw new Error('projectId must be the local Supabase project id')
  }
  return `label=com.supabase.cli.project=${projectId}`
}

function hostPort(value) {
  return typeof value === 'string' && /^[1-9]\d{0,4}$/.test(value) && Number(value) <= 65535
}

function expect(ok, reason) {
  if (!ok) throw new Error(reason)
}

/**
 * Decide whether an inventory publishes only loopback addresses.
 *
 * @param {Array} containers rows shaped `{name, running, mode, ports}`
 * @param {string[]} expectedPorts every TCP host port the profile requires
 * @returns {{containers:number, findings:Array, missing:string[], violations:Array, passed:boolean}}
 */
export function evaluatePublications(containers, expectedPorts) {
  expect(
    Array.isArray(expectedPorts) &&
      expectedPorts.length > 0 &&
      expectedPorts.every((port) => hostPort(port)) &&
      new Set(expectedPorts).size === expectedPorts.length,
    'Provide unique expected TCP host ports from the local profile.',
  )
  expect(Array.isArray(containers) && containers.length > 0, 'No running project containers to inspect.')
  const loopbackTcp = new Set()
  const findings = []
  const violations = []
  for (const [index, item] of containers.entries()) {
    const name = typeof item?.name === 'string' && item.name ? item.name : `container ${index + 1}`
    expect(item?.running === true, `The inspected container ${name} is not running; refusing to treat that as contained.`)
    expect(
      typeof item?.mode === 'string' && item.mode && !UNSAFE_MODES.has(item.mode) && !item.mode.startsWith('container:'),
      `The inspected container ${name} uses an uncontainable network mode.`,
    )
    expect(
      item?.ports && typeof item.ports === 'object' && !Array.isArray(item.ports),
      `The inspected container ${name} reported no port table; absence is never success.`,
    )
    for (const [source, mappings] of Object.entries(item.ports)) {
      const [inner, protocol, ...rest] = String(source).split('/')
      expect(hostPort(inner) && ['tcp', 'udp', 'sctp'].includes(protocol) && rest.length === 0, 'Unexpected container port key.')
      if (mappings === null) continue // Declared container port without a host publication.
      expect(Array.isArray(mappings) && mappings.length > 0, `Ambiguous publication for ${source}.`)
      for (const entry of mappings) {
        expect(hostPort(entry?.HostPort), `Invalid host port for ${source}.`)
        const address = entry.HostIp
        const loopback = LOOPBACK_HOSTS.has(address)
        const finding = {
          container: name,
          source,
          hostPort: entry.HostPort,
          address:
            loopback || WILDCARD_HOSTS.has(address)
              ? address
              : typeof address === 'string' && address.startsWith('127.')
                ? address
                : 'other-or-unknown',
          allowed: loopback,
        }
        findings.push(finding)
        if (!loopback) violations.push(finding)
        else if (protocol === 'tcp') loopbackTcp.add(entry.HostPort)
      }
    }
  }
  const missing = expectedPorts.filter((port) => !loopbackTcp.has(port))
  return {
    containers: containers.length,
    findings,
    missing,
    violations,
    passed: missing.length === 0 && violations.length === 0,
  }
}

/** Parse the inspect template rows, refusing a short or malformed answer. */
export function parseInventory(rows, expected) {
  expect(Array.isArray(rows) && rows.length === expected, 'Missing container output.')
  return rows.map((row) => {
    const parsed = JSON.parse(row)
    return {
      name: typeof parsed.name === 'string' ? parsed.name.replace(/^\//, '') : null,
      running: parsed.running,
      mode: parsed.mode,
      ports: parsed.ports,
    }
  })
}

const INSPECT_TEMPLATE =
  '{"name":{{json .Name}},"running":{{json .State.Running}},"mode":{{json .HostConfig.NetworkMode}},"ports":{{json .NetworkSettings.Ports}}}'

function defaultRunDocker(args) {
  return spawnSync('docker', args, {
    encoding: 'utf8',
    timeout: 15000,
    windowsHide: true,
    stdio: ['ignore', 'pipe', 'pipe'],
    maxBuffer: 1024 * 1024,
  })
}

/** Only a local named pipe or unix socket is a supported Docker endpoint. */
export function assertLocalEndpoint(endpoint) {
  expect(
    typeof endpoint === 'string' && /^(?:unix:\/\/\/[^\r\n]+|npipe:\/{4}\.\/pipe\/[A-Za-z0-9_.-]+)$/.test(endpoint),
    'Only a verified local Docker socket or Windows named pipe is supported.',
  )
  return endpoint
}

/**
 * Inspect the running containers of one project.
 *
 * Returns `{status: 'pass'|'violation'|'unverifiable', ...}` and never throws for
 * a host problem, so the doctor can report an actionable row and the start guard
 * can refuse without masking the cause. A local-only Docker endpoint is required.
 */
export function inspectProjectPublications(options) {
  const { projectId, expectedPorts } = options
  const run = options.runDocker ?? defaultRunDocker
  const endpoint = options.endpoint ?? process.env.DOCKER_HOST
  const unverifiable = (reason) => ({ status: 'unverifiable', reason, findings: [], missing: [], violations: [] })
  try {
    const base = []
    if (endpoint) base.push('--host', assertLocalEndpoint(endpoint))
    else {
      const host = run(['context', 'inspect', '--format', '{{.Endpoints.docker.Host}}'])
      if (host?.status !== 0) return unverifiable('the Docker context could not be read')
      base.push('--host', assertLocalEndpoint(String(host.stdout ?? '').trim()))
    }
    const listed = run([...base, 'ps', '-q', '--filter', projectFilter(projectId)])
    if (listed?.status !== 0) return unverifiable('the project containers could not be listed')
    const ids = String(listed.stdout ?? '')
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean)
    if (ids.length === 0) return unverifiable('the local stack is not running')
    if (!ids.every((id) => /^[a-f0-9]{12,64}$/.test(id)) || new Set(ids).size !== ids.length) {
      return unverifiable('the container inventory was malformed')
    }
    const inspected = run([...base, 'inspect', '--type=container', '--format', INSPECT_TEMPLATE, ...ids])
    if (inspected?.status !== 0) return unverifiable('the container bindings could not be inspected')
    let containers
    try {
      containers = parseInventory(
        String(inspected.stdout ?? '')
          .split(/\r?\n/)
          .map((line) => line.trim())
          .filter(Boolean),
        ids.length,
      )
    } catch (error) {
      return unverifiable(error instanceof SyntaxError ? 'malformed Docker output' : error.message)
    }
    try {
      const report = evaluatePublications(containers, expectedPorts)
      return { status: report.passed ? 'pass' : 'violation', ...report }
    } catch (error) {
      return unverifiable(error.message)
    }
  } catch (error) {
    return unverifiable(error.message)
  }
}
