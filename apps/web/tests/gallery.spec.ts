import { expect, test } from '@playwright/test'

test.describe('D01 component gallery', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('/gallery')
    await page.evaluate(async () => {
      await document.fonts.ready
    })
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  })

  test('renders without hydration mismatch, invisible SSR text or console errors', async ({ page }) => {
    const errors: string[] = []
    page.on('console', (message) => {
      if (message.type() === 'error') errors.push(message.text())
    })
    page.on('pageerror', (error) => errors.push(error.message))
    await page.reload()
    await page.evaluate(async () => {
      await document.fonts.ready
    })
    const heading = page.getByRole('heading', { level: 1 })
    await expect(heading).toBeVisible()
    expect(await heading.evaluate((element) => getComputedStyle(element).opacity)).toBe('1')
    expect(await heading.evaluate((element) => getComputedStyle(element).color)).toBe('rgb(22, 33, 29)')
    expect(await page.evaluate(() => document.fonts.status)).toBe('loaded')
    expect(errors).toEqual([])
  })

  test('light and dark surfaces match the stored baselines', async ({ page }) => {
    await expect(page).toHaveScreenshot('gallery-light-1440.png', { fullPage: true })
    const dark = page.locator('[data-surface="media"]').first()
    await expect(dark).toHaveScreenshot('gallery-dark-chips.png')
    await page.setViewportSize({ width: 390, height: 844 })
    await expect(page).toHaveScreenshot('gallery-light-390.png', { fullPage: true })
  })

  test('button states respond to keyboard and press', async ({ page }) => {
    const demo = page.getByTestId('demo-confirm')
    await demo.focus()
    await expect(demo).toBeFocused()
    await page.keyboard.press('Enter')
    await expect(demo).toHaveAttribute('aria-busy', 'true')
    await expect(demo).toHaveText(/Confirmed/, { timeout: 5000 })
    const cancel = await page.locator('#components').getByRole('button', { name: 'Cancel' }).boundingBox()
    expect(cancel).not.toBeNull()
    if (cancel !== null) expect(cancel.height).toBeGreaterThanOrEqual(44)
    await expect(page.locator('#components').getByRole('button', { name: 'Disabled', exact: true })).toBeDisabled()
  })

  test('field focus and error states are announced', async ({ page }) => {
    const input = page.locator('#vendor-default')
    await input.focus()
    await expect(input).toBeFocused()
    expect(await input.evaluate((element) => getComputedStyle(element).outlineColor)).toBe('rgb(0, 98, 73)')
    const box = await input.boundingBox()
    expect(box).not.toBeNull()
    if (box !== null) expect(box.height).toBeGreaterThanOrEqual(44)
    await expect(page.locator('#vendor-error')).toHaveAttribute('aria-invalid', 'true')
    await expect(page.locator('#vendor-error-error')).toContainText('7-digit vendor ID')
    await expect(page.locator('#vendor-disabled')).toBeDisabled()
    await expect(page.locator('#vendor-readonly')).toHaveAttribute('readonly', '')
  })

  test('icon buttons keep 44 px targets', async ({ page }) => {
    for (const name of ['Previous frame', 'Next frame', 'Copy timecode', 'Pause playback']) {
      const box = await page.getByRole('button', { name }).boundingBox()
      expect(box, `${name} is missing`).not.toBeNull()
      if (box !== null) {
        expect(box.width).toBeGreaterThanOrEqual(44)
        expect(box.height).toBeGreaterThanOrEqual(44)
      }
    }
    await expect(page.getByRole('button', { name: 'Unavailable' })).toBeDisabled()
  })

  test('checkbox supports space and mixed state', async ({ page }) => {
    const include = page.locator('#include-evidence')
    await expect(include).toBeChecked()
    await include.focus()
    await page.keyboard.press('Space')
    await expect(include).not.toBeChecked()
    const mixed = await page.locator('#mixed-evidence').evaluate((element) => (element as HTMLInputElement).indeterminate)
    expect(mixed).toBe(true)
    await expect(page.locator('#disabled-evidence')).toBeDisabled()
    await expect(page.locator('#invalid-evidence')).toHaveAttribute('aria-invalid', 'true')
  })

  test('tabs use one shared indicator and arrow keys', async ({ page }) => {
    await page.getByRole('tab', { name: 'Evidence' }).click()
    await expect(page.getByRole('tab', { name: 'Evidence' })).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByRole('tabpanel')).toContainText('two statements')
    await page.getByRole('tab', { name: 'Evidence' }).press('ArrowRight')
    await expect(page.getByRole('tab', { name: 'Focus' })).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByRole('tab', { name: 'Focus' })).toBeFocused()
    await expect(page.getByRole('tab', { selected: true })).toHaveCount(1)
  })

  test('rows keep selection through a keyed reorder', async ({ page }) => {
    const selected = page.locator('tr[data-selected="true"]')
    await expect(selected).toHaveCount(1)
    await expect(selected).toContainText('IMV-642')
    await page.getByRole('button', { name: 'Reverse row order' }).click()
    await expect(selected).toHaveCount(1)
    await expect(selected).toContainText('IMV-642')
    await expect(page.locator('tr[data-error="true"]')).toContainText('Check vendor')
  })

  test('progress exposes real values and states', async ({ page }) => {
    const bar = page.getByRole('progressbar', { name: 'Invoice check' })
    await expect(bar).toHaveAttribute('aria-valuenow', '64')
    await page.locator('#feedback').getByRole('button', { name: 'Complete', exact: true }).click()
    await expect(bar).toHaveAttribute('aria-valuenow', '100')
    await expect(bar).toHaveAttribute('aria-valuetext', 'Complete')
    await page.locator('#feedback').getByRole('button', { name: 'Error', exact: true }).click()
    await expect(bar).toHaveAttribute('aria-valuetext', 'Error')
    await page.locator('#feedback').getByRole('button', { name: 'Reset', exact: true }).click()
    await expect(bar).toHaveAttribute('aria-valuenow', '64')
  })

  test('status pills and index items match the drawn states', async ({ page }) => {
    for (const label of ['Ready', 'Needs review', 'Error', 'Pending']) {
      await expect(page.locator('#feedback').getByText(label, { exact: true }).first()).toBeVisible()
    }
    await expect(
      page.getByRole('navigation', { name: 'Library chapters' }).getByRole('link', { name: 'Foundations' }),
    ).toHaveAttribute('aria-current', 'page')
    await expect(page.getByRole('link', { name: 'Handoff' })).toHaveAttribute('aria-disabled', 'true')
  })

  test('dropdown supports keyboard open, select and Escape', async ({ page }) => {
    const combo = page.getByRole('combobox', { name: 'Library scope' })
    const list = page.getByRole('listbox')
    await combo.click()
    await expect(list).toBeVisible()
    await page.keyboard.press('ArrowDown')
    await page.keyboard.press('Enter')
    await expect(combo).toContainText('Evidence')
    await combo.click()
    await expect(list).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(list).toBeHidden()
  })

  test('evidence chips keep focus, selection and timecode', async ({ page }) => {
    const chip = page.getByRole('button', { name: /00:12:05 Hold/ })
    await chip.click()
    await expect(chip).toHaveAttribute('aria-pressed', 'true')
    await expect(page.getByRole('button', { name: /00:12:48 Disabled/ })).toBeDisabled()
    await expect(chip).toContainText('00:12:05')
  })
})

test.describe('touch layout', () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })

  test('tap targets respond at the narrow composition', async ({ page }) => {
    await page.goto('/gallery')
    await page.evaluate(async () => {
      await document.fonts.ready
    })
    const chip = page.getByRole('button', { name: /00:12:05 Hold/ })
    await chip.tap()
    await expect(chip).toHaveAttribute('aria-pressed', 'true')
    const tab = page.getByRole('tab', { name: 'Evidence' })
    await tab.tap()
    await expect(tab).toHaveAttribute('aria-selected', 'true')
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    )
    expect(overflow).toBeLessThanOrEqual(1)
  })
})
