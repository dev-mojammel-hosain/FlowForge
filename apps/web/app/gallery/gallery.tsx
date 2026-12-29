'use client'

import { motion } from 'motion/react'
import { useEffect, useState } from 'react'

import { Button } from '@/components/button'
import { Checkbox } from '@/components/checkbox'
import { ConfirmationDialog } from '@/components/confirmation-dialog'
import { Dropdown } from '@/components/dropdown'
import { EvidenceChip } from '@/components/evidence-chip'
import { Field } from '@/components/field'
import { IconButton } from '@/components/icon-button'
import { ChevronLeftIcon, ChevronRightIcon, CopyIcon, PauseIcon } from '@/components/icons'
import { LibraryIndexItem } from '@/components/library-index-item'
import { Progress, type ProgressState } from '@/components/progress'
import { Skeleton } from '@/components/skeleton'
import { StatusPill } from '@/components/status-pill'
import { InvoiceTable } from '@/components/table-row'
import { Tabs, type TabItem } from '@/components/tabs'
import { ToastRegion } from '@/components/toast'
import { Tooltip } from '@/components/tooltip'
import { MOTION_INVENTORY } from '@/motion/inventory'
import { useMotionPreference } from '@/motion/provider'
import { StatusValue } from '@/motion/status'
import { TextTransition } from '@/motion/text-transition'
import styles from './gallery.module.css'

const PALETTE = [
  { name: 'intent/primary', value: '#006249' },
  { name: 'intent/media-accent', value: '#9CF2BA' },
  { name: 'intent/destructive', value: '#A52D30' },
  { name: 'surface/media', value: '#0E1A17' },
  { name: 'surface/workspace', value: '#F4F6F3' },
  { name: 'surface/neutral', value: '#EBEEEA' },
  { name: 'text/primary', value: '#16211D' },
  { name: 'text/secondary', value: '#4F5D58' },
  { name: 'border/control', value: '#7C8983' },
  { name: 'focus/dark', value: '#9CF2BA' },
] as const

const TYPE_SCALE = [
  { name: 'Display', className: 'ff-display', spec: 'Inter Semi Bold · 28/36 · -0.5' },
  { name: 'Title', className: 'ff-title', spec: '21/28 · -0.3' },
  { name: 'Heading', className: 'ff-heading', spec: '16/24 · -0.15' },
  { name: 'Body', className: 'ff-body', spec: 'Inter Regular · 14/21' },
  { name: 'Label', className: 'ff-label', spec: 'Inter Medium · 13/18' },
  { name: 'Mono', className: 'ff-mono', spec: 'IBM Plex Mono · 13/18' },
] as const

const TABS: readonly TabItem[] = [
  { id: 'workflow', label: 'Workflow', content: 'Workflow: the recorded steps and the correction at 00:12:48.' },
  { id: 'evidence', label: 'Evidence', content: 'Evidence: two statements around the same invoice threshold.' },
  { id: 'focus', label: 'Focus', content: 'Focus: the exact frame where the value changes at $1,000.' },
]

const INVOICE_ROWS = [
  { id: 'IMV-642', vendor: 'W-7', tone: 'ready' as const, label: 'Ready' },
  { id: 'IMV-642b', vendor: 'W-7', tone: 'review' as const, label: 'Needs review' },
  { id: 'IMV-631', vendor: 'W-7', tone: 'error' as const, label: 'Error', error: true },
]

// GALLERY_COMPONENT
export function Gallery() {
  const { reduced, forceReduced, setForceReduced } = useMotionPreference()
  const [activeTab, setActiveTab] = useState('workflow')
  const [includeEvidence, setIncludeEvidence] = useState(true)
  const [selectedChip, setSelectedChip] = useState('hold-1248')
  const [progress, setProgress] = useState<{ value: number; state: ProgressState }>({ value: 64, state: 'progress' })
  const [loaded, setLoaded] = useState(false)
  const [operation, setOperation] = useState('In progress')
  const [revealCount, setRevealCount] = useState(0)
  const [buttonStage, setButtonStage] = useState<'idle' | 'loading' | 'confirmed'>('idle')

  useEffect(() => {
    if (buttonStage !== 'loading') return
    const timer = window.setTimeout(() => setButtonStage('confirmed'), 600)
    return () => window.clearTimeout(timer)
  }, [buttonStage])

  return (
    <div className={styles.shell}>
      <header className={styles.header}>
        <span className={styles.lockup}>
          <span className={styles.lockupMark} aria-hidden="true">
            ◈
          </span>
          FlowForge
        </span>
        <span className={styles.context}>
          <span>Northwind Studio</span>
          <span className={styles.contextRule} aria-hidden="true" />
          <span>DESIGN LIBRARY / 001</span>
        </span>
      </header>
      <div className={styles.workspace}>
        <aside className={styles.index} aria-label="Library sections">
          <div className={styles.indexHeading}>
            <span className={styles.indexEyebrow}>DESIGN / LIBRARY</span>
            <span className={styles.indexTitle}>Foundations</span>
          </div>
          <nav className={styles.indexList} aria-label="Library chapters">
            <LibraryIndexItem href="#foundations" label="Foundations" current />
            <LibraryIndexItem href="#components" label="Components" />
            <LibraryIndexItem href="#feedback" label="Interactions" />
            <LibraryIndexItem href="#motion" label="Motion" />
            <LibraryIndexItem href="#handoff" label="Handoff" disabled />
          </nav>
          <div className={styles.indexNote}>
            <span className="ff-mono">FLOORPLAN / 001</span>
            <span>Following a recorded workflow, not guessing what it means.</span>
          </div>
        </aside>
        <main id="main" className={styles.content}>
          <div className={styles.intro} id="foundations">
            <p className="ff-eyebrow">FOUNDATIONS · MOTION LIBRARY</p>
            <h1 className="ff-display">Trace the result back to the moment.</h1>
            <p className="ff-body ff-secondary">
              A verified replay of a recorded workflow and the corrections it produced. Every later screen reuses
              these tokens, primitives and motion treatments.
            </p>
            <div className={styles.toggleRow}>
              <Checkbox
                id="reduced-motion"
                label="Force reduced motion"
                checked={forceReduced}
                onCheckedChange={setForceReduced}
              />
              <span className={styles.sectionHint}>
                Effective: {reduced ? 'reduced variants' : 'system preference'}
              </span>
            </div>
          </div>

          <section className={styles.section} aria-labelledby="palette-title">
            <div className={styles.sectionHead}>
              <h2 id="palette-title" className={styles.sectionTitle}>
                Semantic palette
              </h2>
              <span className={styles.sectionHint}>D01 variables, mirrored 1:1; only the group separator changes</span>
            </div>
            <div className={styles.swatches}>
              {PALETTE.map((swatch) => (
                <div key={swatch.name} className={styles.swatch}>
                  <span className={styles.swatchChip} style={{ background: swatch.value }} aria-hidden="true" />
                  <span className={`ff-mono ${styles.swatchName}`}>{swatch.name}</span>
                  <span className={`ff-mono ${styles.swatchValue}`}>{swatch.value}</span>
                </div>
              ))}
            </div>
          </section>

          <section className={styles.section} aria-labelledby="type-title">
            <div className={styles.sectionHead}>
              <h2 id="type-title" className={styles.sectionTitle}>
                Type ramp
              </h2>
              <span className={styles.sectionHint}>Local variable fonts; tabular figures for values</span>
            </div>
            <div className={styles.typeRow}>
              {TYPE_SCALE.map((role) => (
                <div key={role.name} className={styles.typeCell}>
                  <span className={role.className}>Trace the result</span>
                  <span className="ff-mono ff-secondary">{role.spec}</span>
                </div>
              ))}
            </div>
          </section>

          <section className={styles.section} id="components" aria-labelledby="components-title">
            <div className={styles.sectionHead}>
              <h2 id="components-title" className={styles.sectionTitle}>
                Component variants
              </h2>
              <span className={styles.sectionHint}>
                Reusable controls, feedback and evidence states on a shared 4 px grid
              </span>
            </div>
            <div className={styles.specimenGrid}>
              <div className={`${styles.specimen} ${styles.specimenWide}`}>
                <span className={styles.specimenLabel}>01 / BUTTON · control feedback and states</span>
                <div className={styles.specimenRow}>
                  <Button
                    data-testid="demo-confirm"
                    variant="primary"
                    loading={buttonStage === 'loading'}
                    onClick={() => setButtonStage(buttonStage === 'confirmed' ? 'idle' : 'loading')}
                  >
                    {buttonStage === 'confirmed' ? 'Confirmed' : 'Confirm invoice'}
                  </Button>
                  <Button variant="secondary">Cancel</Button>
                  <Button variant="destructive">Destructive</Button>
                  <Button variant="confirmed">Confirmed</Button>
                  <Button variant="primary" disabled>
                    Disabled
                  </Button>
                </div>
              </div>
              <div className={styles.specimen}>
                <span className={styles.specimenLabel}>02 / FIELD · persistent label and error</span>
                <Field
                  id="vendor-default"
                  label="Vendor ID"
                  placeholder="W-7"
                  defaultValue="W-7"
                  hint="Use the vendor ID from the invoice."
                />
                <Field
                  id="vendor-error"
                  label="Vendor ID"
                  defaultValue="W-7"
                  error="Use a 7-digit vendor ID. W-7 is too short."
                />
              </div>
              <div className={styles.specimen}>
                <span className={styles.specimenLabel}>02b / FIELD · disabled and read-only</span>
                <Field id="vendor-disabled" label="Vendor ID" defaultValue="W-7" disabled hint="Disabled" />
                <Field id="vendor-readonly" label="Vendor ID" defaultValue="W-7" readOnly hint="Read only" />
              </div>
              <div className={styles.specimen}>
                <span className={styles.specimenLabel}>03 / ICON BUTTON · 44 × 44 targets</span>
                <div className={styles.specimenRow}>
                  <IconButton label="Previous frame">
                    <ChevronLeftIcon />
                  </IconButton>
                  <IconButton label="Next frame">
                    <ChevronRightIcon />
                  </IconButton>
                  <IconButton label="Copy timecode">
                    <CopyIcon />
                  </IconButton>
                  <IconButton label="Pause playback">
                    <PauseIcon />
                  </IconButton>
                  <IconButton label="Unavailable" disabled>
                    <PauseIcon />
                  </IconButton>
                </div>
              </div>
              <div className={styles.specimen}>
                <span className={styles.specimenLabel}>04 / CHECKBOX · space toggles, mixed stays mixed</span>
                <Checkbox
                  id="include-evidence"
                  label="Include evidence"
                  checked={includeEvidence}
                  onCheckedChange={setIncludeEvidence}
                />
                <Checkbox id="mixed-evidence" label="Include evidence (mixed)" indeterminate />
                <Checkbox id="disabled-evidence" label="Include evidence" disabled />
                <Checkbox id="invalid-evidence" label="Include evidence" invalid />
              </div>
              <div className={styles.specimen}>
                <span className={styles.specimenLabel}>05 / TABS · one shared indicator</span>
                <Tabs items={TABS} activeId={activeTab} label="Evidence views" onChange={setActiveTab} />
              </div>
              <div className={`${styles.specimen} ${styles.specimenWide}`}>
                <span className={styles.specimenLabel}>06 / TABLE ROW · keyed selection and error state</span>
                <InvoiceTable rows={INVOICE_ROWS} reorderable />
              </div>
              <div className={`${styles.specimen} ${styles.specimenWide}`}>
                <span className={styles.specimenLabel}>07 / EVIDENCE CHIP · timecode stays in place</span>
                <div className={styles.darkSurface} data-surface="media">
                  <div className={styles.specimenRow}>
                    <EvidenceChip
                      timecode="00:12:48"
                      label="Hold"
                      selected={selectedChip === 'hold-1248'}
                      onSelect={() => setSelectedChip('hold-1248')}
                    />
                    <EvidenceChip
                      timecode="00:12:05"
                      label="Hold"
                      selected={selectedChip === 'hold-1205'}
                      onSelect={() => setSelectedChip('hold-1205')}
                    />
                    <EvidenceChip
                      timecode="00:12:48"
                      label="Release"
                      selected={selectedChip === 'release'}
                      onSelect={() => setSelectedChip('release')}
                    />
                    <EvidenceChip timecode="00:12:48" label="Disabled" disabled />
                  </div>
                </div>
              </div>
            </div>
          </section>

          <section className={styles.section} id="feedback" aria-labelledby="feedback-title">
            <div className={styles.sectionHead}>
              <h2 id="feedback-title" className={styles.sectionTitle}>
                Interactions and status
              </h2>
              <span className={styles.sectionHint}>Tooltip, toast, dialog, progress, pills and skeleton</span>
            </div>
            <div className={styles.specimenGrid}>
              <div className={styles.specimen}>
                <span className={styles.specimenLabel}>08 / TOOLTIP · focus also opens it</span>
                <Tooltip />
              </div>
              <div className={`${styles.specimen} ${styles.specimenWide}`}>
                <span className={styles.specimenLabel}>09 / TOAST · question, success and error tones</span>
                <ToastRegion />
              </div>
              <div className={styles.specimen}>
                <span className={styles.specimenLabel}>10 / CONFIRMATION DIALOG · native top layer</span>
                <ConfirmationDialog />
              </div>
              <div className={styles.specimen}>
                <span className={styles.specimenLabel}>11 / PROGRESS · real value and state</span>
                <Progress label="Invoice check" value={progress.value} state={progress.state} />
                <div className={styles.specimenRow}>
                  <Button variant="secondary" onClick={() => setProgress({ value: 100, state: 'complete' })}>
                    Complete
                  </Button>
                  <Button variant="secondary" onClick={() => setProgress({ value: 64, state: 'error' })}>
                    Error
                  </Button>
                  <Button variant="secondary" onClick={() => setProgress({ value: 64, state: 'progress' })}>
                    Reset
                  </Button>
                </div>
                <p className="ff-label ff-secondary">
                  Operation status: <TextTransition text={operation} testId="operation-status" />
                </p>
                <div className={styles.specimenRow}>
                  <Button variant="secondary" onClick={() => setOperation('In progress')}>
                    Set in progress
                  </Button>
                  <Button variant="secondary" onClick={() => setOperation('Complete')}>
                    Set complete
                  </Button>
                </div>
              </div>
              <div className={styles.specimen}>
                <span className={styles.specimenLabel}>12 / STATUS PILL · quiet tones</span>
                <div className={styles.specimenRow}>
                  <StatusPill tone="ready" label="Ready" />
                  <StatusPill tone="review" label="Needs review" />
                  <StatusPill tone="error" label="Error" />
                  <StatusPill tone="pending" label="Pending" />
                </div>
              </div>
              <div className={styles.specimen}>
                <span className={styles.specimenLabel}>13b / DROPDOWN · keyboard listbox</span>
                <Dropdown />
              </div>
              <div className={styles.specimen}>
                <span className={styles.specimenLabel}>13 / SKELETON · static under reduced motion</span>
                <Checkbox id="skeleton-loaded" label="Show loaded invoice" checked={loaded} onCheckedChange={setLoaded} />
                {loaded ? (
                  <div className={styles.loadedPanel}>
                    <span className="ff-label">Invoice IMV-642</span>
                    <StatusValue className="ff-mono" text="W-7 · Ready" />
                  </div>
                ) : (
                  <Skeleton />
                )}
              </div>
            </div>
          </section>

          <section className={styles.section} id="motion" aria-labelledby="motion-title">
            <div className={styles.sectionHead}>
              <h2 id="motion-title" className={styles.sectionTitle}>
                Motion inventory
              </h2>
              <span className={styles.sectionHint}>Every component and text role, with its reduced equivalent</span>
            </div>
            <div className={styles.specimen}>
              <span className={styles.specimenLabel}>Grouped reveal · user-initiated, never on first paint</span>
              <div className={styles.specimenRow}>
                <Button variant="secondary" onClick={() => setRevealCount((count) => count + 1)}>
                  Replay group reveal
                </Button>
                <span className="ff-label ff-secondary">Values and identifiers update immediately</span>
              </div>
              <motion.div
                key={revealCount}
                id="reveal-group"
                className={styles.loadedPanel}
                initial={revealCount === 0 ? false : { opacity: reduced ? 1 : 0.65, y: reduced ? 0 : 4 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: reduced ? 0 : 0.24, ease: [0.22, 1, 0.36, 1] }}
              >
                <span className="ff-title">Trace the result back to the moment.</span>
                <span className="ff-body ff-secondary">
                  One grouped reveal for the heading and its supporting copy. The text renders on first paint.
                </span>
              </motion.div>
            </div>
            <div className={styles.tableScroll}>
            <table className={styles.inventoryTable}>
              <caption className="ff-label ff-secondary">
                Role, trigger, motion, duration, reduced fallback and the browser test that observes it.
              </caption>
              <thead>
                <tr>
                  <th scope="col">Role</th>
                  <th scope="col">Trigger</th>
                  <th scope="col">Motion</th>
                  <th scope="col">Duration</th>
                  <th scope="col">Reduced</th>
                  <th scope="col">Test</th>
                </tr>
              </thead>
              <tbody>
                {MOTION_INVENTORY.map((entry) => (
                  <tr key={entry.id}>
                    <td>
                      <span className="ff-mono">{entry.role}</span>
                    </td>
                    <td>{entry.trigger}</td>
                    <td>
                      {entry.from} → {entry.to}
                    </td>
                    <td className="ff-mono">{entry.durationMs === 0 ? 'instant' : `${entry.durationMs} ms`}</td>
                    <td>{entry.reduced}</td>
                    <td className="ff-mono">{entry.test}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
            <ul className={styles.requirementList}>
              <li>Keyboard: every control is reachable and focus stays visible at 2 px.</li>
              <li>Touch: 44 px targets; pointer actions are never the only path.</li>
              <li>Reflow: 390, 768 and 1440 widths; 200% zoom keeps text readable.</li>
              <li>Reduced motion: transforms, shimmer, loops and stagger are off; labels and values swap immediately.</li>
              <li>Interruptions: animations cancel, progress never invents a value, and focus is restored on close.</li>
            </ul>
          </section>

          <section className={styles.section} id="handoff" aria-labelledby="handoff-title">
            <div className={styles.sectionHead}>
              <h2 id="handoff-title" className={styles.sectionTitle}>
                Handoff
              </h2>
              <span className={styles.sectionHint}>Local written direction · 1440 × 960, 768 and 390 × 844</span>
            </div>
            <p className={styles.footerNote}>
              This batch ships the foundation only: tokens, accessible primitives, the shared motion inventory and
              browser proof. Product routes, capture tools and operator screens arrive in later batches and reuse
              these same tokens and components. No product surface is exposed here.
            </p>
          </section>
        </main>
      </div>
    </div>
  )
}
