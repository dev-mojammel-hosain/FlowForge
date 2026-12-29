/**
 * FlowForge local service profile (LOCAL_ZERO).
 *
 * One source of truth for the ports, loopback hosts, private data directories
 * and tool requirements shared by the doctor, the service scripts and the
 * tests. Values may be overridden with FFLOCAL_* environment variables, but a
 * host is never anything except 127.0.0.1: this profile may not bind a public
 * interface.
 *
 * Pins below were recorded from an actual inspection of this Windows host on
 * 17 December 2026. Tools marked "unverified" were not installed and must be
 * pinned only after the doctor can read their version; the install steps for
 * each one live in docs/local-setup.md.
 */

export const PROFILE_NAME = 'LOCAL_ZERO'
export const LOOPBACK = '127.0.0.1'
export const INSPECTED_ON = '2026-12-17'

/** Explicit ports so a collision is a named problem, not a mystery. */
export const DEFAULT_PORTS = Object.freeze({
  web: 3000,
  api: 8000,
  supabaseApi: 54321,
  supabaseDb: 54322,
  supabaseStudio: 54323,
  supabaseInbucket: 54324,
  supabaseAnalytics: 54327,
  supabaseShadowDb: 54320,
  temporalGrpc: 7233,
  temporalUi: 8233,
  optionalModel: 11434,
})

/** Private, ignored directories. Nothing here is ever committed. */
export const DATA_DIRS = Object.freeze({
  root: 'data',
  temporal: 'data/temporal',
  supabase: 'data/supabase',
  run: 'data/run',
})

/** Measured thresholds; the doctor reports the real free space next to them. */
export const THRESHOLDS = Object.freeze({
  diskFailGb: 10,
  diskWarnGb: 25,
  probeTimeoutMs: 2000,
  readinessTimeoutMs: 90000,
  pollIntervalMs: 500,
})

/**
 * Versions inspected on this host. `unverified` means the tool was absent and
 * no honest pin exists yet; install it, then record what the doctor reads.
 */
export const PINS = Object.freeze({
  node: { version: '24.21.0', range: '>=24.0.0 <25.0.0' },
  npm: { version: '11.19.0', range: '>=11.0.0 <12.0.0' },
  python: { version: '3.14.4', minimum: '3.11.0' },
  docker: { version: '29.10.2', minimum: '24.0.0' },
  supabase: { version: '3.6.0', minimum: '1.0.0' },
  temporal: { version: '1.10.2', minimum: '1.0.0' },
  ffmpeg: { version: 'unverified', minimum: '6.0.0' },
  optionalModel: { version: 'unverified', deferredTo: 'B12' },
})

/**
 * Command tools the doctor probes. `group` decides whether a missing tool
 * blocks work now (core), arrives with its own batch (media) or is optional
 * local inference (inference).
 */
export const TOOLS = Object.freeze([
  {
    id: 'docker',
    label: 'Docker-compatible container runtime',
    group: 'core',
    neededBy: 'B02',
    command: 'docker',
    versionArgs: ['--version'],
    daemonArgs: ['version', '--format', '{{.Server.Version}}'],
    install:
      'winget install Docker.DockerDesktop (WSL2 backend) or a compatible runtime; then start it so the daemon answers',
    cache: 'pull the Supabase images once during setup so later starts work offline',
  },
  {
    id: 'supabase',
    label: 'Supabase CLI',
    group: 'core',
    neededBy: 'B02',
    command: 'supabase',
    versionArgs: ['--version'],
    install:
      'scoop install supabase (or download the supabase_windows_amd64 release from github.com/supabase/cli/releases); needs the Docker daemon',
    cache: 'supabase start pulls pinned images into the local Docker store',
  },
  {
    id: 'temporal',
    label: 'Temporal CLI and dev server',
    group: 'core',
    neededBy: 'B02',
    command: 'temporal',
    versionArgs: ['--version'],
    install:
      'download the temporal_cli_*_windows_amd64 archive from github.com/temporalio/cli/releases and put temporal.exe on PATH (scoop install temporal also works)',
    cache: 'the dev server keeps its state in data/temporal/temporal-dev.db, no network needed',
  },
  {
    id: 'python',
    label: 'Python for the FastAPI service',
    group: 'core',
    neededBy: 'B04',
    command: 'python',
    versionArgs: ['--version'],
    install: 'winget install Python.Python.3.12 (3.11 or newer is required)',
    cache: 'create the locked virtual environment during setup; the pip wheel cache stays local',
  },
  {
    id: 'ffmpeg',
    label: 'FFmpeg for media inspection',
    group: 'media',
    neededBy: 'B11',
    command: 'ffmpeg',
    versionArgs: ['-version'],
    install: 'winget install Gyan.FFmpeg',
    cache: 'no runtime download needed once the binary is on PATH',
  },
  {
    id: 'ollama',
    label: 'Local model runtime (optional)',
    group: 'inference',
    neededBy: 'B12',
    command: 'ollama',
    versionArgs: ['--version'],
    install: 'winget install Ollama.Ollama; pull a small model explicitly later, never in a test',
    cache: 'model weights stay outside Git; cache them during a deliberate setup step',
  },
])

/** Interpret one FFLOCAL_PORT_* override, rejecting anything that cannot bind. */
function readPort(env, key, fallback) {
  const raw = env[key]
  if (raw === undefined || raw === '') return fallback
  const value = Number(raw)
  if (!Number.isInteger(value) || value < 1024 || value > 65535) {
    throw new Error(`${key} must be an integer between 1024 and 65535, received "${raw}"`)
  }
  return value
}

/**
 * Build the profile for one run. The host is fixed: an override may change a
 * port, never the interface, so nothing can bind 0.0.0.0 by accident.
 */
export function loadProfile(env = process.env) {
  const ports = Object.freeze({
    web: readPort(env, 'FFLOCAL_PORT_WEB', DEFAULT_PORTS.web),
    api: readPort(env, 'FFLOCAL_PORT_API', DEFAULT_PORTS.api),
    supabaseApi: readPort(env, 'FFLOCAL_PORT_SUPABASE_API', DEFAULT_PORTS.supabaseApi),
    supabaseDb: readPort(env, 'FFLOCAL_PORT_SUPABASE_DB', DEFAULT_PORTS.supabaseDb),
    supabaseStudio: readPort(env, 'FFLOCAL_PORT_SUPABASE_STUDIO', DEFAULT_PORTS.supabaseStudio),
    supabaseInbucket: readPort(env, 'FFLOCAL_PORT_SUPABASE_INBUCKET', DEFAULT_PORTS.supabaseInbucket),
    supabaseAnalytics: readPort(env, 'FFLOCAL_PORT_SUPABASE_ANALYTICS', DEFAULT_PORTS.supabaseAnalytics),
    supabaseShadowDb: readPort(env, 'FFLOCAL_PORT_SUPABASE_SHADOW_DB', DEFAULT_PORTS.supabaseShadowDb),
    temporalGrpc: readPort(env, 'FFLOCAL_PORT_TEMPORAL_GRPC', DEFAULT_PORTS.temporalGrpc),
    temporalUi: readPort(env, 'FFLOCAL_PORT_TEMPORAL_UI', DEFAULT_PORTS.temporalUi),
    optionalModel: readPort(env, 'FFLOCAL_PORT_OPTIONAL_MODEL', DEFAULT_PORTS.optionalModel),
  })

  const unique = new Set(Object.values(ports))
  if (unique.size !== Object.values(ports).length) {
    throw new Error('FFLOCAL_PORT_* overrides must keep every port distinct')
  }

  return Object.freeze({
    name: PROFILE_NAME,
    host: LOOPBACK,
    ports,
    dataDirs: DATA_DIRS,
    thresholds: THRESHOLDS,
    pins: PINS,
    tools: TOOLS,
    optionalModelUrl: `http://${LOOPBACK}:${ports.optionalModel}`,
    supabaseApiUrl: `http://${LOOPBACK}:${ports.supabaseApi}`,
    temporalUiUrl: `http://${LOOPBACK}:${ports.temporalUi}`,
  })
}

/** Human-readable port list for the doctor and the docs. */
export function portEntries(profile) {
  return [
    { key: 'web', label: 'Next.js web surface', port: profile.ports.web, host: profile.host },
    { key: 'api', label: 'FastAPI service', port: profile.ports.api, host: profile.host },
    { key: 'supabaseApi', label: 'Supabase API gateway', port: profile.ports.supabaseApi, host: profile.host },
    { key: 'supabaseDb', label: 'Supabase Postgres', port: profile.ports.supabaseDb, host: profile.host },
    { key: 'supabaseStudio', label: 'Supabase Studio', port: profile.ports.supabaseStudio, host: profile.host },
    { key: 'supabaseInbucket', label: 'Supabase mail catcher', port: profile.ports.supabaseInbucket, host: profile.host },
    { key: 'supabaseAnalytics', label: 'Supabase analytics', port: profile.ports.supabaseAnalytics, host: profile.host },
    { key: 'supabaseShadowDb', label: 'Supabase shadow database', port: profile.ports.supabaseShadowDb, host: profile.host },
    { key: 'temporalGrpc', label: 'Temporal gRPC', port: profile.ports.temporalGrpc, host: profile.host },
    { key: 'temporalUi', label: 'Temporal UI', port: profile.ports.temporalUi, host: profile.host },
    { key: 'optionalModel', label: 'Optional local model API', port: profile.ports.optionalModel, host: profile.host },
  ]
}

/** Only tools whose group matches are required at this point in the plan. */
export function toolsByGroup(group) {
  return TOOLS.filter((tool) => tool.group === group)
}

/**
 * TCP host ports the project-scoped stack publishes for this profile.
 *
 * The Compose definition (supabase/compose.yaml) publishes exactly these three
 * on explicit 127.0.0.1 mappings. Studio, analytics and the mail UI beyond the
 * catcher are not part of the lean stack, so they are not required here: the
 * start guard and the doctor require every port listed below on a loopback
 * address (R01 · A4-01).
 */
export function supabasePublishedPorts(profile) {
  return [profile.ports.supabaseApi, profile.ports.supabaseDb, profile.ports.supabaseInbucket].map(String)
}
