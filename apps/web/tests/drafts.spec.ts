import { expect, test, type Page } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

/**
 * B08 browser proof: the dashboard reads real tenant flows, search is real, the
 * reset dialog restores only the sample, and a stale rename is refused without
 * writing. Every draft is provisional: no control can start work.
 */

const EMAIL = process.env.FF_B07_EMAIL ?? ''
const PASSWORD = process.env.FF_B07_PASSWORD ?? ''
const evidenceDir = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  '..',
  '..',
  '..',
  'evidence',
  'B08',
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
        batch: 'B08',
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

async function createFlow(page: Page, name: string): Promise<void> {
  await page.getByLabel('New workflow name').fill(name)
  await page.getByRole('button', { name: 'Create draft' }).click()
  await expect(page.getByRole('cell', { name, exact: false }).first()).toBeVisible()
}

test('resetting the sample shows a labelled fixture and no way to run it', async ({ page }) => {
  await signIn(page)
  const sampleRows = page.getByTestId('flow-row').filter({ hasText: 'Invoice intake (sample)' })
  if ((await sampleRows.count()) === 0) {
    await page.getByRole('button', { name: 'Reset sample' }).click()
    const dialog = page.getByRole('dialog', { name: 'Reset the synthetic sample?' })
    await expect(dialog).toBeVisible()
    await expect(dialog).toContainText('Your own workflows, names and drafts are kept')
    await dialog.getByRole('button', { name: 'Reset sample' }).click()
    await expect(dialog).toHaveCount(0)
  }

  await expect(sampleRows).toHaveCount(1)
  await expect(sampleRows.getByText('Sample', { exact: true })).toBeVisible()
  await expect(sampleRows.getByText('pending · not executable')).toBeVisible()
  record('the sample is a labelled, non-executable fixture', true)

  const runControls = await page.getByRole('button', { name: /run|execute|deploy/i }).count()
  record('no control can trigger an effect from a draft', runControls === 0, `${runControls} control(s)`)

  await page.screenshot({ path: path.join(evidenceDir, 'workspace-drafts-1440.png'), fullPage: true })
})


test('a created draft appears in the real list and search filters by name', async ({ page }) => {
  await signIn(page)
  const name = `Refund intake ${Date.now().toString().slice(-6)}`
  await createFlow(page, name)
  record('a created draft appears in the tenant list', true, name)

  await page.getByLabel('Search workflows by name').fill('refund intake')
  await page.getByRole('button', { name: 'Search', exact: true }).click()
  await expect(page).toHaveURL(/q=refund/)
  await expect(page.getByTestId('flow-count')).toHaveText(/matching/i)
  await expect(page.getByTestId('flow-row').filter({ hasText: name })).toHaveCount(1)
  record('the name search returns the matching workflow', true)

  await page.getByLabel('Search workflows by name').fill('no-such-workflow-name')
  await page.getByRole('button', { name: 'Search', exact: true }).click()
  await expect(page.getByTestId('flows-empty')).toContainText('No workflow name contains')
  await expect(page.getByTestId('flow-row')).toHaveCount(0)
  record('a search with no match says so instead of showing an empty table', true)

  await page.getByRole('link', { name: 'Clear' }).click()
  await expect(page.getByTestId('flow-row').filter({ hasText: name })).toHaveCount(1)
})

test('a stale rename is refused and changes nothing', async ({ page }) => {
  await signIn(page)
  const name = `Stale rename ${Date.now().toString().slice(-6)}`
  await createFlow(page, name)

  const row = page.getByTestId('flow-row').filter({ hasText: name })
  await row.locator('summary').click()
  await row.getByLabel('Workflow name').fill(`${name} from tab A`)

  const other = await page.context().newPage()
  await other.goto('/workspace')
  const otherRow = other.getByTestId('flow-row').filter({ hasText: name })
  await otherRow.locator('summary').click()
  await otherRow.getByLabel('Workflow name').fill(`${name} from tab B`)
  await otherRow.getByRole('button', { name: 'Save name' }).click()
  await expect(other.getByText(`Renamed to “${name} from tab B”.`)).toBeVisible()
  record('the second tab renames under the current revision', true)

  await row.getByRole('button', { name: 'Save name' }).click()
  await expect(
    row.getByText('This workflow changed in another place; reload before renaming.'),
  ).toBeVisible()
  await expect(row.getByRole('link', { name: 'Reload the workspace' })).toBeVisible()
  record('the stale form reports a conflict and offers a reload', true)

  await page.reload()
  const refreshed = page.getByTestId('flow-row').filter({ hasText: name })
  await expect(refreshed).toContainText(`${name} from tab B`)
  await expect(page.getByText(`${name} from tab A`)).toHaveCount(0)
  record('the refused rename wrote nothing', true)
})

test('reset restores the sample twice and keeps the user flow intact', async ({ page }) => {
  await signIn(page)
  const ownName = `Kept flow ${Date.now().toString().slice(-6)}`
  await createFlow(page, ownName)

  for (const round of [1, 2]) {
    await page.getByRole('button', { name: 'Reset sample' }).click()
    const dialog = page.getByRole('dialog', { name: 'Reset the synthetic sample?' })
    await dialog.getByRole('button', { name: 'Reset sample' }).click()
    await expect(dialog).toHaveCount(0)
    record(`sample reset ${round} completed`, true)
  }

  const own = page.getByTestId('flow-row').filter({ hasText: ownName })
  await expect(own).toHaveCount(1)
  await expect(own).not.toContainText('Sample')
  await expect(
    page.getByTestId('flow-row').filter({ hasText: 'Invoice intake (sample)' }),
  ).toHaveCount(1)
  record('two resets kept the user’s own workflow untouched', true)

  await page.screenshot({ path: path.join(evidenceDir, 'workspace-reset-1440.png'), fullPage: true })
})
