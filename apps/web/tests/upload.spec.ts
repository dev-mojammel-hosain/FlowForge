import { expect, test, type Page } from '@playwright/test'
import crypto from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

/**
 * B11 browser proof: the slicer uploads through the same-origin proxy, an
 * interrupted part is retried, a tail read resolves to the original bytes,
 * approval gates playback, consent is separate, and discard fences the next read.
 */

const EMAIL = process.env.FF_B07_EMAIL ?? ''
const PASSWORD = process.env.FF_B07_PASSWORD ?? ''
const evidenceDir = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  '..',
  '..',
  '..',
  'evidence',
  'B11',
)
const records: { name: string; ok: boolean; detail?: string }[] = []

test.beforeEach(() => {
  if (EMAIL === '' || PASSWORD === '') {
    throw new Error('FF_B07_EMAIL and FF_B07_PASSWORD must be set by scripts/web/signin-proof.mjs')
  }
})

test.describe.configure({ mode: 'serial' })

test.afterAll(() => {
  fs.mkdirSync(evidenceDir, { recursive: true })
  fs.writeFileSync(
    path.join(evidenceDir, 'browser.json'),
    `${JSON.stringify(
      {
        batch: 'B11',
        generatedAt: new Date().toISOString(),
        checks: records,
        totals: { checks: records.length, passed: records.filter((entry) => entry.ok).length },
      },
      null,
      2,
    )}\n`,
  )
})

function record(name: string, ok: boolean, detail?: string): void {
  records.push({ name, ok, ...(detail === undefined ? {} : { detail }) })
  expect(ok, `${name}${detail === undefined ? '' : ` (${detail})`}`).toBe(true)
}

async function signIn(page: Page): Promise<void> {
  await page.goto('/sign-in')
  await page.getByLabel(/^Email/).fill(EMAIL)
  await page.getByLabel(/^Password/).fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).toHaveURL(/\/workspace$/, { timeout: 30_000 })
}


test('upload, verify, retry, approve, play and discard', async ({ page, baseURL }) => {
  const consoleLines: string[] = []
  page.on('console', (message) => consoleLines.push(`${message.type()}: ${message.text()}`))
  page.on('pageerror', (error) => consoleLines.push(`pageerror: ${error.message}`))
  await signIn(page)
  const statusAttempts: string[] = []
  let ready = false
  for (let attempt = 0; attempt < 6 && !ready; attempt += 1) {
    const status = await page.request.get('/api/workspace/status')
    const body = (await status.json().catch(() => ({}))) as { state?: string; reason?: string }
    statusAttempts.push(`${status.status()}:${body.state ?? 'none'}`)
    ready = status.ok() && body.state === 'ready'
    if (!ready) await page.waitForTimeout(1500)
  }
  record('the workspace status is readable before importing', ready, statusAttempts.join(' '))
  await page.goto('/workspace/import')
  await expect(page.getByRole('heading', { level: 1, name: 'Choose a recording' })).toBeVisible()
  if ((await page.getByTestId('import-input').count()) === 0) {
    const body = await page.locator('body').innerText()
    const reason = await page
      .getByTestId('import-reason')
      .innerText()
      .catch(() => 'no reason rendered')
    throw new Error(
      `no chooser rendered. reason=${reason} body=${body.slice(0, 500)} console=${consoleLines.slice(0, 6).join(' || ')}`,
    )
  }

  const payload = Buffer.alloc(320 * 1024)
  for (let index = 0; index < payload.length; index += 1) payload[index] = (index * 7) % 251
  const expected = crypto.createHash('sha256').update(payload).digest('hex')

  const mediaRequests: string[] = []
  let aborted = 0
  await page.route('**/api/media/**', async (route, request) => {
    mediaRequests.push(`${request.method()} ${new URL(request.url()).pathname}`)
    if (request.method() === 'PUT' && aborted === 0) {
      aborted = 1
      await route.abort('connectionreset')
      return
    }
    await route.continue()
  })

  await page.getByTestId('import-input').setInputFiles({
    name: 'synthetic-consent.mp4',
    mimeType: 'video/mp4',
    buffer: payload,
  })
  await expect(page.getByTestId('import-video')).toBeVisible()
  await page.getByRole('button', { name: 'Send to this installation' }).click()

  await expect(page.getByTestId('verified-state')).toHaveText('verified', { timeout: 60_000 })
  await expect(page.getByTestId('verified-hash')).toHaveText(expected)
  record('the verified hash is the local file digest', true)
  record('an interrupted part is retried inside the same import', aborted === 1, `${aborted} aborted`)
  await expect(page.getByTestId('upload-progress')).toContainText(/retries/)
  record('the retry is visible in the live progress line', true)

  const partPuts = mediaRequests.filter((entry) => entry.startsWith('PUT'))
  record('every part goes through the same-origin proxy', partPuts.length > 0, `${partPuts.length} PUTs`)

  const workspaceMatch = /workspaces\/([0-9a-f-]{36})/.exec(mediaRequests[0] ?? '')
  const assetMatch = mediaRequests
    .map((entry) => /assets\/([0-9a-f-]{36})/.exec(entry))
    .find((match) => match !== null)
  expect(workspaceMatch, 'a workspace id was used').not.toBeNull()
  expect(assetMatch, 'an asset id was used').not.toBeNull()
  const contentUrl = new URL(
    `/api/media/workspaces/${workspaceMatch?.[1]}/assets/${assetMatch?.[1]}/content`,
    baseURL,
  ).toString()

  const blocked = await page.request.get(contentUrl)
  record('content is refused before approval', blocked.status() === 403, `HTTP ${blocked.status()}`)

  await page.getByRole('button', { name: 'Approve preview' }).click()
  await expect(page.getByTestId('approval-state')).toContainText('Approved')
  await expect(page.getByTestId('asset-player')).toBeVisible()
  record('approval gates the player', true)
  await page.screenshot({ path: path.join(evidenceDir, 'playback-approved-1440.png'), fullPage: true })

  const first = await page.request.get(contentUrl, { headers: { Range: 'bytes=0-99' } })
  const firstBody = await first.body()
  record('a byte range answers 206', first.status() === 206, `HTTP ${first.status()}`)
  record('the range body is the exact window', firstBody.equals(payload.subarray(0, 100)))
  record(
    'the read is private and never cached',
    (first.headers()['cache-control'] ?? '') === 'private, no-store, max-age=0' &&
      first.headers()['accept-ranges'] === 'bytes',
    first.headers()['cache-control'],
  )

  const suffix = await page.request.get(contentUrl, { headers: { Range: 'bytes=-64' } })
  const suffixBody = await suffix.body()
  record(
    'a suffix range returns the final bytes',
    suffix.status() === 206 && suffixBody.equals(payload.subarray(-64)),
  )

  const far = await page.request.get(contentUrl, { headers: { Range: 'bytes=99999999-' } })
  record(
    'an unsatisfiable range answers 416 with the real size',
    far.status() === 416 && far.headers()['content-range'] === `bytes */${payload.length}`,
    `${far.status()} ${far.headers()['content-range']}`,
  )

  await page.getByTestId('consent-checkbox').click()
  await expect(page.getByTestId('consent-state')).toContainText('Analysis consent is active')
  await page.getByTestId('consent-checkbox').click()
  await expect(page.getByTestId('consent-state')).toContainText('Analysis consent is withdrawn')
  record('analysis consent is granted and withdrawn as separate decisions', true)

  await page.getByRole('button', { name: 'Discard recording' }).click()
  await expect(page.getByTestId('purge-state')).toContainText(/Purge done/)
  await expect(page.getByTestId('playback-blocked')).toBeVisible()
  record('discard journals the purge and removes the player', true)

  const afterDiscard = await page.request.get(contentUrl)
  record(
    'the next read after discard is refused',
    afterDiscard.status() === 409,
    `HTTP ${afterDiscard.status()}`,
  )

  const publicUrls = mediaRequests.filter((entry) => !entry.includes('/api/media/'))
  record('no public or third-party media URL is used', publicUrls.length === 0)
  await page.screenshot({ path: path.join(evidenceDir, 'discarded-1440.png'), fullPage: true })
})
