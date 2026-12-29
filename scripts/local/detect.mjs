/**
 * Real host probes used by the local doctor and the service scripts.
 *
 * Every function here touches the actual machine: PATH lookups, TCP binds,
 * loopback HTTP and the filesystem. Nothing is mocked in this module; tests
 * inject fakes at the call sites instead so no fixture can pretend a tool was
 * present.
 */
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import net from 'node:net'

/** First dotted version in the output, or null when the tool printed none. */
export function extractVersion(output) {
  const match = String(output ?? '').match(/(\d+)\.(\d+)(?:\.(\d+))?/)
  return match ? match[0] : null
}

/** Compare two dotted versions; missing segments count as zero. */
export function compareVersions(left, right) {
  const parse = (value) => String(value).split('.').map((part) => Number(part) || 0)
  const a = parse(left)
  const b = parse(right)
  for (let index = 0; index < Math.max(a.length, b.length); index += 1) {
    const diff = (a[index] ?? 0) - (b[index] ?? 0)
    if (diff !== 0) return diff > 0 ? 1 : -1
  }
  return 0
}

/**
 * Run a tool's version command. On Windows the probe falls back to cmd.exe so
 * npm-installed `.cmd` shims (supabase, npm itself) resolve like they do in a
 * terminal; a missing binary is reported, never thrown.
 */
export function probeCommand(command, args = ['--version'], options = {}) {
  const spawn = options.spawn ?? spawnSync
  const platform = options.platform ?? process.platform
  const env = options.env ?? process.env
  const spawnOptions = {
    encoding: 'utf8',
    windowsHide: true,
    timeout: 10000,
    maxBuffer: 4 * 1024 * 1024,
    env,
  }
  let result = spawn(command, args, spawnOptions)
  if (result.error && platform === 'win32' && ['ENOENT', 'EINVAL'].includes(result.error.code)) {
    // .cmd shims cannot be spawned directly on Windows; ask the command
    // interpreter once. Arguments here are fixed flags, never user input.
    const shell = env.ComSpec ?? 'cmd.exe'
    result = spawn(shell, ['/d', '/s', '/c', [command, ...args].join(' ')], spawnOptions)
  }
  const output = `${result.stdout ?? ''}\n${result.stderr ?? ''}`.trim()
  if (result.error) {
    const missing = result.error.code === 'ENOENT'
    return { found: false, version: null, detail: missing ? 'not found on PATH' : result.error.message }
  }
  if (typeof result.status !== 'number' || result.status !== 0) {
    return { found: false, version: null, detail: output.split(/\r?\n/)[0] || `exit ${result.status}` }
  }
  return { found: true, version: extractVersion(output), detail: output.split(/\r?\n/)[0] ?? '' }
}

/**
 * Report whether a loopback port can still be bound. A port held by another
 * process is a named, actionable conflict; a timeout is treated as busy too.
 */
export function checkPortFree(host, port, timeoutMs = 1500) {
  return new Promise((resolve) => {
    const server = net.createServer()
    let settled = false
    const finish = (result) => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      try {
        server.close()
      } catch {
        // Nothing was listening; closing twice is not an error worth reporting.
      }
      resolve(result)
    }
    const timer = setTimeout(() => finish({ free: false, reason: 'probe timed out' }), timeoutMs)
    server.once('error', (error) =>
      finish({
        free: false,
        reason: error.code === 'EADDRINUSE' ? 'already in use' : (error.code ?? error.message),
      }),
    )
    server.once('listening', () => finish({ free: true, reason: 'bindable' }))
    server.listen({ host, port, exclusive: true })
  })
}

/** Reachability of a loopback HTTP endpoint, without reading secrets from it. */
export async function fetchStatus(url, timeoutMs = 2000) {
  try {
    const response = await fetch(url, { signal: AbortSignal.timeout(timeoutMs), redirect: 'manual' })
    return { reachable: true, status: response.status }
  } catch (error) {
    const cause = error?.cause?.code ?? error?.name ?? error?.message ?? 'unknown error'
    return { reachable: false, status: null, reason: cause === 'TimeoutError' ? 'timed out' : String(cause) }
  }
}

/** Measured free space for the volume that holds the workspace. */
export function diskFree(dir, options = {}) {
  const statfs = options.statfs ?? fs.statfsSync
  try {
    const stats = statfs(dir)
    const bsize = Number(stats.bsize)
    return {
      measured: true,
      freeBytes: Number(stats.bavail) * bsize,
      totalBytes: Number(stats.blocks) * bsize,
    }
  } catch (error) {
    return { measured: false, freeBytes: null, totalBytes: null, reason: error.code ?? error.message }
  }
}

/**
 * Docker needs two facts: the CLI exists and the daemon answers. A stopped
 * daemon is the common Windows case, so it is reported separately from absence.
 */
export function probeDockerDaemon(options = {}) {
  const probe = options.probe ?? probeCommand
  const cli = probe('docker', ['--version'], options)
  if (!cli.found) return { found: false, reachable: false, version: null, detail: cli.detail }
  const daemon = probe('docker', ['version'], options)
  return {
    found: true,
    reachable: daemon.found,
    version: cli.version,
    detail: daemon.found ? daemon.detail : daemon.detail || 'daemon did not answer',
  }
}

/** The local Supabase gateway answers only while the stack is running. */
export async function probeSupabaseStack(profile, options = {}) {
  const status = options.fetchStatusImpl ?? fetchStatus
  const result = await status(`${profile.supabaseApiUrl}/rest/v1/`, profile.thresholds.probeTimeoutMs)
  return {
    reachable: result.reachable,
    detail: result.reachable
      ? `gateway answered HTTP ${result.status}`
      : `gateway unreachable (${result.reason ?? 'no response'})`,
  }
}

/** Temporal is ready when its dev-server UI answers on the loopback address. */
export async function probeTemporal(profile, options = {}) {
  const status = options.fetchStatusImpl ?? fetchStatus
  const result = await status(`${profile.temporalUiUrl}/api/v1/system-info`, profile.thresholds.probeTimeoutMs)
  return {
    reachable: result.reachable && result.status === 200,
    detail: result.reachable
      ? `UI answered HTTP ${result.status}`
      : `UI unreachable (${result.reason ?? 'no response'})`,
  }
}
