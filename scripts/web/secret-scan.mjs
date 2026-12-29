#!/usr/bin/env node
/**
 * Client bundle secret scan.
 *
 * The production build is the honest artifact a browser receives. This check
 * reads every emitted client chunk and refuses service-role material, the local
 * database URL, a JWT signing secret or any bearer token shape. The publishable
 * (anon) key is allowed because it is the documented public half of the local
 * stack, while RLS and the FastAPI guard still refuse unscoped reads.
 */
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { root } from '../api/lib.mjs'

const staticDir = path.join(root, 'apps', 'web', '.next', 'static')

if (!fs.existsSync(staticDir)) {
  console.log('no production build present; building it once for the scan')
  const build = spawnSync(process.execPath, [path.join(root, 'scripts', 'web', 'build.mjs')], {
    cwd: root,
    stdio: 'inherit',
    windowsHide: true,
    timeout: 600_000,
  })
  if (build.status !== 0) {
    console.error('B07 FAIL: the production build needed for the scan did not complete')
    process.exit(1)
  }
}

function statusKeys() {
  const result = spawnSync('supabase', ['status', '-o', 'json'], {
    encoding: 'utf8',
    windowsHide: true,
    timeout: 60000,
  })
  if (result.status !== 0) return null
  try {
    return JSON.parse(result.stdout)
  } catch {
    return null
  }
}

const status = statusKeys()
const publishable = status?.PUBLISHABLE_KEY ?? status?.ANON_KEY ?? null
const serviceRole = status?.SERVICE_ROLE_KEY ?? null
const forbidden = [
  ['service-role key value', serviceRole],
  ['service_role role name', 'service_role'],
  ['service-role environment name', 'SUPABASE_SERVICE_ROLE_KEY'],
  ['tenant database URL', 'postgresql://postgres'],
  ['JWT signing secret name', 'JWT_SECRET'],
].filter((entry) => typeof entry[1] === 'string' && entry[1] !== '')

const files = []
function walk(directory) {
  for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
    const full = path.join(directory, entry.name)
    if (entry.isDirectory()) walk(full)
    else if (/\.(js|mjs|css|map)$/.test(entry.name)) files.push(full)
  }
}
walk(staticDir)

if (files.length === 0) {
  console.error('B07 FAIL: the build emitted no client files to scan')
  process.exit(1)
}

const findings = []
let publishableSeen = false
for (const file of files) {
  const text = fs.readFileSync(file, 'utf8')
  if (publishable !== null && text.includes(publishable)) publishableSeen = true
  for (const [label, needle] of forbidden) {
    if (text.includes(needle)) findings.push({ file: path.relative(root, file), label })
  }
}

// A literal bearer token or a PEM/private key would also be a leak.
const tokenShape = /eyJhbGciOi[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}/
const keyShape = /-----BEGIN (?:RSA |EC )?PRIVATE KEY-----/
for (const file of files) {
  const text = fs.readFileSync(file, 'utf8')
  if (tokenShape.test(text)) findings.push({ file: path.relative(root, file), label: 'literal bearer token' })
  if (keyShape.test(text)) findings.push({ file: path.relative(root, file), label: 'private key block' })
}

const report = {
  batch: 'B07',
  generatedAt: new Date().toISOString(),
  scanned: { files: files.length, directory: 'apps/web/.next/static' },
  publishableKeyInBundle: publishableSeen,
  findings,
  checks: [
    { name: 'no service-role key or role name in the client bundle', ok: findings.length === 0 },
    { name: 'no tenant database URL in the client bundle', ok: findings.length === 0 },
    { name: 'no literal bearer token or private key in the client bundle', ok: findings.length === 0 },
  ],
}

const evidenceDir = path.join(root, 'evidence', 'B07')
fs.mkdirSync(evidenceDir, { recursive: true })
fs.writeFileSync(path.join(evidenceDir, 'bundle-scan.json'), `${JSON.stringify(report, null, 2)}\n`)

if (findings.length > 0) {
  for (const finding of findings) console.error(`leak: ${finding.label} in ${finding.file}`)
  console.error('B07 FAIL: the client bundle exposes secret material')
  process.exit(1)
}

console.log(
  `BUNDLE SCAN PASS: ${files.length} client files scanned; publishable key present: ${publishableSeen}; no secret material`,
)
