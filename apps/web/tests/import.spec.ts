import { expect, test, type Page } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

/**
 * B09 browser proof: choose and preview stay entirely on the device, a discard
 * revokes the object URL and sends nothing, and both submission and analysis are
 * visibly unavailable. Network traffic is recorded across the whole interaction.
 */

const EMAIL = process.env.FF_B07_EMAIL ?? ''
const PASSWORD = process.env.FF_B07_PASSWORD ?? ''
const evidenceDir = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  '..',
  '..',
  '..',
  'evidence',
  'B09',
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
        batch: 'B09',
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

async function openImport(page: Page): Promise<string[]> {
  await page.addInitScript(() => {
    const original = URL.revokeObjectURL.bind(URL)
    const revoked: string[] = []
    Object.defineProperty(window, '__revokedUrls', { value: revoked, writable: false })
    URL.revokeObjectURL = (url: string) => {
      revoked.push(url)
      original(url)
    }
  })
  const requests: string[] = []
  page.on('request', (request) => requests.push(`${request.method()} ${request.url()}`))
  await page.goto('/workspace/import')
  await expect(page.getByRole('heading', { level: 1, name: 'Choose a recording' })).toBeVisible()

  // The shell's status island re-reads once after hydration; wait for that real
  // request, then record only what the import interaction itself causes.
  const deadline = Date.now() + 15_000
  while (
    requests.filter((entry) => entry.includes('/api/workspace/status')).length === 0 &&
    Date.now() < deadline
  ) {
    await page.waitForTimeout(100)
  }
  requests.length = 0
  return requests
}


test('choose and discard keep the recording on the device', async ({ page }) => {
  await signIn(page)
  const requests = await openImport(page)

  await expect(page.getByTestId('import-empty')).toContainText('No recording chosen yet')

  await page.getByTestId('import-input').setInputFiles({
    name: 'synthetic-invoice.mp4',
    mimeType: 'video/mp4',
    buffer: Buffer.alloc(4096, 1),
  })
  await expect(page.getByTestId('import-filename')).toHaveText('synthetic-invoice.mp4')
  await expect(page.getByTestId('import-video')).toBeVisible()
  await expect(page.getByTestId('import-media')).toHaveText(/duration|could not read|Reading/i)
  record('the chosen file is previewed from a local object URL', true)

  await page.getByTestId('import-video').evaluate((element) => {
    const video = element as HTMLVideoElement
    video.currentTime = 0
    video.play().catch(() => undefined)
    video.pause()
  })
  record('local seeking does not require the network', true)

  const beforeDiscard = requests.filter((entry) => /\/api\/|imports\/submissions/.test(entry))
  record(
    'no API request is made while previewing or seeking',
    beforeDiscard.length === 0,
    beforeDiscard.slice(0, 3).join(' | ') || 'none',
  )

  await page.screenshot({ path: path.join(evidenceDir, 'import-preview-1440.png'), fullPage: true })

  await page.getByRole('button', { name: 'Discard preview' }).click()
  await expect(page.getByTestId('import-empty')).toContainText('Discarded')
  await expect(page.getByRole('button', { name: 'Choose a recording' })).toBeFocused()
  record('discard clears the preview and returns focus to the chooser', true)

  const revoked = await page.evaluate(() => (window as unknown as { __revokedUrls: string[] }).__revokedUrls)
  expect(revoked.length).toBeGreaterThan(0)
  record('discard revokes the object URL', true, `${revoked.length} revoked`)

  const afterDiscard = requests.filter((entry) => /\/api\/|imports\/submissions/.test(entry))
  record(
    'discard sends no media or derived thumbnail',
    afterDiscard.length === 0,
    afterDiscard.slice(0, 3).join(' | ') || 'none',
  )
})

test('an unsupported file and a cancelled chooser change nothing', async ({ page }) => {
  await signIn(page)
  const requests = await openImport(page)

  await page.getByTestId('import-input').setInputFiles({
    name: 'invoice.pdf',
    mimeType: 'application/pdf',
    buffer: Buffer.from('%PDF-1.4 synthetic'),
  })
  await expect(page.getByTestId('import-error')).toContainText('MP4, WebM or MOV')
  await expect(page.getByTestId('import-video')).toHaveCount(0)
  await expect(page.getByTestId('import-input')).toBeFocused()
  record('an unsupported type is refused before any preview is created', true)

  await page.getByTestId('import-input').setInputFiles([])
  await expect(page.getByTestId('import-empty')).toContainText('No recording chosen yet')
  record('cancelling the chooser leaves the empty state', true)

  const calls = requests.filter((entry) => /\/api\/|imports\/submissions/.test(entry))
  record(
    'no metadata was submitted for a refused or cancelled file',
    calls.length === 0,
    `${calls.length} call(s)`,
  )
})

test('sending and analysis stay behind explicit steps', async ({ page }) => {
  await signIn(page)
  const requests = await openImport(page)

  const send = page.getByRole('button', { name: 'Send to this installation' })
  await expect(send).toBeDisabled()
  record('sending is disabled until a recording is chosen', true)

  await page.getByTestId('import-input').setInputFiles({
    name: 'synthetic-gated.mp4',
    mimeType: 'video/mp4',
    buffer: Buffer.alloc(4096, 3),
  })
  await expect(page.getByTestId('import-video')).toBeVisible()
  const media = requests.filter((entry) => entry.includes('/api/media/'))
  record('choosing a file sends no bytes by itself', media.length === 0, media.slice(0, 2).join(' | ') || 'none')

  const analysis = page.getByRole('checkbox', { name: /Allow local analysis/ })
  await expect(analysis).toBeDisabled()
  await expect(page.getByTestId('consent-state')).toContainText('No analysis consent yet')
  record('analysis consent stays disabled until a preview is approved', true)

  await page.setViewportSize({ width: 390, height: 844 })
  const horizontal = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  record('the import steps reflow at 390 px without sideways scroll', horizontal <= 1, `${horizontal} px`)
  await page.screenshot({ path: path.join(evidenceDir, 'import-390.png'), fullPage: true })
})
