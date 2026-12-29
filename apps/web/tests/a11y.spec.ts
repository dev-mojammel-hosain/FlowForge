import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'

async function loadGallery(page: import('@playwright/test').Page) {
  await page.goto('/gallery')
  await page.evaluate(async () => {
    await document.fonts.ready
  })
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
}

test.describe('accessibility', () => {
  test('axe finds no serious or critical violations on light or dark surfaces', async ({ page }) => {
    await loadGallery(page)
    const light = await new AxeBuilder({ page })
      .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
      .analyze()
    const lightSerious = light.violations.filter(
      (violation) => violation.impact === 'serious' || violation.impact === 'critical',
    )
    expect(lightSerious, JSON.stringify(lightSerious, null, 2)).toEqual([])

    const dark = await new AxeBuilder({ page }).include('[data-surface="media"]').analyze()
    const darkSerious = dark.violations.filter(
      (violation) => violation.impact === 'serious' || violation.impact === 'critical',
    )
    expect(darkSerious, JSON.stringify(darkSerious, null, 2)).toEqual([])
  })

  test('tooltip is reachable by keyboard and never hover-only', async ({ page }) => {
    await page.goto('/gallery')
    const trigger = page.getByRole('button', { name: 'Hold to preview' })
    await trigger.focus()
    const tooltip = page.getByRole('tooltip')
    await expect(tooltip).toBeVisible()
    await expect(tooltip).toContainText('Focus opens this tooltip too')
    await page.keyboard.press('Escape')
    await expect(tooltip).toBeHidden()
  })

  test('dialog traps focus, restores it and closes on Escape', async ({ page }) => {
    await page.goto('/gallery')
    const trigger = page.locator('#feedback').getByRole('button', { name: 'Confirm invoice' })
    await trigger.focus()
    await page.keyboard.press('Enter')
    const dialog = page.getByRole('dialog')
    await expect(dialog).toBeVisible()
    const confirm = dialog.getByRole('button', { name: 'Confirm', exact: true })
    await expect(confirm).toBeFocused()
    for (let step = 0; step < 4; step += 1) {
      await page.keyboard.press('Tab')
      const inside = await dialog.evaluate((element) => element.contains(document.activeElement))
      expect(inside).toBe(true)
    }
    await page.keyboard.press('Escape')
    await expect(dialog).toBeHidden()
    await expect(trigger).toBeFocused()
  })

  test('focus stays visible and 390 px reflow never scrolls sideways', async ({ page }) => {
    await page.goto('/gallery')
    await page.keyboard.press('Tab')
    const outline = await page.evaluate(() => getComputedStyle(document.activeElement ?? document.body).outlineWidth)
    expect(outline).toBe('2px')

    await page.setViewportSize({ width: 390, height: 844 })
    await page.evaluate(() => window.scrollTo(0, 0))
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    )
    expect(overflow).toBeLessThanOrEqual(1)
    for (const name of ['Previous frame', 'Next frame']) {
      const box = await page.getByRole('button', { name }).boundingBox()
      expect(box).not.toBeNull()
      if (box !== null) expect(box.height).toBeGreaterThanOrEqual(44)
    }

    // 720 px effective width is the layout a browser's 200% zoom produces at 1440.
    await page.setViewportSize({ width: 720, height: 960 })
    await page.evaluate(() => window.scrollTo(0, 0))
    const zoomedOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    )
    expect(zoomedOverflow).toBeLessThanOrEqual(1)
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  })
})
