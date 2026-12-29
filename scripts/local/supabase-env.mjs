/**
 * Local Supabase secrets and runtime environment (R01 · A4-01).
 *
 * The project-scoped Compose stack needs what the Supabase CLI used to pass on
 * the command line: a JWT signing secret, an ES256 key pair that Auth signs user
 * tokens with, and the JWKS PostgREST verifies them with.
 *
 * They live in `supabase/.env.local`, which is ignored by Git. This module
 * creates that file once (random secret plus a fresh P-256 key pair) and then
 * re-uses it forever, so tokens, RLS and stored sessions keep working across
 * restarts. Values are materialized into `data/run/supabase/` for Compose;
 * nothing is printed and the secrets file is never rewritten once complete.
 */
import { generateKeyPairSync, randomBytes, createHmac } from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'

/** Private, ignored file that holds the local stack's key material. */
export const SECRETS_FILE = 'supabase/.env.local'
/** Ignored directory that receives per-service env files and the gateway config. */
export const RUNTIME_DIR = 'data/run/supabase'

const REQUIRED = ['JWT_SECRET', 'GOTRUE_JWT_KEYS', 'PGRST_JWT_SECRET', 'ANON_KEY', 'SERVICE_ROLE_KEY']

function base64url(value) {
  return Buffer.from(value).toString('base64url')
}

/** Sign a legacy HS256 token so the anon and service-role keys keep their shape. */
function legacyToken(secret, role) {
  const header = base64url(JSON.stringify({ alg: 'HS256', typ: 'JWT' }))
  // Local demo issuer and far-future expiry, matching the Supabase CLI defaults.
  const payload = base64url(JSON.stringify({ iss: 'supabase-demo', role, exp: 1983812996 }))
  const signature = createHmac('sha256', secret).update(`${header}.${payload}`).digest('base64url')
  return `${header}.${payload}.${signature}`
}

/** Create a complete, self-consistent key set for a brand new local stack. */
export function createSecrets() {
  const secret = randomBytes(30).toString('base64url').slice(0, 40)
  const { privateKey, publicKey } = generateKeyPairSync('ec', { namedCurve: 'P-256' })
  const kid = randomBytes(16).toString('hex')
  const privateJwk = { ...privateKey.export({ format: 'jwk' }), alg: 'ES256', use: 'sig', kid }
  const publicJwk = { ...publicKey.export({ format: 'jwk' }), alg: 'ES256', use: 'sig', kid, key_ops: ['verify'] }
  const jwks = { keys: [publicJwk, { kty: 'oct', k: base64url(secret) }] }
  return {
    JWT_SECRET: secret,
    JWT_EXP: '3600',
    GOTRUE_JWT_KEYS: JSON.stringify([privateJwk]),
    PGRST_JWT_SECRET: JSON.stringify(jwks),
    POSTGRES_PASSWORD: 'postgres',
    ANON_KEY: legacyToken(secret, 'anon'),
    SERVICE_ROLE_KEY: legacyToken(secret, 'service_role'),
  }
}

/** Parse a `KEY=value` file, ignoring comments and blank lines. */
export function readEnvFile(file) {
  let text
  try {
    text = fs.readFileSync(file, 'utf8')
  } catch {
    return null
  }
  const map = {}
  for (const line of text.split(/\r?\n/)) {
    if (!line || line.startsWith('#')) continue
    const at = line.indexOf('=')
    if (at > 0) map[line.slice(0, at)] = line.slice(at + 1)
  }
  return map
}

/** Write a file atomically so a crash cannot leave a half file behind. */
function writeAtomic(file, content) {
  const temp = `${file}.${process.pid}.${randomBytes(4).toString('hex')}.tmp`
  fs.writeFileSync(temp, content, { flag: 'wx' })
  fs.renameSync(temp, file)
}

/**
 * Ensure `supabase/.env.local` exists and is complete.
 * Returns `{ values, created }`; a complete existing file is never rewritten.
 */
export function ensureSecrets(root) {
  const file = path.join(root, SECRETS_FILE)
  const current = readEnvFile(file)
  if (current && REQUIRED.every((key) => typeof current[key] === 'string' && current[key].length > 0)) {
    return { values: { JWT_EXP: '3600', POSTGRES_PASSWORD: 'postgres', ...current }, created: false, file }
  }
  const values = { JWT_EXP: '3600', POSTGRES_PASSWORD: 'postgres', ...createSecrets(), ...(current ?? {}) }
  for (const [key, value] of Object.entries(createSecrets())) {
    if (!values[key]) values[key] = value
  }
  fs.mkdirSync(path.dirname(file), { recursive: true })
  writeAtomic(file, `${Object.entries(values).map(([key, value]) => `${key}=${value}`).join('\n')}\n`)
  return { values, created: true, file }
}


/** The env file Auth needs; values that never change live here, not in YAML. */
function authEnv(values, profile) {
  const api = `http://${profile.host}:${profile.ports.supabaseApi}`
  return {
    GOTRUE_API_HOST: '0.0.0.0',
    GOTRUE_API_PORT: '9999',
    GOTRUE_DB_DRIVER: 'postgres',
    GOTRUE_DB_DATABASE_URL: `postgresql://supabase_auth_admin:${values.POSTGRES_PASSWORD}@supabase_db_FlowForge:5432/postgres`,
    GOTRUE_DB_MIGRATIONS_PATH: '/usr/local/etc/auth/migrations',
    GOTRUE_DB_MAX_POOL_SIZE: '10',
    GOTRUE_SITE_URL: `http://${profile.host}:${profile.ports.web}`,
    GOTRUE_URI_ALLOW_LIST: `http://${profile.host}:${profile.ports.web}`,
    API_EXTERNAL_URL: `${api}/auth/v1`,
    GOTRUE_JWT_SECRET: values.JWT_SECRET,
    GOTRUE_JWT_KEYS: values.GOTRUE_JWT_KEYS,
    GOTRUE_JWT_EXP: values.JWT_EXP,
    GOTRUE_JWT_AUD: 'authenticated',
    GOTRUE_JWT_DEFAULT_GROUP_NAME: 'authenticated',
    GOTRUE_JWT_ADMIN_ROLES: 'service_role',
    GOTRUE_JWT_ISSUER: `${api}/auth/v1`,
    GOTRUE_JWT_VALID_METHODS: 'HS256,RS256,ES256',
    GOTRUE_DISABLE_SIGNUP: 'false',
    GOTRUE_MAILER_AUTOCONFIRM: 'true',
    GOTRUE_SMS_AUTOCONFIRM: 'true',
    GOTRUE_EXTERNAL_EMAIL_ENABLED: 'true',
    GOTRUE_EXTERNAL_PHONE_ENABLED: 'false',
    GOTRUE_MAILER_SECURE_EMAIL_CHANGE_ENABLED: 'true',
    GOTRUE_MAILER_URLPATHS_CONFIRMATION: `${api}/auth/v1/verify`,
    GOTRUE_MAILER_URLPATHS_INVITE: `${api}/auth/v1/verify`,
    GOTRUE_MAILER_URLPATHS_RECOVERY: `${api}/auth/v1/verify`,
    GOTRUE_MAILER_URLPATHS_EMAIL_CHANGE: `${api}/auth/v1/verify`,
    GOTRUE_SMTP_HOST: 'supabase_inbucket_FlowForge',
    GOTRUE_SMTP_PORT: '1025',
    GOTRUE_SMTP_ADMIN_EMAIL: 'admin@email.com',
    GOTRUE_SMTP_SENDER_NAME: 'Admin',
    GOTRUE_PASSWORD_MIN_LENGTH: '6',
    GOTRUE_SECURITY_REFRESH_TOKEN_ROTATION_ENABLED: 'true',
    GOTRUE_SECURITY_REFRESH_TOKEN_REUSE_INTERVAL: '10',
    GOTRUE_SECURITY_UPDATE_PASSWORD_REQUIRE_REAUTHENTICATION: 'false',
    GOTRUE_SECURITY_UPDATE_PASSWORD_REQUIRE_CURRENT_PASSWORD: 'false',
    GOTRUE_SECURITY_CAPTCHA_ENABLED: 'false',
    GOTRUE_LOG_LEVEL: 'info',
  }
}

/** The env file PostgREST needs, including the JWKS that verifies user tokens. */
function restEnv(values) {
  return {
    PGRST_DB_URI: `postgresql://authenticator:${values.POSTGRES_PASSWORD}@supabase_db_FlowForge:5432/postgres`,
    PGRST_DB_SCHEMAS: 'public,graphql_public',
    PGRST_DB_ANON_ROLE: 'anon',
    PGRST_DB_EXTRA_SEARCH_PATH: 'public,extensions',
    PGRST_DB_MAX_ROWS: '1000',
    PGRST_ADMIN_SERVER_PORT: '3001',
    PGRST_JWT_SECRET: values.PGRST_JWT_SECRET,
  }
}

/**
 * Materialize everything Compose reads: per-service env files and the gateway
 * config. Returns the paths so the caller can hand them to `docker compose`.
 */
export function writeRuntimeFiles(root, profile) {
  const { values, created, file } = ensureSecrets(root)
  const dir = path.join(root, RUNTIME_DIR)
  fs.mkdirSync(dir, { recursive: true })
  const write = (name, map) => {
    const target = path.join(dir, name)
    writeAtomic(target, `${Object.entries(map).map(([key, value]) => `${key}=${value}`).join('\n')}\n`)
    return target
  }
  const db = write('db.env', {
    POSTGRES_HOST: '/var/run/postgresql',
    POSTGRES_USER: 'supabase_admin',
    POSTGRES_DB: 'postgres',
    POSTGRES_PASSWORD: values.POSTGRES_PASSWORD,
    POSTGRES_INITDB_ARGS: '--allow-group-access --locale-provider=icu --encoding=UTF-8 --icu-locale=en_US.UTF-8',
    PGDATA: '/var/lib/postgresql/data',
    JWT_SECRET: values.JWT_SECRET,
    JWT_EXP: values.JWT_EXP,
    LANG: 'en_US.UTF-8',
    LANGUAGE: 'en_US:en',
    LC_ALL: 'en_US.UTF-8',
    GRN_PLUGINS_DIR: '/usr/lib/groonga/plugins',
  })
  const auth = write('auth.env', authEnv(values, profile))
  const rest = write('rest.env', restEnv(values))
  const kong = path.join(dir, 'kong.yml')
  writeAtomic(kong, renderKongConfig(values))
  return { dir, files: { db, auth, rest, kong }, secretsFile: file, created, values }
}

/** The publishable/secret key names the local Auth uses for new-style keys. */
export const PUBLISHABLE_KEY_NAME = 'sb_publishable_ACJWlzQHlZjBrEguHvfOxg_3BJgxAaH'
export const SECRET_KEY_NAME = 'sb_secret_N7UND0UgjKTVK-Uodkm0Hg_xSvEMPvz'

/**
 * Render the gateway's declarative config.
 *
 * Only the two upstreams this stack runs are routed: Auth and PostgREST. Every
 * route keeps the `request-transformer` rule that maps a new-style publishable
 * or secret key onto the matching legacy bearer token, so `supabase status`
 * output keeps working unchanged. Real names are injected here rather than
 * committed, because they are derived from the local JWT secret.
 */
export function renderKongConfig(values) {
  const auth = `(headers.apikey == '${SECRET_KEY_NAME}' and 'Bearer ${values.SERVICE_ROLE_KEY}') or (headers.apikey == '${PUBLISHABLE_KEY_NAME}' and 'Bearer ${values.ANON_KEY}') or headers.apikey`
  const header = (extra = '') =>
    [
      '          add:',
      '            headers:',
      ...(extra ? [`              - "${extra}"`] : []),
      `              - "Authorization: $((headers.authorization ~= nil and headers.authorization:sub(1, 10) ~= 'Bearer sb_' and headers.authorization) or ${auth})"`,
      '          replace:',
      '            headers:',
      `              - "Authorization: $((headers.authorization ~= nil and headers.authorization:sub(1, 10) ~= 'Bearer sb_' and headers.authorization) or ${auth})"`,
    ].join('\n')
  const open = ['verify', 'callback', 'authorize']
    .map(
      (path) => `  - name: auth-v1-open-${path}
    _comment: "GoTrue external /auth/v1/${path}* -> internal root /${path}*"
    url: http://supabase_auth_FlowForge:9999/${path}
    routes:
      - name: auth-v1-open-${path}
        strip_path: true
        paths:
          - /auth/v1/${path}
    plugins:
      - name: cors`,
    )
    .join('\n')
  return `_format_version: "1.1"
# Generated by scripts/local/supabase-env.mjs — do not edit by hand.
# Only Auth and PostgREST are routed; this stack does not run realtime,
# storage, analytics or edge functions.
services:
${open}
  - name: auth-v1
    _comment: "GoTrue external /auth/v1/* -> internal root /*"
    url: http://supabase_auth_FlowForge:9999/
    routes:
      - name: auth-v1-all
        strip_path: true
        paths:
          - /auth/v1/
    plugins:
      - name: cors
      - name: request-transformer
        config:
${header()}
  - name: rest-v1
    _comment: "PostgREST: /rest/v1/* -> http://supabase_rest_FlowForge:3000/*"
    url: http://supabase_rest_FlowForge:3000/
    routes:
      - name: rest-v1-all
        strip_path: true
        paths:
          - /rest/v1/
    plugins:
      - name: cors
      - name: request-transformer
        config:
${header()}
  - name: rest-admin-v1
    _comment: "PostgREST admin: /rest-admin/v1/* -> http://supabase_rest_FlowForge:3001/*"
    url: http://supabase_rest_FlowForge:3001/
    routes:
      - name: rest-admin-v1-all
        strip_path: true
        paths:
          - /rest-admin/v1/
    plugins:
      - name: cors
  - name: graphql-v1
    _comment: "PostgREST: /graphql/v1 -> http://supabase_rest_FlowForge:3000/rpc/graphql"
    url: http://supabase_rest_FlowForge:3000/rpc/graphql
    routes:
      - name: graphql-v1-all
        strip_path: true
        paths:
          - /graphql/v1
    plugins:
      - name: cors
      - name: request-transformer
        config:
${header('Content-Profile: graphql_public')}
`
}
