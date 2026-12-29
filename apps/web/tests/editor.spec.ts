import { expect, test, type Page } from '@playwright/test'
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

/**
 * B17 browser proof: workflow list editor and saved scenarios (D07).
 *
 * The synthetic editor fixture is seeded into the proof account's personal
 * workspace (scripts/web/seed-editor.py) and removed with the account by the
 * proof driver. No token, key or password is written to evidence.
 */

const EMAIL = process.env.FF_B07_EMAIL ?? ''
const PASSWORD = process.env.FF_B07_PASSWORD ?? ''
const here = path.dirname(fileURLToPath(import.meta.url))
const root = path.resolve(here, '..', '..', '..')
const evidenceDir = path.join(root, 'evidence', 'B17')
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
    batch: 'B17',
    generatedAt: new Date().toISOString(),
    baseURL: 'http://127.0.0.1:3100',
    signedInVia: 'local Supabase password grant through the server action',
    checks: records,
    totals: { checks: records.length, passed: records.filter((entry) => entry.ok).length },
  }
  fs.writeFileSync(path.join(evidenceDir, 'browser.json'), `${JSON.stringify(report, null, 2)}\n`)
})

function seed(): { flowId: string; workspaceId: string } {
  const python =
    process.platform === 'win32'
      ? path.join(root, 'services', 'api', '.venv', 'Scripts', 'python.exe')
      : path.join(root, 'services', 'api', '.venv', 'bin', 'python')
  const result = spawnSync(python, [path.join(root, 'scripts', 'web', 'seed-editor.py'), EMAIL], {
    cwd: root,
    encoding: 'utf8',
    timeout: 60000,
  })
  if (result.status !== 0) throw new Error(`seed failed: ${(result.stderr ?? '').slice(-600)}`)
  const line = (result.stdout ?? '').trim().split('\n').pop() ?? ''
  const parsed = JSON.parse(line) as { flow_id: string; workspace_id: string }
  return { flowId: parsed.flow_id, workspaceId: parsed.workspace_id }
}

async function signIn(page: Page): Promise<void> {
  await page.goto('/sign-in')
  await page.getByLabel(/^Email/).fill(EMAIL)
  await page.getByLabel(/^Password/).fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).toHaveURL(/\/workspace$/, { timeout: 30_000 })
}

async function saveDraft(page: Page): Promise<void> {
  const before = await page.getByTestId('save-status').innerText()
  await page.getByTestId('save-draft').click()
  await expect
    .poll(async () => page.getByTestId('save-status').innerText(), { timeout: 20_000 })
    .not.toBe(before)
  await expect(page.getByTestId('save-status')).toContainText('Draft saved at revision')
}

async function fillScenario(
  page: Page,
  values: { name?: string; invoice?: string; supplier?: string; date?: string; amount?: string; currency?: string },
): Promise<void> {
  if (values.name !== undefined) await page.getByTestId('scenario-name-input').fill(values.name)
  if (values.invoice !== undefined) await page.getByTestId('invoice-id-input').fill(values.invoice)
  if (values.supplier !== undefined) await page.getByTestId('supplier-input').fill(values.supplier)
  if (values.date !== undefined) await page.getByTestId('date-input').fill(values.date)
  if (values.amount !== undefined) await page.getByTestId('amount-input').fill(values.amount)
  if (values.currency !== undefined) await page.getByTestId('currency-input').fill(values.currency)
}

function scenarioRow(page: Page, name: string) {
  return page.locator(`[data-testid="scenario-row"][data-scenario-name="${name}"]`)
}

test('the editor edits the compiled draft by keyboard and saves typed scenarios', async ({
  page,
  context,
}) => {
  test.setTimeout(240_000)
  await signIn(page)
  const { flowId } = seed()
  const url = `/workspace/flows/${flowId}/edit`
  await page.goto(url)
  await expect(page.getByTestId('workflow-editor')).toBeVisible({ timeout: 30_000 })

  const stepLabels = await page.getByTestId('step-item').allInnerTexts()
  record(
    'the step navigator lists the invoice steps with readable labels and operation versions',
    ['Read invoice', 'Append row', 'Check amount', 'Notify finance'].every((label) =>
      stepLabels.some((text) => text.includes(label)),
    ),
    stepLabels.join(' | ').slice(0, 120),
  )

  await page.getByTestId('step-item').first().focus()
  await page.keyboard.press('ArrowDown')
  await expect(page.getByTestId('inspector')).toContainText('invoice.extract@4')
  record('ArrowDown moves the selection and the inspector follows it', true)

  await page.getByTestId('step-item').filter({ hasText: 'Check amount' }).click()
  const inspector = page.getByTestId('inspector')
  await expect(inspector).toContainText('condition.if@3')
  await expect(page.getByTestId('comparison-gte')).toBeChecked()
  await expect(page.getByTestId('threshold-input')).toHaveValue('1000.00')
  await expect(page.getByTestId('binding-list')).toContainText('Variable')
  await expect(page.getByTestId('binding-list')).toContainText('bill.amount_minor')
  record('the inspector shows the operation, the variable binding and the exact threshold', true)

  await expect(page.getByTestId('evidence-drawer')).toContainText('Confirmed rule from the evidence review')
  await expect(page.getByTestId('evidence-drawer')).toContainText('00:41 · 01:53')
  record('the evidence drawer shows the linked citation for the selected step', true)

  await page.getByTestId('comparison-gt').focus()
  await page.keyboard.press('Space')
  await expect(page.getByTestId('comparison-gt')).toBeChecked()
  await expect(page.getByTestId('boundary-at')).toHaveAttribute('data-affected', 'true')
  await expect(page.getByTestId('boundary-below')).toHaveAttribute('data-affected', 'false')
  await expect(page.getByTestId('boundary-above')).toHaveAttribute('data-affected', 'false')
  await expect(page.getByTestId('boundary-at')).toContainText('No notification')
  record('changing the operator highlights only the equality row', true)
  await page.keyboard.press('ArrowRight')
  await expect(page.getByTestId('comparison-gte')).toBeChecked()
  await expect(page.getByTestId('boundary-at')).toHaveAttribute('data-affected', 'false')
  await expect(page.getByTestId('boundary-at')).toContainText('Notifies')
  record('ArrowRight restores greater-than-or-equal and the equality row notifies again', true)

  await saveDraft(page)
  await expect(page.getByTestId('decision-state')).toContainText('Compiled decision is current')
  const identity = (await page.getByTestId('decision-identity').innerText()).trim()
  record(
    'saving the draft compiles it and shows the decision identity',
    /^[a-f0-9]{64}$/.test(identity),
    identity.slice(0, 12),
  )
  await page.screenshot({ path: path.join(evidenceDir, 'editor-1440.png'), fullPage: true })

  await page.getByTestId('comparison-gt').focus()
  await page.keyboard.press('Space')
  await expect(page.getByTestId('decision-state')).toContainText('Needs validation')
  record(
    'an edit clears the compiled identity until the draft is saved again',
    (await page.getByTestId('decision-identity').innerText()).trim() === '—',
  )
  await page.getByTestId('undo').click()
  await expect(page.getByTestId('comparison-gte')).toBeChecked()
  await expect(page.getByTestId('decision-state')).toContainText('Needs validation')
  record('undo restores the graph and the decision stays stale until a fresh save', true)
  await page.getByTestId('redo').click()
  await expect(page.getByTestId('comparison-gt')).toBeChecked()
  await page.getByTestId('undo').click()
  await expect(page.getByTestId('comparison-gte')).toBeChecked()
  await saveDraft(page)
  record(
    'the resaved graph compiles to the same decision identity',
    (await page.getByTestId('decision-identity').innerText()).trim() === identity,
  )

  // Scenarios: typed sample values with integer money.
  await fillScenario(page, {
    name: 'INV-043 below',
    invoice: 'INV-043',
    supplier: 'NORTHWIND',
    date: '2026-12-08',
    amount: '999.99',
    currency: 'USD',
  })
  await page.getByTestId('scenario-save').click()
  const belowRow = scenarioRow(page, 'INV-043 below')
  await expect(belowRow).toBeVisible({ timeout: 20_000 })
  await expect(belowRow.getByTestId('scenario-expected')).toContainText('1 row appended, 0 messages posted')
  record('a saved scenario below the threshold expects one row and no message', true)

  await fillScenario(page, { name: 'INV-044 at threshold', invoice: 'INV-044', amount: '1000.00' })
  await page.getByTestId('scenario-save').click()
  const atRow = scenarioRow(page, 'INV-044 at threshold')
  await expect(atRow).toBeVisible({ timeout: 20_000 })
  await expect(atRow.getByTestId('scenario-expected')).toContainText('1 row appended, 1 message posted')
  record('the equality case expects the row and one message', true)

  // Typed refusals: a third decimal and a pasted expression never save.
  await fillScenario(page, { name: 'refused case', invoice: 'INV-046', amount: '1000.555' })
  await expect(page.getByTestId('field-diagnostic-bill.amount_minor')).toContainText('two decimal places')
  await page.getByTestId('scenario-save').click()
  await expect(page.getByTestId('scenario-message')).toContainText('Check the sample value')
  record('money with three decimals is refused beside its field and nothing saves', true)
  await fillScenario(page, { invoice: '${7*7}', amount: '1000.01' })
  await expect(page.getByTestId('field-diagnostic-bill.invoice_id')).toContainText('looks like code')
  record('a pasted executable expression is refused beside its field', true)
  await fillScenario(page, { name: '', invoice: 'INV-045', amount: '1000.01' })

  // Keyboard-only currency correction: a mismatched currency blocks, USD restores.
  await atRow.getByTestId('scenario-edit').click()
  await expect(page.getByTestId('currency-input')).toHaveValue('USD')
  await page.getByTestId('currency-input').focus()
  await page.keyboard.press('Control+A')
  await page.keyboard.type('EUR')
  await page.getByTestId('scenario-save').click()
  await expect(atRow.getByTestId('scenario-expected')).toContainText('currency differs', { timeout: 20_000 })
  record('a corrected-to-EUR sample stops before effects and says why', true)
  await atRow.getByTestId('scenario-edit').click()
  await page.getByTestId('currency-input').focus()
  await page.keyboard.press('Control+A')
  await page.keyboard.type('USD')
  await page.getByTestId('scenario-save').click()
  await expect(atRow.getByTestId('scenario-expected')).toContainText('1 row appended, 1 message posted', {
    timeout: 20_000,
  })
  record('restoring USD brings the expected effects back', true)

  // Changed recipient through the binding selector.
  await page.getByTestId('step-item').filter({ hasText: 'Notify finance' }).click()
  await expect(page.getByTestId('target-select')).toHaveValue('finance')
  await page.getByTestId('target-select').focus()
  await page.keyboard.press('ArrowDown')
  await expect(page.getByTestId('target-select')).toHaveValue('ops')
  await saveDraft(page)
  const movedIdentity = (await page.getByTestId('decision-identity').innerText()).trim()
  record(
    'changing the recipient invalidates the previous decision identity',
    /^[a-f0-9]{64}$/.test(movedIdentity) && movedIdentity !== identity,
    movedIdentity.slice(0, 12),
  )

  // Boundary-case generator: below, at and above the threshold from the graph.
  await fillScenario(page, {
    invoice: 'INV-044',
    supplier: 'NORTHWIND',
    date: '2026-12-08',
    amount: '1000.00',
    currency: 'USD',
  })
  await page.getByTestId('boundary-name-input').fill('Boundary')
  await page.getByTestId('generate-boundary').click()
  await expect(scenarioRow(page, 'Boundary · below')).toBeVisible({ timeout: 25_000 })
  await expect(scenarioRow(page, 'Boundary · below').getByTestId('scenario-expected')).toContainText(
    '1 row appended, 0 messages posted',
  )
  await expect(scenarioRow(page, 'Boundary · at').getByTestId('scenario-expected')).toContainText(
    '1 row appended, 1 message posted',
  )
  await expect(scenarioRow(page, 'Boundary · above').getByTestId('scenario-expected')).toContainText(
    '1 row appended, 1 message posted',
  )
  record('the boundary generator creates below, at and above cases with distinct expectations', true)

  const aboveRow = scenarioRow(page, 'Boundary · above')
  await aboveRow.getByTestId('scenario-delete').click()
  await aboveRow.getByTestId('scenario-confirm-delete').click()
  await expect(aboveRow).toHaveCount(0, { timeout: 20_000 })
  record('deleting a scenario removes only that scenario', await scenarioRow(page, 'Boundary · at').isVisible())

  // Draft conflict recovery across two tabs of the same signed-in session.
  const other = await context.newPage()
  await other.goto(url)
  await expect(other.getByTestId('workflow-editor')).toBeVisible({ timeout: 30_000 })
  await other.getByTestId('step-item').filter({ hasText: 'Notify finance' }).click()
  await other.getByTestId('target-select').selectOption('ledger')
  await saveDraft(other)
  await other.close()

  await page.getByTestId('target-select').selectOption('finance')
  await page.getByTestId('save-draft').click()
  await expect(page.getByTestId('draft-conflict')).toBeVisible({ timeout: 20_000 })
  record('a stale save shows the revision conflict and writes nothing', true)
  await page.getByTestId('load-revision').click()
  await expect(page.getByTestId('draft-conflict')).toHaveCount(0)
  await expect(page.getByTestId('target-select')).toHaveValue('ledger')
  await saveDraft(page)
  record('loading the server revision recovers and the next save succeeds', true)

  // 768: the inspector replaces the navigator and the return label restores focus.
  await page.setViewportSize({ width: 768, height: 960 })
  await page.reload()
  await expect(page.getByTestId('step-navigator')).toBeVisible({ timeout: 30_000 })
  await expect(page.getByTestId('inspector')).toBeHidden()
  await page.getByTestId('step-item').filter({ hasText: 'Check amount' }).click()
  await expect(page.getByTestId('inspector')).toBeVisible()
  await expect(page.getByTestId('step-navigator')).toBeHidden()
  await page.screenshot({ path: path.join(evidenceDir, 'editor-768.png'), fullPage: true })
  await page.getByTestId('detail-back').click()
  await expect(page.getByTestId('step-navigator')).toBeVisible()
  const focusedStep = await page.evaluate(() => document.activeElement?.getAttribute('data-step-id'))
  record('the 768 detail view returns focus to the selected step', focusedStep === 'large', String(focusedStep))
  const wideOverflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  record('the 768 layout reflows without horizontal scrolling', wideOverflow <= 1, `${wideOverflow}px`)

  await page.setViewportSize({ width: 390, height: 844 })
  await page.waitForTimeout(300)
  const narrowOverflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  record('the 390 layout reflows without horizontal scrolling', narrowOverflow <= 1, `${narrowOverflow}px`)
  await expect(page.getByTestId('step-item').first()).toBeVisible()
  await page.screenshot({ path: path.join(evidenceDir, 'editor-390.png'), fullPage: true })

  await page.setViewportSize({ width: 1440, height: 960 })
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.reload()
  await expect(page.getByTestId('workflow-editor')).toBeVisible({ timeout: 30_000 })
  const duration = await page
    .getByTestId('inspector')
    .evaluate((node) => getComputedStyle(node).transitionDuration)
  record(
    'reduced motion collapses the editor transitions to the 1 ms token',
    duration === '0.001s' || duration === '0s',
    duration,
  )
  await page.screenshot({ path: path.join(evidenceDir, 'editor-reduced.png'), fullPage: true })
})
