// Inspect only an explicit inventory of local FlowForge container IDs.
// Uses Docker CLI templates to avoid collecting environment variables.
import { spawnSync } from 'node:child_process'
import { realpathSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

const assert = (ok, message) => { if (!ok) throw Error(message) }
const port = p => typeof p === 'string' && /^[1-9]\d{0,4}$/.test(p) && Number(p) <= 65535
function parseExpected(list) {
  assert(Array.isArray(list) && list.length > 0 && list.every(port) && new Set(list).size === list.length,
    'Provide unique expected TCP host ports from the current project profile.')
}
export function evaluate(containers, expected) {
  parseExpected(expected)
  assert(Array.isArray(containers) && containers.length > 0, 'No inventory to check.')
  const seen = new Set()
  const findings = []
  for (const [index, item] of containers.entries()) {
    assert(item?.running === true && typeof item.mode === 'string' && item.mode &&
      !['host', 'none'].includes(item.mode) && !item.mode.startsWith('container:'),
      'Stopped or unsupported container network. Verify the inventory and isolation.')
    assert(item.ports && typeof item.ports === 'object' && !Array.isArray(item.ports),
      'Missing or malformed ports. Refusing to treat absence as success.')
    for (const [source, mappings] of Object.entries(item.ports)) {
      const [inner, protocol, ...extra] = source.split('/')
      assert(port(inner) && ['tcp', 'udp', 'sctp'].includes(protocol) && !extra.length,
        'Unexpected container port key.')
      if (mappings === null) continue // An exposed port with no host publication.
      assert(Array.isArray(mappings) && mappings.length, 'Ambiguous port publication.')
      for (const entry of mappings) {
        assert(port(entry?.HostPort), 'Invalid host port.')
        const ip = entry.HostIp
        const local = ip === '127.0.0.1' || ip === '::1'
        if (local && protocol === 'tcp') seen.add(entry.HostPort)
        findings.push({ container: index + 1, source, hostPort: entry.HostPort,
          address: local ? ip : ['0.0.0.0', '::'].includes(ip) ? ip : 'other-or-unknown',
          allowed: local })
      }
    }
  }
  const missing = expected.filter(p => !seen.has(p))
  return { inventorySize: containers.length, findings, missing,
    passed: missing.length === 0 && findings.every(row => row.allowed) }
}
function runDocker(args) {
  const result = spawnSync('docker', args, { encoding: 'utf8', timeout: 10000, windowsHide: true,
    stdio: ['ignore', 'pipe', 'pipe'], maxBuffer: 512 * 1024 })
  assert(result.status === 0, 'Docker could not verify this inventory. Check the local context and container IDs.')
  return result.stdout.trim()
}
function inspect(ids) {
  assert(ids.length && ids.every(id => /^[a-f0-9]{12,64}$/.test(id)) && new Set(ids).size === ids.length,
    'Supply distinct local FlowForge container IDs from the current project.')
  const endpoint = process.env.DOCKER_HOST || runDocker(['context', 'inspect', '--format', '{{.Endpoints.docker.Host}}'])
  assert(/^(?:unix:\/\/\/[^\r\n]+|npipe:\/{4}\.\/pipe\/[A-Za-z0-9_.-]+)$/.test(endpoint),
    'Only a verified local Docker socket or Windows named pipe is supported.')
  const templ = '{"running":{{json .State.Running}},"mode":{{json .HostConfig.NetworkMode}},"ports":{{json .NetworkSettings.Ports}}}'
  const output = runDocker(['--host', endpoint, 'inspect', '--type=container', '--format', templ, ...ids])
  const rows = output.split(/\r?\n/)
  assert(rows.length === ids.length, 'Missing container output.')
  return rows.map(row => JSON.parse(row))
}
if (process.argv[1] && realpathSync(process.argv[1]) === realpathSync(fileURLToPath(import.meta.url))) {
  try {
    const [ports, ...ids] = process.argv.slice(2)
    const expected = (ports || '').split(',')
    parseExpected(expected)
    const report = evaluate(inspect(ids), expected)
    process.stdout.write(JSON.stringify(report, null, 2) + '\n')
    if (!report.passed) process.exitCode = 1
  } catch (error) {
    console.error(error instanceof SyntaxError ? 'Malformed Docker output.' : error.message)
    process.exitCode = 2
  }
}
