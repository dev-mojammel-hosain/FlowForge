import { expect, test } from '@playwright/test'
import * as fs from 'node:fs'
import * as path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const evidenceDir = path.resolve(here, '../../../evidence/B06')

test('captures sanitized D01 evidence for B06', async ({ page }) => {
  fs.mkdirSync(evidenceDir, { recursive: true })
  await page.goto('/gallery')
  await page.evaluate(async () => {
    await document.fonts.ready
  })

  await page.screenshot({ path: path.join(evidenceDir, 'gallery-light-1440.png'), fullPage: true })
  const dark = page.locator('[data-surface="media"]').first()
  await dark.screenshot({ path: path.join(evidenceDir, 'gallery-dark-chips.png') })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.screenshot({ path: path.join(evidenceDir, 'gallery-light-390.png'), fullPage: true })
  await page.setViewportSize({ width: 1440, height: 960 })

  await page.getByRole('tab', { name: 'Evidence' }).click()
  const indicatorSpans = await page.locator('#components [role="tablist"] > button > span').count()
  await page.getByRole('button', { name: 'Set complete' }).click()
  await page.waitForTimeout(40)
  const textDurations = await page.evaluate(() => {
    const root = document.querySelector('[data-testid="operation-status"]')
    if (root === null) return []
    return [root, ...Array.from(root.querySelectorAll('*'))].flatMap((node) =>
      node.getAnimations().map((animation) => Number(animation.effect?.getTiming().duration ?? 0)),
    )
  })
  await page.getByRole('button', { name: 'Success toast' }).click()
  await page.waitForTimeout(60)
  const toastDurations = await page.evaluate(() => {
    const toast = document.querySelector('#feedback [data-tone="success"]')
    if (toast === null) return []
    return [toast, toast.parentElement, ...Array.from(toast.querySelectorAll('*'))]
      .filter((node): node is Element => node !== null)
      .flatMap((node) => node.getAnimations().map((animation) => Number(animation.effect?.getTiming().duration ?? 0)))
  })

  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.reload()
  await page.evaluate(async () => {
    await document.fonts.ready
  })
  await expect(page.locator('[data-reduced="true"]')).toBeVisible()
  await page.getByRole('tab', { name: 'Evidence' }).click()
  const reducedDurations = await page.evaluate(() =>
    document.getAnimations().map((animation) => Number(animation.effect?.getTiming().duration ?? 0)),
  )
  await page.screenshot({ path: path.join(evidenceDir, 'gallery-reduced-1440.png'), fullPage: true })

  const trace = {
    batch: 'B06',
    capturedAt: new Date().toISOString(),
    viewports: { wide: 1440, narrow: 390 },
    regular: {
      textTransitionDurationsMs: textDurations,
      toastDurationsMs: toastDurations,
      tabIndicator: {
        present: indicatorSpans > 0,
        note: 'One shared indicator driven by Motion layout projection; declared tier is 180 ms.',
      },
    },
    reduced: { durationsMs: reducedDurations },
    note: 'Sanitized animation durations read from Element.getAnimations() (WAAPI-backed Motion and CSS). Layout projection is reported separately; no tokens, secrets or private media.',
  }
  fs.writeFileSync(path.join(evidenceDir, 'motion-trace.json'), `${JSON.stringify(trace, null, 2)}\n`, 'utf8')
  expect(reducedDurations.every((duration) => duration <= 1)).toBe(true)
})
