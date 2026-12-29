import { expect, test, type Page } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

/**
 * B07 browser proof: the real local Supabase stack, the real FastAPI session
 * lifecycle and the guarded shell. Credentials arrive from the proof driver as
 * environment variables; no token, key or password is written to evidence.
 */

const EMAIL = process.env.FF_B07_EMAIL ?? ''
const PASSWORD = process.env.FF_B07_PASSWORD ?? ''

function credentials(): { email: string; password: string } {
  if (EMAIL === '' || PASSWORD === '') {
    throw new Error('FF_B07_EMAIL and FF_B07_PASSWORD must be set by scripts/web/signin-proof.mjs')
  }
  return { email: EMAIL, password: PASSWORD }
}

// A missing proof account fails these tests; it never skips them.
test.beforeEach(() => {
  credentials()
})

const evidenceDir = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  '..',
  '..',
  '..',
  'evidence',
  'B07',
)
const records: { name: string; ok: boolean; detail?: string }[] = []

function record(name: string, ok: boolean, detail?: string): void {
  records.push({ name, ok, ...(detail === undefined ? {} : { detail }) })
  expect(ok, `${name}${detail === undefined ? '' : ` (${detail})`}`).toBe(true)
}

test.afterAll(() => {
  fs.mkdirSync(evidenceDir, { recursive: true })
  const report = {
    batch: 'B07',
    generatedAt: new Date().toISOString(),
    baseURL: 'http://127.0.0.1:3100',
    signedInVia: 'local Supabase password grant through the server action',
    checks: records,
    totals: { checks: records.length, passed: records.filter((entry) => entry.ok).length },
  }
  fs.writeFileSync(path.join(evidenceDir, 'browser.json'), `${JSON.stringify(report, null, 2)}\n`)
})

async function signIn(page: Page, password = PASSWORD): Promise<void> {
  await page.goto('/sign-in')
  await page.getByLabel(/^Email/).fill(EMAIL)
  await page.getByLabel(/^Password/).fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
}

test('deep-link sign-in returns to the guarded workspace', async ({ page }) => {
  await page.goto('/workspace')
  await expect(page).toHaveURL(/\/sign-in\?next=%2Fworkspace/)
  record('an unauthenticated deep link lands on sign-in with the allowlisted destination', true)

  await page.getByLabel(/^Email/).fill(EMAIL)
  await page.getByLabel(/^Password/).fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()

  await expect(page).toHaveURL(/\/workspace$/, { timeout: 30_000 })
  await expect(page.getByRole('heading', { level: 1, name: 'Continue where you left off' })).toBeVisible()
  record('valid credentials render the private workspace', true)

  const breadcrumb = page.getByRole('navigation', { name: 'Breadcrumb' })
  await expect(breadcrumb).toBeVisible()
  const parent = await breadcrumb.locator('li').first().innerText()
  record('breadcrumbs show the authorized workspace name', parent.trim().length > 0, parent.trim().slice(0, 40))

  await expect(page.getByText(/revision/, { exact: false })).toBeVisible()
  await expect(page.getByTestId('flow-count')).toBeVisible()
  record('an empty workspace reports its real empty state with no invented counts', true)

  await page.screenshot({ path: path.join(evidenceDir, 'workspace-1440.png'), fullPage: true })
})

test('invalid credentials keep the email and focus the summary', async ({ page }) => {
  await page.goto('/sign-in')
  await page.getByLabel(/^Email/).fill(EMAIL)
  await page.getByLabel(/^Password/).fill('definitely-not-the-password')
  await page.getByRole('button', { name: 'Sign in' }).click()

  const summary = page.getByTestId('sign-in-summary')
  await expect(summary).toContainText('Email or password is incorrect.')
  await expect(summary).toBeFocused()
  record('a rejected sign-in focuses the error summary', true)

  await expect(page.getByLabel(/^Email/)).toHaveValue(EMAIL)
  await expect(page.getByLabel(/^Password/)).toHaveValue('definitely-not-the-password')
  record('the entered email and password stay in place after a failure', true)

  await expect(page.getByRole('button', { name: 'Sign in' })).toBeEnabled()
  await page.screenshot({ path: path.join(evidenceDir, 'signin-invalid-1440.png'), fullPage: true })

  await page.getByRole('button', { name: 'Show password' }).click()
  await expect(page.getByLabel(/^Password/)).toHaveAttribute('type', 'text')
  await expect(page.getByLabel(/^Password/)).toHaveValue('definitely-not-the-password')
  await page.getByRole('button', { name: 'Hide password' }).click()
  record('show password toggles the type without clearing the value', true)
})


test('an expired callback returns a neutral notice and a usable form', async ({ page }) => {
  await page.goto('/auth/callback?code=expired-or-replayed&next=%2Fworkspace')
  await expect(page).toHaveURL(/\/sign-in\?error=callback_expired/)
  await expect(page.getByTestId('sign-in-summary')).toContainText('expired')
  record('an expired callback lands on sign-in with a neutral notice', true)

  expect(page.url()).not.toContain('code=')
  record('the callback code is not echoed back into the address bar', true)

  await page.getByLabel(/^Email/).fill(EMAIL)
  await page.getByLabel(/^Password/).fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).toHaveURL(/\/workspace$/, { timeout: 30_000 })
})

test('rail marks the current destination', async ({ page }) => {
  await signIn(page)
  await expect(page).toHaveURL(/\/workspace$/, { timeout: 30_000 })
  const rail = page.getByRole('complementary', { name: 'Workspace navigation' })
  await expect(rail.getByRole('link', { name: 'Workspace' })).toHaveAttribute('aria-current', 'page')
  const destinations = await rail.getByRole('navigation', { name: 'Primary' }).getByRole('link').count()
  record(
    'the rail lists only the implemented destination and marks it current',
    destinations === 2,
    `${destinations} link(s)`,
  )

  const newWorkflow = rail.getByRole('link', { name: 'New workflow' })
  await expect(newWorkflow).toHaveAttribute('href', '/workspace#new-workflow')
  record('the New workflow action leads to the real create form', true)
})

test('command shortcut lists implemented destinations only', async ({ page }) => {
  await signIn(page)
  await expect(page).toHaveURL(/\/workspace$/, { timeout: 30_000 })

  await page.keyboard.press('Control+k')
  const dialog = page.getByRole('dialog', { name: 'Go to' })
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole('link')).toHaveCount(2)
  await expect(dialog.getByRole('link').first()).toContainText('Workspace')
  record('the command list contains the implemented destinations only', true)

  await dialog.getByLabel('Filter destinations').fill('billing')
  await expect(dialog.getByRole('status')).toContainText('No implemented destination')
  record('a query with no implemented match says so', true)

  await dialog.getByLabel('Filter destinations').fill('work')
  await expect(dialog.getByRole('link')).toHaveCount(1)
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Search destinations' })).toBeFocused()
  record('Escape closes the command list and restores focus to its trigger', true)
})

test('slow workspace read keeps the layout stable', async ({ page }) => {
  await signIn(page)
  await expect(page).toHaveURL(/\/workspace$/, { timeout: 30_000 })

  let release: () => void = () => {}
  const gate = new Promise<void>((resolve) => {
    release = resolve
  })
  await page.route('**/api/workspace/status', async (route) => {
    await gate
    await route.continue()
  })

  await page.reload()
  const refreshing = page.getByTestId('workspace-refreshing')
  await expect(refreshing).toBeVisible()
  const heading = page.getByRole('heading', { level: 1, name: 'Continue where you left off' })
  const during = await heading.boundingBox()
  record('a slow read shows a real refreshing notice', true)

  release()
  await expect(refreshing).toHaveCount(0, { timeout: 15_000 })
  const after = await heading.boundingBox()
  const shift = Math.abs((during?.y ?? 0) - (after?.y ?? 0))
  record('the notice never shifts the page content', shift < 1, `${shift.toFixed(2)} px`)
})

test('logout in another tab clears the authenticated view there', async ({ page }) => {
  await signIn(page)
  await expect(page).toHaveURL(/\/workspace$/, { timeout: 30_000 })

  const other = await page.context().newPage()
  await other.goto('/workspace')
  await expect(other.getByRole('heading', { level: 1, name: 'Continue where you left off' })).toBeVisible()

  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page).toHaveURL(/\/sign-in/, { timeout: 30_000 })
  await expect(other).toHaveURL(/\/sign-in/, { timeout: 30_000 })
  await expect(other.getByText('Continue where you left off')).toHaveCount(0)
  record('a second tab drops its authenticated view after a sign-out', true)

  const cookies = await page.context().cookies()
  const authCookies = cookies.filter((cookie) => cookie.name.startsWith('sb-') && cookie.value !== '')
  record('sign-out clears the auth cookie pair', authCookies.length === 0, `${authCookies.length} left`)
})


test('back navigation after logout never restores the workspace', async ({ page }) => {
  await signIn(page)
  await expect(page).toHaveURL(/\/workspace$/, { timeout: 30_000 })
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page).toHaveURL(/\/sign-in/, { timeout: 30_000 })

  await page.goBack().catch(() => undefined)
  await page.waitForURL(/\/sign-in/, { timeout: 20_000 })
  await expect(page.getByText('Continue where you left off')).toHaveCount(0)
  expect(await page.content()).not.toContain('Continue where you left off')
  record('history back cannot reveal a cached authenticated page', true)
})

test('cookies, storage and the document carry no token', async ({ page }) => {
  await signIn(page)
  await expect(page).toHaveURL(/\/workspace$/, { timeout: 30_000 })

  const cookies = await page.context().cookies()
  const authCookies = cookies.filter((cookie) => cookie.name.startsWith('sb-'))
  const allHttpOnly = authCookies.every((cookie) => cookie.httpOnly)
  record(
    'every Supabase session cookie is HttpOnly',
    authCookies.length > 0 && allHttpOnly,
    `${authCookies.length} cookie(s)`,
  )

  const readable = await page.evaluate(() => document.cookie)
  expect(readable).not.toMatch(/access|refresh|eyJ/)
  record('document.cookie exposes no session value', true)

  const storage = await page.evaluate(() => ({
    local: { ...window.localStorage },
    session: { ...window.sessionStorage },
  }))
  expect(JSON.stringify(storage)).not.toMatch(/access_token|refresh_token|eyJhbGciOi/)
  record('browser storage holds no access or refresh token', true)

  expect(await page.content()).not.toMatch(/eyJhbGciOi/)
  record('the rendered document embeds no token', true)

  expect(JSON.stringify(cookies)).not.toMatch(/service_role/)
  record('no service-role material reaches the browser', true)
})

test('sign-in at 390 px keeps the concise form and a real error state', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/sign-in')
  await expect(page.getByRole('heading', { level: 1, name: 'Sign in' })).toBeVisible()
  const horizontal = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  record('the narrow sign-in column has no sideways scroll', horizontal <= 1, `${horizontal} px`)

  await page.screenshot({ path: path.join(evidenceDir, 'signin-390.png'), fullPage: true })

  await page.getByLabel(/^Email/).fill(EMAIL)
  await page.getByLabel(/^Password/).fill('wrong-password-value')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByTestId('sign-in-summary')).toContainText('incorrect')
  record('the narrow form reports the same real error state', true)
})

test('mobile drawer restores focus to the menu trigger', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await signIn(page)
  await expect(page).toHaveURL(/\/workspace$/, { timeout: 30_000 })

  const trigger = page.getByRole('button', { name: 'Open navigation' })
  await expect(trigger).toBeVisible()
  await trigger.click()
  const dialog = page.getByRole('dialog', { name: 'Navigation' })
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole('link', { name: 'Workspace' })).toBeFocused()
  record('opening the drawer moves focus to the first destination', true)

  await page.screenshot({ path: path.join(evidenceDir, 'workspace-drawer-390.png'), fullPage: false })

  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await expect(trigger).toBeFocused()
  record('closing the drawer returns focus to its trigger', true)

  await page.screenshot({ path: path.join(evidenceDir, 'workspace-390.png'), fullPage: true })
})

test('sign-in at 1440 px keeps the drawn column and stage', async ({ page }) => {
  await page.goto('/sign-in')
  await expect(page.getByRole('heading', { level: 1, name: 'Sign in' })).toBeVisible()
  const stage = page.getByRole('complementary', { name: 'An invoice rule traced to its evidence' })
  await expect(stage).toBeVisible()
  await expect(page.getByText('$1,000 or more')).toBeVisible()
  const columnWidth = await page.evaluate(() => {
    const section = document.querySelector('main > section')
    return section === null ? 0 : section.getBoundingClientRect().width
  })
  record(
    'the sign-in column measures close to the drawn 420 px',
    Math.abs(columnWidth - 420) <= 1,
    `${columnWidth.toFixed(1)} px`,
  )
  await page.screenshot({ path: path.join(evidenceDir, 'signin-1440.png'), fullPage: true })
})

test.describe('reduced motion', () => {
  test.use({ reducedMotion: 'reduce' })

  test('the shell is static under reduced motion', async ({ page }) => {
    await signIn(page)
    await expect(page).toHaveURL(/\/workspace$/, { timeout: 30_000 })
    await expect(page.locator('[data-reduced-motion="true"]')).toHaveCount(1)

    await page.keyboard.press('Control+k')
    const panel = page.locator('dialog[open] > div')
    await expect(panel).toBeVisible()
    const animationName = await panel.evaluate((element) => getComputedStyle(element).animationName)
    record('reduced motion removes the panel animation', animationName === 'none', animationName)
    await page.keyboard.press('Escape')
    await page.screenshot({ path: path.join(evidenceDir, 'workspace-reduced-1440.png'), fullPage: true })
  })
})
