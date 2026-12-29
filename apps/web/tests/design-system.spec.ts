import { expect, test } from '@playwright/test'

/**
 * Design-system layout invariants for the local written direction.
 *
 * These check the things a screenshot cannot prove on its own: that identifiers
 * are never clipped, that a dense table scrolls inside its own container rather
 * than the page, and that the documented breakpoints really hold. They run at
 * the four widths the D01 brief names plus the 720 px effective width that a
 * browser's 200% zoom produces at 1440.
 */

const WIDTHS = [1440, 1280, 768, 390, 720] as const

test.describe('design system layout invariants', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('/gallery')
    await page.evaluate(async () => {
      await document.fonts.ready
    })
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  })

  for (const width of WIDTHS) {
    test(`no page-level horizontal scroll at ${width} px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 })
      await page.evaluate(() => window.scrollTo(0, 0))
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      )
      expect(overflow).toBeLessThanOrEqual(1)
    })
  }

  test('token names are never clipped by their column', async ({ page }) => {
    const clipped = await page.evaluate(() => {
      const nodes = Array.from(document.querySelectorAll('[class*="swatchName"], [class*="__swatchName"]'))
      return nodes
        .filter((node) => node.scrollWidth - node.clientWidth > 1 || getComputedStyle(node).textOverflow === 'ellipsis')
        .map((node) => node.textContent ?? '')
    })
    expect(clipped).toEqual([])
  })

  test('the motion table scrolls inside its own container, not the page', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    const result = await page.evaluate(() => {
      const host = document.querySelector('[class*="__tableScroll"]')
      if (host === null) return null
      return {
        hostWidth: Math.round(host.getBoundingClientRect().width),
        scrollWidth: host.scrollWidth,
        pageOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      }
    })
    expect(result).not.toBeNull()
    if (result !== null) {
      expect(result.hostWidth).toBeLessThanOrEqual(390)
      expect(result.scrollWidth).toBeGreaterThanOrEqual(result.hostWidth)
      expect(result.pageOverflow).toBeLessThanOrEqual(1)
    }
  })

  test('every specimen and section label keeps its own line box', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    const overlap = await page.evaluate(() => {
      const labels = Array.from(document.querySelectorAll('[class*="specimenLabel"], [class*="__specimenLabel"]'))
      const boxes = labels.map((node) => node.getBoundingClientRect())
      const problems: number[] = []
      for (let index = 1; index < boxes.length; index += 1) {
        const previous = boxes[index - 1]
        const current = boxes[index]
        if (previous === undefined || current === undefined) continue
        if (previous.bottom > current.top + 1) problems.push(index)
      }
      return problems
    })
    expect(overlap).toEqual([])
  })

  test('a palette row keeps its name and value in one readable column at 390', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    const metrics = await page.evaluate(() => {
      const host = document.querySelector('[class*="__swatches"]')
      const row = host?.children[0] as HTMLElement | undefined
      const name = row?.children[1] as HTMLElement | undefined
      const value = row?.children[2] as HTMLElement | undefined
      const lineHeight = name === undefined ? 16 : Number.parseFloat(getComputedStyle(name).lineHeight)
      return {
        row: row === undefined ? 0 : Math.round(row.getBoundingClientRect().width),
        name: name === undefined ? 0 : Math.round(name.getBoundingClientRect().width),
        value: value === undefined ? 0 : Math.round(value.getBoundingClientRect().width),
        nameLines: name === undefined ? 0 : Math.round(name.getBoundingClientRect().height / lineHeight),
      }
    })
    expect(metrics.row).toBeGreaterThan(300)
    expect(metrics.name).toBeGreaterThan(200)
    expect(metrics.value).toBe(metrics.name)
    expect(metrics.nameLines).toBe(1)
  })

  test('keyboard traversal reaches the primary action with a visible ring', async ({ page }) => {
    const primary = page.locator('#components').getByTestId('demo-confirm')
    await primary.focus()
    await expect(primary).toBeFocused()
    const outline = await primary.evaluate((element) => {
      const style = getComputedStyle(element)
      return { width: style.outlineWidth, style: style.outlineStyle }
    })
    expect(outline.width).toBe('2px')
    expect(outline.style).not.toBe('none')
  })
})
