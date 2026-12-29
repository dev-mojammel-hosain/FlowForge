'use client'

import { useMemo, useRef, useState, useTransition, type KeyboardEvent } from 'react'

import { Button } from '@/components/button'
import { StatusPill } from '@/components/status-pill'
import { TextTransition } from '@/motion/text-transition'
import type { CompiledIssue } from '@/lib/api/flows'
import type { ScenarioRecord } from '@/lib/api/scenarios'
import {
  OPERATOR_LABELS,
  OPERATOR_SENTENCES,
  affectedBoundaryPositions,
  allowedTargets,
  boundaryCases,
  buildScenarioInputs,
  canRedo,
  canUndo,
  comparisonOf,
  describeBinding,
  expectationSummary,
  firstComparison,
  formatMinor,
  moneyLabel,
  opVersion,
  orderedSteps,
  parseMoneyToMinor,
  policyCurrency,
  pushHistory,
  redoHistory,
  scenarioInputText,
  setComparison,
  setTarget,
  setThreshold,
  startHistory,
  stepLabel,
  targetOf,
  undoHistory,
  withBoundaryAmount,
  type IrGraph,
  type Operator,
  type ScenarioInputText,
} from '@/lib/editor-rules'
import { saveDraftAction, scenarioAction, type SaveDraftState, type ScenarioState } from './actions'
import styles from './editor.module.css'

interface EvidenceLink {
  readonly kind: string
  readonly label: string
  readonly text?: string
  readonly operator?: string
  readonly threshold_minor?: number
  readonly timecodes?: readonly string[]
  readonly segments?: readonly string[]
}

const EMPTY_SAVE: SaveDraftState = { status: null, message: null }
const EMPTY_SCENARIO: ScenarioState = { status: null, message: null, issues: [] }
const ORDERING: readonly Operator[] = ['gt', 'gte', 'lt', 'lte']
const DEFAULT_FORM: ScenarioInputText = {
  invoiceId: 'INV-044',
  supplierCode: 'NORTHWIND',
  issueDate: '2026-12-08',
  amount: '1000.00',
  currency: 'USD',
}

interface DraftProps {
  readonly revision: number
  readonly graph: Record<string, unknown>
  readonly layout: Record<string, unknown>
}

interface CompiledProps {
  readonly executable: boolean
  readonly issues: readonly CompiledIssue[]
  readonly workflowIdentity: string | null
  readonly decisionIdentity: string | null
  readonly compiledRevision: number
}

function evidenceOf(layout: Record<string, unknown>, stepId: string): readonly EvidenceLink[] {
  const raw = layout.evidence
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) return []
  const list = (raw as Record<string, unknown>)[stepId]
  if (!Array.isArray(list)) return []
  return list.filter(
    (item): item is EvidenceLink =>
      typeof item === 'object' && item !== null && typeof (item as EvidenceLink).label === 'string',
  )
}

export function WorkflowEditor({
  flowId,
  flowName,
  initialDraft,
  initialCompiled,
  initialScenarios,
}: {
  readonly flowId: string
  readonly flowName: string
  readonly initialDraft: DraftProps
  readonly initialCompiled: CompiledProps | null
  readonly initialScenarios: readonly ScenarioRecord[]
}) {
  const initialGraph = initialDraft.graph as unknown as IrGraph
  const [saved, setSaved] = useState<DraftProps>(initialDraft)
  const [history, setHistory] = useState(() => startHistory<IrGraph>(initialGraph))
  const [epoch, setEpoch] = useState(0)
  const [decision, setDecision] = useState<{
    readonly workflowIdentity: string
    readonly decisionIdentity: string
    readonly revision: number
    readonly epoch: number
  } | null>(
    initialCompiled?.decisionIdentity == null
      ? null
      : {
          workflowIdentity: initialCompiled.workflowIdentity ?? '',
          decisionIdentity: initialCompiled.decisionIdentity,
          revision: initialCompiled.compiledRevision,
          epoch: 0,
        },
  )
  const [issues, setIssues] = useState<readonly CompiledIssue[]>(initialCompiled?.issues ?? [])
  const [scenarios, setScenarios] = useState<readonly ScenarioRecord[]>(initialScenarios)
  const [stepId, setStepId] = useState<string>(() => orderedSteps(initialGraph)[0]?.id ?? '')
  const [detailOpen, setDetailOpen] = useState(false)
  const [saveState, setSaveState] = useState<SaveDraftState>(EMPTY_SAVE)
  const [conflict, setConflict] = useState<DraftProps | null>(null)
  const [saving, startSaving] = useTransition()
  const [scenarioState, setScenarioState] = useState<ScenarioState>(EMPTY_SCENARIO)
  const [scenarioPending, startScenario] = useTransition()
  const [form, setForm] = useState<ScenarioInputText>(DEFAULT_FORM)
  const [scenarioName, setScenarioName] = useState('')
  const [editing, setEditing] = useState<ScenarioRecord | null>(null)
  const [deletingId, setDeletingId] = useState<string | null>(null)
  const [boundaryName, setBoundaryName] = useState('Boundary')
  const [amountDraft, setAmountDraft] = useState<{ readonly nodeId: string; readonly text: string } | null>(null)
  const stepRefs = useRef(new Map<string, HTMLButtonElement | null>())

  const graph = history.present
  const steps = useMemo(() => orderedSteps(graph), [graph])
  const step = steps.find((item) => item.id === stepId) ?? steps[0]
  const comparison = step === undefined ? null : comparisonOf(graph, step.id)
  const stepEvidence = evidenceOf(saved.layout, step?.id ?? '')
  const dirty = JSON.stringify(graph) !== JSON.stringify(saved.graph)
  const decisionCurrent =
    decision !== null && decision.revision === saved.revision && decision.epoch === epoch
  const decisionStale = decision !== null && !decisionCurrent

  function edit(next: IrGraph) {
    if (JSON.stringify(next) === JSON.stringify(graph)) return
    setHistory(pushHistory(history, next))
    setEpoch((value) => value + 1)
  }

  function undo() {
    if (!canUndo(history)) return
    setHistory(undoHistory(history))
    setEpoch((value) => value + 1)
    setAmountDraft(null)
  }

  function redo() {
    if (!canRedo(history)) return
    setHistory(redoHistory(history))
    setEpoch((value) => value + 1)
    setAmountDraft(null)
  }

  function selectStep(nextId: string) {
    setStepId(nextId)
    setDetailOpen(true)
    setAmountDraft(null)
  }

  function backToList() {
    const current = stepId
    setDetailOpen(false)
    window.requestAnimationFrame(() => {
      const target = stepRefs.current.get(current)
      target?.focus()
    })
  }

  function moveSelection(event: KeyboardEvent<HTMLButtonElement>, current: string) {
    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
    event.preventDefault()
    const index = steps.findIndex((item) => item.id === current)
    if (index < 0) return
    const nextIndex = event.key === 'ArrowDown' ? Math.min(steps.length - 1, index + 1) : Math.max(0, index - 1)
    const next = steps[nextIndex]
    if (next === undefined) return
    selectStep(next.id)
    const target = stepRefs.current.get(next.id)
    target?.focus()
  }

  function onEditorKey(event: KeyboardEvent<HTMLDivElement>) {
    if (!(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== 'z') return
    const element = event.target as HTMLElement | null
    const tag = element?.tagName.toLowerCase() ?? ''
    if (tag === 'input' || tag === 'textarea' || tag === 'select') return
    event.preventDefault()
    if (event.shiftKey) redo()
    else undo()
  }

  async function onSave() {
    const data = new FormData()
    data.set('flow_id', flowId)
    data.set('draft_revision', String(saved.revision))
    data.set('graph', JSON.stringify(graph))
    data.set('layout', JSON.stringify(saved.layout))
    startSaving(async () => {
      const result = await saveDraftAction(EMPTY_SAVE, data)
      setSaveState(result)
      if (result.status === 'ok' && result.draft !== undefined) {
        const nextGraph = result.draft.graph as unknown as IrGraph
        const nextEpoch = epoch + 1
        setSaved(result.draft)
        setHistory(startHistory(nextGraph))
        setIssues(result.issues ?? [])
        setConflict(null)
        setAmountDraft(null)
        setDecision(
          result.decisionIdentity == null
            ? null
            : {
                workflowIdentity: result.workflowIdentity ?? '',
                decisionIdentity: result.decisionIdentity,
                revision: result.compiledRevision ?? result.draft.revision,
                epoch: nextEpoch,
              },
        )
        setEpoch(nextEpoch)
      } else if (result.status === 'stale' && result.draft !== undefined) {
        setConflict(result.draft)
      }
    })
  }

  function loadServerDraft() {
    if (conflict === null) return
    const nextGraph = conflict.graph as unknown as IrGraph
    setSaved(conflict)
    setHistory(startHistory(nextGraph))
    setDecision(null)
    setIssues([])
    setConflict(null)
    setAmountDraft(null)
    setEpoch((value) => value + 1)
    setSaveState({
      status: 'ok',
      message: `Loaded revision ${conflict.revision}. Unsaved edits were replaced; save again to compile.`,
    })
  }

  const formResult = buildScenarioInputs(form)

  function fieldIssue(field: string): string | undefined {
    const local = formResult.issues[field]
    if (local !== undefined) return local
    const prefixed = `inputs.${field}`
    return scenarioState.issues.find((item) => item.field === prefixed || item.field === field)?.message
  }

  function runScenarioAction(fields: Readonly<Record<string, string>>) {
    const data = new FormData()
    data.set('flow_id', flowId)
    for (const [key, value] of Object.entries(fields)) data.set(key, value)
    startScenario(async () => {
      const result = await scenarioAction(EMPTY_SCENARIO, data)
      setScenarioState(result)
      if (result.scenarios !== undefined) setScenarios(result.scenarios)
      if (result.status === 'ok') {
        if (fields.intent === 'delete') {
          setDeletingId(null)
        } else if (fields.intent !== 'boundary' && editing?.id === fields.scenario_id) {
          setEditing(null)
          setScenarioName('')
        } else if (fields.intent === 'create') {
          setScenarioName('')
        }
      }
    })
  }

  function submitScenario() {
    if (!formResult.ok) {
      setScenarioState({
        status: 'invalid',
        message: 'Check the sample value beside each field. Nothing was saved.',
        issues: [],
      })
      return
    }
    if (editing === null) {
      runScenarioAction({ intent: 'create', name: scenarioName, inputs: JSON.stringify(formResult.inputs) })
      return
    }
    runScenarioAction({
      intent: 'update',
      scenario_id: editing.id,
      revision: String(editing.revision),
      name: scenarioName,
      inputs: JSON.stringify(formResult.inputs),
    })
  }

  function startEdit(scenario: ScenarioRecord) {
    setEditing(scenario)
    setScenarioName(scenario.name)
    setForm(scenarioInputText(scenario.inputs))
    setDeletingId(null)
    setScenarioState(EMPTY_SCENARIO)
  }

  function cancelEdit() {
    setEditing(null)
    setScenarioName('')
    setForm(DEFAULT_FORM)
  }

  function generateBoundary() {
    const target = firstComparison(graph)
    if (target === null || target.variableRef === null || target.thresholdMinor === null) {
      setScenarioState({
        status: 'invalid',
        message: 'Add a threshold comparison before generating boundary cases.',
        issues: [],
      })
      return
    }
    if (!formResult.ok) {
      setScenarioState({
        status: 'invalid',
        message: 'Fix the sample values before generating boundary cases.',
        issues: [],
      })
      return
    }
    const base = boundaryName.trim() === '' ? 'Boundary' : boundaryName.trim().slice(0, 100)
    const reference = target.variableRef
    const cases = boundaryCases(target.thresholdMinor, target.operator).map((row) => ({
      name: `${base} · ${row.position}`,
      inputs: withBoundaryAmount(formResult.inputs, reference, row.amountMinor),
    }))
    runScenarioAction({ intent: 'boundary', cases: JSON.stringify(cases) })
  }

  const thresholdText =
    amountDraft !== null && amountDraft.nodeId === step?.id
      ? amountDraft.text
      : comparison?.thresholdMinor != null
        ? formatMinor(comparison.thresholdMinor)
        : ''
  const amountIssue =
    amountDraft !== null && amountDraft.nodeId === step?.id ? parseMoneyToMinor(amountDraft.text).message : null

  function onThresholdChange(text: string) {
    if (step === undefined) return
    setAmountDraft({ nodeId: step.id, text })
    const parsed = parseMoneyToMinor(text)
    if (parsed.ok) edit(setThreshold(graph, step.id, parsed.minor))
  }

  function onOperatorChange(next: Operator) {
    if (step === undefined || comparison === null) return
    setAmountDraft(null)
    edit(setComparison(graph, step.id, next))
  }

  const boundaryRows = useMemo(() => {
    if (comparison === null || comparison.thresholdMinor === null) return []
    const savedComparison = comparisonOf(saved.graph as unknown as IrGraph, comparison.nodeId)
    const baseOperator = savedComparison?.operator ?? comparison.operator
    const affected = affectedBoundaryPositions(comparison.thresholdMinor, baseOperator, comparison.operator)
    return boundaryCases(comparison.thresholdMinor, comparison.operator).map((row) => ({
      ...row,
      affected: affected.includes(row.position),
    }))
  }, [comparison, saved.graph])

  const bindings = useMemo(() => {
    if (step === undefined) return []
    const entries: { path: string; binding: ReturnType<typeof describeBinding> }[] = []
    const walk = (value: unknown, path: string): void => {
      if (Array.isArray(value)) {
        value.forEach((item, index) => walk(item, `${path}[${index}]`))
        return
      }
      if (value !== null && typeof value === 'object') {
        const record = value as Record<string, unknown>
        const keys = Object.keys(record)
        if (
          keys.length === 1 &&
          ['ref', '$ref', 'literal', 'secret', 'concat', 'money_2dp'].includes(keys[0] as string)
        ) {
          entries.push({ path, binding: describeBinding(graph, value) })
          return
        }
        for (const key of keys) walk(record[key], path === '' ? key : `${path}.${key}`)
        return
      }
      entries.push({ path, binding: describeBinding(graph, value) })
    }
    walk(step.args, '')
    return entries
  }, [step, graph])

  const stepIssues = issues.filter(
    (item) =>
      (step !== undefined && item.path.includes(step.id)) ||
      item.path.startsWith('$.policy') ||
      item.path.startsWith('nodes') ||
      item.path === '$.edges',
  )
  const currency = policyCurrency(graph)
  const targets = allowedTargets(graph)
  const currentTarget = step === undefined ? null : targetOf(graph, step.id)

  return (
    <div className={styles.editorRoot} onKeyDown={onEditorKey} data-testid="workflow-editor">
      <section className={styles.editor} data-detail={detailOpen ? 'true' : 'false'} aria-label="Workflow steps">
        <nav className={styles.navigator} aria-label="Steps" data-testid="step-navigator">
          <p className={`ff-label ff-secondary ${styles.columnHead}`}>STEPS</p>
          <ul className={styles.stepList}>
            {steps.map((item) => {
              const active = item.id === step?.id
              return (
                <li key={item.id}>
                  <button
                    type="button"
                    className={styles.stepItem}
                    data-testid="step-item"
                    data-step-id={item.id}
                    aria-current={active ? 'step' : undefined}
                    ref={(node) => {
                      stepRefs.current.set(item.id, node)
                    }}
                    onClick={() => selectStep(item.id)}
                    onKeyDown={(event) => moveSelection(event, item.id)}
                  >
                    <span className={styles.stepLabel}>{stepLabel(item.op)}</span>
                    <span className={`ff-mono ${styles.stepOp}`}>{item.op}</span>
                  </button>
                </li>
              )
            })}
          </ul>
          <p className={`ff-caption ff-secondary ${styles.navHint}`}>
            {flowName} · draft revision <span className="ff-mono">{saved.revision}</span>
          </p>
        </nav>

        <section className={styles.inspector} data-testid="inspector" aria-label="Selected step">
          <button type="button" className={styles.back} data-testid="detail-back" onClick={backToList}>
            ← Back to steps
          </button>
          {step === undefined ? (
            <p className="ff-body ff-secondary">This draft has no steps yet.</p>
          ) : (
            <>
              <div className={styles.inspectorHead}>
                <div>
                  <h2 className="ff-title">{stepLabel(step.op)}</h2>
                  <p className={`ff-mono ff-secondary ${styles.opLine}`}>
                    {step.id} · {step.op.split('@', 1)[0]}{' '}
                    <span className={styles.opVersion}>version {opVersion(step.op)}</span>
                  </p>
                </div>
                <StatusPill
                  tone={dirty ? 'review' : decisionCurrent ? 'ready' : 'pending'}
                  label={dirty ? 'Unsaved edits' : decisionCurrent ? 'Compiled' : 'Not compiled'}
                />
              </div>

              <div className={styles.block}>
                <p className={`ff-label ff-secondary ${styles.blockHead}`}>OPERATION</p>
                <p className="ff-body">
                  <span className="ff-mono">{step.op}</span>
                </p>
              </div>

              <div className={styles.block}>
                <p className={`ff-label ff-secondary ${styles.blockHead}`}>BINDINGS AND PROVENANCE</p>
                <ul className={styles.bindingList} data-testid="binding-list">
                  {bindings.map((entry) => (
                    <li key={entry.path} className={styles.binding} data-kind={entry.binding.kind}>
                      <span className={styles.shape} data-shape={entry.binding.shape} aria-hidden="true" />
                      <span className={styles.bindingLabel}>{entry.binding.label}</span>
                      <span className={`ff-mono ${styles.bindingPath}`}>
                        {entry.path === '' ? 'value' : entry.path}
                      </span>
                      <span className={`ff-body ff-secondary ${styles.bindingDetail}`}>
                        {entry.binding.detail}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>

              {comparison !== null ? (
                <div className={styles.block}>
                  <p className={`ff-label ff-secondary ${styles.blockHead}`}>COMPARISON</p>
                  <fieldset className={styles.choiceSet}>
                    <legend className="ff-label">
                      Trigger when <span className="ff-mono">{comparison.variableRef ?? 'the value'}</span> is
                    </legend>
                    <div className={styles.choiceRow}>
                      {ORDERING.map((operator) => (
                        <label
                          key={operator}
                          className={styles.choice}
                          data-checked={comparison.operator === operator ? 'true' : 'false'}
                        >
                          <input
                            type="radio"
                            name={`comparison-${step.id}`}
                            value={operator}
                            data-testid={`comparison-${operator}`}
                            checked={comparison.operator === operator}
                            onChange={() => onOperatorChange(operator)}
                          />
                          <span>{OPERATOR_LABELS[operator]}</span>
                        </label>
                      ))}
                    </div>
                  </fieldset>
                  <div className={styles.moneyRow}>
                    <label className={`ff-label ${styles.fieldLabel}`} htmlFor="threshold-amount">
                      Threshold ({currency === '' ? 'no policy currency' : currency})
                    </label>
                    <input
                      id="threshold-amount"
                      data-testid="threshold-input"
                      className={`ff-mono ${styles.moneyInput}`}
                      inputMode="decimal"
                      autoComplete="off"
                      value={thresholdText}
                      onChange={(event) => onThresholdChange(event.target.value)}
                      aria-invalid={amountIssue === null ? undefined : true}
                      aria-describedby="threshold-amount-hint"
                    />
                    <p id="threshold-amount-hint" className={`ff-caption ff-secondary ${styles.hint}`}>
                      Exact decimal entry, stored as integer minor units
                      {comparison.thresholdMinor === null
                        ? '.'
                        : ` (${moneyLabel(comparison.thresholdMinor, currency)}).`}
                    </p>
                    {amountIssue === null ? null : (
                      <p className={styles.fieldError} data-testid="amount-diagnostic">
                        {amountIssue}
                      </p>
                    )}
                  </div>
                  <table className={styles.boundaryTable} aria-label="Boundary cases of this comparison">
                    <caption className={`ff-caption ff-secondary ${styles.caption}`}>
                      Changing the operator moves only equality. {OPERATOR_SENTENCES[comparison.operator]} at{' '}
                      {moneyLabel(comparison.thresholdMinor ?? 0, currency)}.
                    </caption>
                    <thead>
                      <tr>
                        <th scope="col" className="ff-caption">
                          Case
                        </th>
                        <th scope="col" className="ff-caption">
                          Amount
                        </th>
                        <th scope="col" className="ff-caption">
                          Notifies
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {boundaryRows.map((row) => (
                        <tr
                          key={row.position}
                          data-testid={`boundary-${row.position}`}
                          data-affected={row.affected ? 'true' : 'false'}
                          className={row.affected ? styles.affectedRow : undefined}
                        >
                          <td className="ff-label">{row.position}</td>
                          <td className={`ff-mono ${styles.numeric}`}>{formatMinor(row.amountMinor)}</td>
                          <td className="ff-label">{row.triggers ? 'Notifies' : 'No notification'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : null}

              {targets.length > 0 && (step.op.startsWith('sheets.append') || step.op.startsWith('slack.post')) ? (
                <div className={styles.block}>
                  <label className={`ff-label ${styles.fieldLabel}`} htmlFor="target-select">
                    Simulation target
                  </label>
                  <select
                    id="target-select"
                    data-testid="target-select"
                    className={styles.select}
                    value={currentTarget ?? ''}
                    onChange={(event) => edit(setTarget(graph, step.id, event.target.value))}
                  >
                    {targets.map((target) => (
                      <option key={target} value={target}>
                        {target} · simulation only
                      </option>
                    ))}
                    {currentTarget !== null && !targets.includes(currentTarget) ? (
                      <option value={currentTarget}>{currentTarget} · not a confirmed target</option>
                    ) : null}
                  </select>
                  <p className={`ff-caption ff-secondary ${styles.hint}`}>
                    Destinations come from the policy allowlist. Nothing is sent; this is a simulation target.
                  </p>
                </div>
              ) : null}

              {stepIssues.length > 0 ? (
                <div className={styles.diagnostics} role="alert" data-testid="inline-diagnostics">
                  <p className={`ff-label ${styles.blockHead}`}>DIAGNOSTICS</p>
                  <ul>
                    {stepIssues.map((item, index) => (
                      <li key={`${item.code}-${item.path}-${index}`} className="ff-body">
                        <span className="ff-mono">{item.path}</span> — {item.message}
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}

              <div className={styles.actions}>
                <Button
                  variant="secondary"
                  data-testid="undo"
                  onClick={undo}
                  disabled={!canUndo(history) || saving}
                >
                  Undo
                </Button>
                <Button variant="secondary" data-testid="redo" onClick={redo} disabled={!canRedo(history) || saving}>
                  Redo
                </Button>
                <Button
                  variant="primary"
                  data-testid="save-draft"
                  loading={saving}
                  onClick={() => {
                    void onSave()
                  }}
                >
                  Save draft
                </Button>
              </div>
              <p className={`ff-label ${styles.saveStatus}`} data-testid="save-status" role="status">
                <TextTransition
                  text={
                    saveState.message ??
                    (dirty
                      ? 'Unsaved edits stay on this device until you save.'
                      : `Saved at revision ${saved.revision}.`)
                  }
                />
              </p>
              <p className="ff-label ff-secondary" data-testid="decision-state">
                {decisionCurrent
                  ? 'Compiled decision is current for the saved revision.'
                  : decisionStale
                    ? 'Needs validation: the draft changed after the last compile. Save to recompile.'
                    : 'Not compiled yet. Save the draft to compile it.'}
              </p>
              <p className={`ff-mono ff-secondary ${styles.identity}`} data-testid="decision-identity">
                {decisionCurrent && decision !== null ? decision.decisionIdentity : '—'}
              </p>
            </>
          )}
        </section>

        <aside className={styles.evidence} aria-label="Evidence for this step" data-testid="evidence-drawer">
          <p className={`ff-label ff-secondary ${styles.columnHead}`}>EVIDENCE</p>
          {stepEvidence.length === 0 ? (
            <p className="ff-body ff-secondary">No evidence is linked to this step.</p>
          ) : (
            <ul className={styles.evidenceList}>
              {stepEvidence.map((item, index) => (
                <li key={`${item.kind}-${index}`} className={styles.evidenceItem} data-testid="evidence-citation">
                  <p className="ff-label">{item.label}</p>
                  {item.text === undefined ? null : <p className="ff-body">{item.text}</p>}
                  {item.timecodes === undefined || item.timecodes.length === 0 ? null : (
                    <p className={`ff-mono ff-secondary ${styles.timecodes}`}>{item.timecodes.join(' · ')}</p>
                  )}
                  {item.segments === undefined || item.segments.length === 0 ? null : (
                    <p className={`ff-caption ff-secondary ${styles.segmentRefs}`}>
                      {item.segments.length} linked segment{item.segments.length === 1 ? '' : 's'}
                    </p>
                  )}
                </li>
              ))}
            </ul>
          )}
        </aside>
      </section>

      {conflict === null ? null : (
        <section className={styles.conflict} role="alert" data-testid="draft-conflict">
          <h2 className="ff-heading">This draft changed in another place</h2>
          <p className="ff-body ff-secondary">
            Revision <span className="ff-mono">{conflict.revision}</span> is now on the server. Your unsaved
            edits were not written.
          </p>
          <Button variant="secondary" data-testid="load-revision" onClick={loadServerDraft}>
            Load revision {conflict.revision}
          </Button>
        </section>
      )}

      <section className={styles.scenarios} aria-labelledby="scenarios-title" data-testid="scenario-panel">
        <div className={styles.scenariosHead}>
          <h2 id="scenarios-title" className="ff-title">
            Saved scenarios
          </h2>
          <p className="ff-label ff-secondary">
            Expected effects come from the compiled draft. Nothing is executed.
          </p>
        </div>
        <p className={`ff-label ${styles.scenarioStatus}`} role="status" data-testid="scenario-message">
          <TextTransition
            text={
              scenarioState.message ?? `${scenarios.length} saved scenario${scenarios.length === 1 ? '' : 's'}.`
            }
          />
        </p>
        {scenarios.length === 0 ? (
          <p className="ff-body ff-secondary">No scenarios yet. Add one below with typed sample values.</p>
        ) : (
          <div className={styles.tableWrap}>
            <table className={styles.scenarioTable}>
              <caption className="ff-sr-only">Saved scenarios</caption>
              <thead>
                <tr>
                  <th scope="col" className="ff-caption">
                    Name
                  </th>
                  <th scope="col" className="ff-caption">
                    Invoice
                  </th>
                  <th scope="col" className="ff-caption">
                    Amount
                  </th>
                  <th scope="col" className="ff-caption">
                    Expected effects
                  </th>
                  <th scope="col" className="ff-caption">
                    Status
                  </th>
                  <th scope="col" className="ff-caption">
                    Actions
                  </th>
                </tr>
              </thead>
              <tbody>
                {scenarios.map((scenario) => {
                  const rawInvoice = scenario.inputs['bill.invoice_id']
                  const rawAmount = scenario.inputs['bill.amount_minor']
                  const rawCurrency = scenario.inputs['bill.currency']
                  const invoice = typeof rawInvoice === 'string' ? rawInvoice : '—'
                  const amount =
                    typeof rawAmount === 'number' && Number.isInteger(rawAmount)
                      ? moneyLabel(rawAmount, typeof rawCurrency === 'string' ? rawCurrency : currency)
                      : '—'
                  return (
                    <tr key={scenario.id} data-testid="scenario-row" data-scenario-name={scenario.name}>
                      <td className="ff-label">{scenario.name}</td>
                      <td className="ff-mono">{invoice}</td>
                      <td className={`ff-mono ${styles.numeric}`}>{amount}</td>
                      <td className="ff-body" data-testid="scenario-expected">
                        {expectationSummary({
                          status: scenario.expected.status,
                          reason: scenario.expected.reason,
                          rows: scenario.expected.rows,
                          messages: scenario.expected.messages,
                          missingInputs: scenario.expected.missingInputs,
                          path: scenario.expected.path,
                        })}
                      </td>
                      <td>
                        <StatusPill
                          tone={scenario.status === 'ready' ? 'ready' : 'review'}
                          label={scenario.status === 'ready' ? 'ready' : 'stale'}
                        />
                      </td>
                      <td className={styles.rowActions}>
                        {deletingId === scenario.id ? (
                          <>
                            <Button
                              variant="destructive"
                              data-testid="scenario-confirm-delete"
                              loading={scenarioPending}
                              onClick={() =>
                                runScenarioAction({
                                  intent: 'delete',
                                  scenario_id: scenario.id,
                                  revision: String(scenario.revision),
                                })
                              }
                            >
                              Delete
                            </Button>
                            <Button
                              variant="secondary"
                              data-testid="scenario-cancel-delete"
                              onClick={() => setDeletingId(null)}
                            >
                              Keep
                            </Button>
                          </>
                        ) : (
                          <>
                            <Button
                              variant="secondary"
                              data-testid="scenario-edit"
                              onClick={() => startEdit(scenario)}
                            >
                              Edit
                            </Button>
                            <Button
                              variant="secondary"
                              data-testid="scenario-delete"
                              onClick={() => setDeletingId(scenario.id)}
                            >
                              Delete
                            </Button>
                          </>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}

        <form
          className={styles.scenarioForm}
          onSubmit={(event) => {
            event.preventDefault()
            submitScenario()
          }}
        >
          <h3 className="ff-heading">{editing === null ? 'Add a scenario' : `Edit “${editing.name}”`}</h3>
          <div className={styles.fieldGrid}>
            <div className={styles.fieldFull}>
              <label className={`ff-label ${styles.fieldLabel}`} htmlFor="scenario-name">
                Scenario name
              </label>
              <input
                id="scenario-name"
                data-testid="scenario-name-input"
                className={styles.textInput}
                value={scenarioName}
                maxLength={120}
                autoComplete="off"
                onChange={(event) => setScenarioName(event.target.value)}
              />
            </div>
            {(
              [
                ['invoice', 'bill.invoice_id', 'Invoice id', 'invoiceId', 'invoice-id-input'],
                ['supplier', 'bill.supplier_code', 'Supplier code', 'supplierCode', 'supplier-input'],
                ['date', 'bill.issue_date', 'Issue date', 'issueDate', 'date-input'],
                ['amount', 'bill.amount_minor', 'Invoice amount', 'amount', 'amount-input'],
                ['currency', 'bill.currency', 'Currency', 'currency', 'currency-input'],
              ] as const
            ).map(([key, field, label, property, testId]) => (
              <div key={key}>
                <label className={`ff-label ${styles.fieldLabel}`} htmlFor={`scenario-${key}`}>
                  {label} <span className="ff-caption ff-secondary">sample value</span>
                </label>
                <input
                  id={`scenario-${key}`}
                  data-testid={testId}
                  className={`ff-mono ${styles.textInput}${key === 'amount' ? ` ${styles.numeric}` : ''}`}
                  inputMode={key === 'amount' ? 'decimal' : undefined}
                  maxLength={key === 'currency' ? 8 : 120}
                  autoComplete="off"
                  value={form[property]}
                  onChange={(event) => setForm({ ...form, [property]: event.target.value })}
                  aria-invalid={fieldIssue(field) === undefined ? undefined : true}
                />
                {fieldIssue(field) === undefined ? null : (
                  <p className={styles.fieldError} data-testid={`field-diagnostic-${field}`}>
                    {fieldIssue(field)}
                  </p>
                )}
              </div>
            ))}
          </div>
          <div className={styles.actions}>
            <Button type="submit" variant="primary" data-testid="scenario-save" loading={scenarioPending}>
              {editing === null ? 'Save scenario' : 'Save changes'}
            </Button>
            {editing === null ? null : (
              <Button variant="secondary" data-testid="scenario-cancel-edit" onClick={cancelEdit}>
                Cancel
              </Button>
            )}
          </div>
        </form>

        <div className={styles.boundaryGen}>
          <h3 className="ff-heading">Boundary-case generator</h3>
          <p className="ff-body ff-secondary">
            Creates below, at and above cases for the first threshold in the graph using the sample values
            above. Only the equality case changes with the operator.
          </p>
          <div className={styles.boundaryControls}>
            <label className={`ff-label ${styles.fieldLabel}`} htmlFor="boundary-name">
              Case name prefix
            </label>
            <input
              id="boundary-name"
              data-testid="boundary-name-input"
              className={styles.textInput}
              value={boundaryName}
              maxLength={100}
              autoComplete="off"
              onChange={(event) => setBoundaryName(event.target.value)}
            />
            <Button
              variant="secondary"
              data-testid="generate-boundary"
              loading={scenarioPending}
              onClick={generateBoundary}
            >
              Generate boundary cases
            </Button>
          </div>
        </div>

        <div className={styles.runBlock}>
          <p className={`ff-label ff-secondary ${styles.blockHead}`}>RUNNING SCENARIOS</p>
          <p className="ff-body ff-secondary">
            Execution stays unavailable until the persistent simulator exists. Expected effects are computed
            from the compiled draft; nothing is sent anywhere.
          </p>
          <Button variant="secondary" data-testid="run-scenario" disabled>
            Run scenario
          </Button>
        </div>
      </section>
    </div>
  )
}
