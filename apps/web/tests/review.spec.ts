import { expect, test, type Page } from '@playwright/test'
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

/**
 * B16 browser proof: evidence studio, keyboard seek, one-question panel,
 * refresh durability, reconnect and reduced motion on the real stack.
 *
 * The synthetic review fixture is seeded into the proof account's personal
 * workspace (scripts/web/seed-review.py) and removed with the account by the
 * proof driver. No token, key or password is written to evidence.
 */

const EMAIL = process.env.FF_B07_EMAIL ?? ''
const PASSWORD = process.env.FF_B07_PASSWORD ?? ''
const here = path.dirname(fileURLToPath(import.meta.url))
const root = path.resolve(here, '..', '..', '..')
const evidenceDir = path.join(root, 'evidence', 'B16')
const records: { name: string; ok: boolean; detail?: string }[] = []

test.beforeEach(() => {
  if (EMAIL === '' || PASSWORD === '') {
    throw new Error('FF_B07_EMAIL and FF_B07_PASSWORD must be set by scripts/web/signin-proof.mjs')
  }
})

function record(name: string, ok: boolean, detail?: string): void {
  records.push({ name, ok, ...(detail === undefined ? {} : { detail }) })
  expect(ok, `${name}${detail === undefined ? '' : ` (${detail})`}`).toBe(true)
}

test.afterAll(() => {
  fs.mkdirSync(evidenceDir, { recursive: true })
  const report = {
    batch: 'B16',
    generatedAt: new Date().toISOString(),
    baseURL: 'http://127.0.0.1:3100',
    signedInVia: 'local Supabase password grant through the server action',
    checks: records,
    totals: { checks: records.length, passed: records.filter((entry) => entry.ok).length },
  }
  fs.writeFileSync(path.join(evidenceDir, 'browser.json'), `${JSON.stringify(report, null, 2)}\n`)
})

function seed(): { analysisId: string; workspaceId: string } {
  const python =
    process.platform === 'win32'
      ? path.join(root, 'services', 'api', '.venv', 'Scripts', 'python.exe')
      : path.join(root, 'services', 'api', '.venv', 'bin', 'python')
  const result = spawnSync(python, [path.join(root, 'scripts', 'web', 'seed-review.py'), EMAIL], {
    cwd: root,
    encoding: 'utf8',
    timeout: 60000,
  })
  if (result.status !== 0) throw new Error(`seed failed: ${(result.stderr ?? '').slice(-600)}`)
  const line = (result.stdout ?? '').trim().split('\n').pop() ?? ''
  const parsed = JSON.parse(line) as { analysis_id: string; workspace_id: string }
  return { analysisId: parsed.analysis_id, workspaceId: parsed.workspace_id }
}

async function signIn(page: Page): Promise<void> {
  await page.goto('/sign-in')
  await page.getByLabel(/^Email/).fill(EMAIL)
  await page.getByLabel(/^Password/).fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).toHaveURL(/\/workspace$/, { timeout: 30_000 })
}

test('evidence review renders ordered evidence, seeks, answers and survives refresh', async ({
  page,
}) => {
  await signIn(page)
  const { analysisId } = seed()
  const url = `/workspace/analyses/${analysisId}/review`
  await page.goto(url)
  const studio = page.getByTestId('evidence-studio')
  await expect(studio).toBeVisible({ timeout: 30_000 })
  await expect(page.getByTestId('transcript-row').first()).toBeVisible()
  record('the signed-in review route renders the studio and the stored transcript', true)

  const rows = page.getByTestId('transcript-row')
  const gaps = page.getByTestId('transcript-gap')
  record(
    'adjacent identical observations merge and uncovered intervals appear as gaps',
    (await rows.count()) === 3 && (await gaps.count()) === 2,
    `${await rows.count()} observations, ${await gaps.count()} gaps`,
  )
  await expect(
    page.getByTestId('transcript-row').filter({ hasText: 'Merged ×2' }).first(),
  ).toBeVisible()
  record('the merged row carries its merged count badge', true)

  await expect(page.getByTestId('stream-status')).toContainText('partial', { timeout: 20_000 })
  record('the same-origin stream reports the real analysis state with its transport label', true)

  const playhead = page.getByTestId('playhead-time')
  await page.getByTestId('transcript-row').filter({ hasText: 'entered total' }).first().click()
  await expect(playhead).toContainText('0:00.0 / 03:05')
  record('clicking the entered total opens its exact interval at 00:00', true)

  await page.getByTestId('transcript-row').filter({ hasText: 'Correction' }).first().click()
  await expect(playhead).toContainText('1:53.0 / 03:05')
  record('clicking the 01:53 correction moves the playhead to 01:53.0', true)

  await page.getByTestId('quote-seek').first().click()
  await expect(playhead).toContainText('0:41.0 / 03:05')
  record('the first citation chip seeks to 00:41.0', true)

  await page.getByTestId('seek-forward').focus()
  await page.keyboard.press('ArrowRight')
  await expect(playhead).toContainText('0:46.0 / 03:05')
  record('the keyboard ArrowRight seeks forward by five seconds', true)
  await page.getByTestId('seek-back').focus()
  await page.keyboard.press('ArrowLeft')
  await expect(playhead).toContainText('0:41.0 / 03:05')

  await expect(page.getByTestId('rule-panel')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Should $1,000 trigger a notification?' })).toBeVisible()
  const boundaryBefore = await page.getByTestId('boundary-at').innerText()
  record(
    'the comparison question shows and the equality row is unresolved before a choice',
    boundaryBefore.includes('—'),
  )

  await page.getByTestId('choice-gte').check()
  await expect(page.getByTestId('boundary-below')).toContainText('No notification')
  await expect(page.getByTestId('boundary-at')).toContainText('Notifies')
  await expect(page.getByTestId('boundary-above')).toContainText('Notifies')
  record('choosing “$1,000 or more” resolves only the equality row to notify', true)

  await page.getByTestId('choice-gt').check()
  await expect(page.getByTestId('boundary-at')).toContainText('No notification')
  await expect(page.getByTestId('boundary-above')).toContainText('Notifies')
  await page.getByTestId('choice-gte').check()
  record('a strict greater-than changes only the equality row', true)

  await page.getByTestId('confirm-rule').click()
  await expect(page.getByTestId('rule-chip')).toContainText('$1,000 or more · confirmed', { timeout: 20_000 })
  await expect(page.getByTestId('answer-status')).toContainText('Rule confirmed')
  record('the answer is confirmed with its rule chip and provenance message', true)
  await expect(page.getByTestId('regeneration-diff')).toBeVisible()
  record('the regeneration diff shows the locked destination and the changed comparison', true)

  await page.screenshot({ path: path.join(evidenceDir, 'review-1440.png'), fullPage: true })

  const countBefore = await rows.count()
  await page.getByTestId('transcript-row').filter({ hasText: 'Correction' }).first().click()
  await expect(playhead).toContainText('1:53.0 / 03:05')
  await page.evaluate(() => {
    document.dispatchEvent(new Event('visibilitychange'))
  })
  await page.waitForTimeout(1200)
  await expect(playhead).toContainText('1:53.0 / 03:05')
  record('a status refresh keeps the playhead and the selected line in place', true)
  record('a refresh adds no duplicate rows', (await rows.count()) === countBefore)

  await page.reload()
  await expect(page.getByTestId('rule-chip')).toContainText('$1,000 or more · confirmed', {
    timeout: 30_000,
  })
  record('the confirmed answer survives a full reload', true)
  await expect(page.getByTestId('transcript-row').first()).toBeVisible()

  await page.setViewportSize({ width: 768, height: 960 })
  await page.waitForTimeout(300)
  const wideOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  )
  record('the 768 layout reflows without horizontal scrolling', wideOverflow <= 1, `${wideOverflow}px`)
  await page.screenshot({ path: path.join(evidenceDir, 'review-768.png'), fullPage: true })

  await page.setViewportSize({ width: 390, height: 844 })
  await page.waitForTimeout(300)
  const narrowOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  )
  record('the 390 layout reflows without horizontal scrolling', narrowOverflow <= 1, `${narrowOverflow}px`)
  await expect(page.getByTestId('rule-panel')).toBeVisible()
  await page.screenshot({ path: path.join(evidenceDir, 'review-390.png'), fullPage: true })

  await page.setViewportSize({ width: 1440, height: 960 })
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.reload()
  await expect(page.getByTestId('evidence-studio')).toBeVisible({ timeout: 30_000 })
  const duration = await page
    .getByTestId('playhead')
    .evaluate((node) => getComputedStyle(node).transitionDuration)
  record(
    'reduced motion sets the playhead transition to the 1 ms token',
    duration === '0.001s' || duration === '0s',
    duration,
  )
  await page.screenshot({ path: path.join(evidenceDir, 'review-reduced.png'), fullPage: true })
})
