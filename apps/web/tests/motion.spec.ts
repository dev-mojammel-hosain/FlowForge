import { expect, test } from '@playwright/test'

test.describe('motion behaviour', () => {
  test('headings reveal once in a group on a user action', async ({ page }) => {
    await page.goto('/gallery')
    const group = page.locator('#reveal-group')
    await page.getByRole('button', { name: 'Replay group reveal' }).click()
    const running = await group.evaluate((element) =>
      element.getAnimations().map((animation) => Number(animation.effect?.getTiming().duration ?? 0)),
    )
    expect(running.some((duration) => duration >= 200 && duration <= 260)).toBe(true)
    await expect(group).toHaveCSS('opacity', '1')
  })

  test('changed labels crossfade in reserved space and values update immediately', async ({ page }) => {
    await page.goto('/gallery')
    const status = page.getByTestId('operation-status')
    await expect(status).toContainText('In progress')
    await page.getByRole('button', { name: 'Set complete' }).click()
    await expect(status).toContainText('Complete')
    const labelDurations = await status.evaluate((element) =>
      Array.from(element.querySelectorAll('span')).flatMap((span) =>
        span.getAnimations().map((animation) => Number(animation.effect?.getTiming().duration ?? 0)),
      ),
    )
    expect(labelDurations.every((duration) => duration <= 180)).toBe(true)

    const bar = page.getByRole('progressbar', { name: 'Invoice check' })
    await page.locator('#feedback').getByRole('button', { name: 'Complete', exact: true }).click()
    expect(await bar.getAttribute('aria-valuenow')).toBe('100')
    expect(await bar.getAttribute('aria-valuetext')).toBe('Complete')
  })

  test('toast enters and exits without trapping focus', async ({ page }) => {
    await page.goto('/gallery')
    const trigger = page.getByRole('button', { name: 'Success toast' })
    await trigger.click()
    const toast = page.getByRole('status').filter({ hasText: 'Invoice confirmed' })
    await expect(toast).toBeVisible()
    await toast.getByRole('button', { name: 'Dismiss Invoice confirmed' }).click()
    await expect(toast).toBeHidden()
  })
})

test.describe('reduced motion', () => {
  test.use({ reducedMotion: 'reduce' })

  test('skeleton is static, labels swap instantly and animations are suppressed', async ({ page }) => {
    await page.goto('/gallery')
    const skeleton = page.locator('[data-reduced="true"]')
    await expect(skeleton).toBeVisible()
    const animationName = await skeleton
      .locator('span')
      .first()
      .evaluate((element) => getComputedStyle(element).animationName)
    expect(animationName).toBe('none')
    await expect(skeleton).toContainText('Loading invoice')

    await page.getByRole('button', { name: 'Success toast' }).click()
    const running = await page.evaluate(() =>
      document.getAnimations().map((animation) => Number(animation.effect?.getTiming().duration ?? 0)),
    )
    expect(running.every((duration) => duration <= 1)).toBe(true)

    await page.getByRole('button', { name: 'Replay group reveal' }).click()
    const reveal = await page
      .locator('#reveal-group')
      .evaluate((element) =>
        element.getAnimations().map((animation) => Number(animation.effect?.getTiming().duration ?? 0)),
      )
    expect(reveal.every((duration) => duration <= 1)).toBe(true)
  })

  test('the in-gallery switch forces reduced variants live', async ({ page }) => {
    await page.goto('/gallery')
    await page.locator('#reduced-motion').check()
    await expect(page.locator('[data-reduced-motion="true"]')).toHaveCount(1)
    await page.getByRole('tab', { name: 'Evidence' }).click()
    const running = await page.evaluate(() =>
      document.getAnimations().map((animation) => Number(animation.effect?.getTiming().duration ?? 0)),
    )
    expect(running.every((duration) => duration <= 1)).toBe(true)
  })

  test('reduced motion renders without hydration mismatch or console errors', async ({ page }) => {
    const errors: string[] = []
    page.on('console', (message) => {
      if (message.type() === 'error') errors.push(message.text())
    })
    page.on('pageerror', (error) => errors.push(error.message))
    await page.goto('/gallery')
    await page.evaluate(async () => {
      await document.fonts.ready
    })
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
    await expect(page.locator('[data-reduced-motion="true"]')).toHaveCount(1)
    expect(errors).toEqual([])
  })
})
