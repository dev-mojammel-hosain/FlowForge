'use client'

import { useActionState, useEffect, useRef, useState } from 'react'

import { Button } from '@/components/button'
import { Field } from '@/components/field'
import { TextTransition } from '@/motion/text-transition'
import { useMotionReduced } from '@/motion/provider'
import styles from './workspace.module.css'
import {
  createFlowAction,
  renameFlowAction,
  resetSampleAction,
  type CommandState,
} from './actions'

const INITIAL: CommandState = { status: null, message: null }

function toneOf(state: CommandState): 'ok' | 'error' | 'info' {
  if (state.status === 'ok') return 'ok'
  if (state.status === null) return 'info'
  return 'error'
}

/** Create one draft workflow. Nothing runs; the draft stays provisional. */
export function CreateFlowForm() {
  const [state, action, pending] = useActionState(createFlowAction, INITIAL)
  return (
    <form action={action} className={styles.createForm} id="new-workflow">
      <Field
        id="new-flow-name"
        name="name"
        label="New workflow name"
        maxLength={120}
        required
        readOnly={pending}
        full
        hint="Creates a provisional draft. No step can run before the typed compiler exists."
      />
      <div className={styles.formActions}>
        <Button type="submit" variant="primary" loading={pending}>
          {pending ? 'Creating…' : 'Create draft'}
        </Button>
        <p className={styles.commandMessage} data-tone={toneOf(state)} role="status" aria-live="polite">
          {state.message === null ? null : <TextTransition text={state.message} />}
        </p>
      </div>
    </form>
  )
}

/** Rename under the version this row was rendered with; a stale form is refused. */
export function RenameFlowForm({
  flowId,
  version,
  name,
}: {
  readonly flowId: string
  readonly version: number
  readonly name: string
}) {
  const [state, action, pending] = useActionState(renameFlowAction, INITIAL)
  return (
    <div className={styles.renameBlock}>
      <details className={styles.rename}>
        <summary className={styles.renameSummary}>Rename</summary>
        <form action={action} className={styles.renameForm}>
          <input type="hidden" name="flow_id" value={flowId} />
          <input type="hidden" name="version" value={version} />
          <Field
            id={`rename-${flowId}`}
            name="name"
            label="Workflow name"
            defaultValue={name}
            maxLength={120}
            required
            readOnly={pending}
            full
          />
          <div className={styles.formActions}>
            <Button type="submit" variant="secondary" loading={pending}>
              {pending ? 'Saving…' : 'Save name'}
            </Button>
          </div>
        </form>
      </details>
      <p className={styles.commandMessage} data-tone={toneOf(state)} role="status" aria-live="polite">
        {state.message === null ? null : <TextTransition text={state.message} />}
      </p>
      {state.status === 'stale' ? (
        <a className={styles.retryLink} href="/workspace">
          Reload the workspace
        </a>
      ) : null}
    </div>
  )
}

/**
 * Reset confirmation. It states exactly what is restored and what is kept, and
 * it never claims a result before the API answers.
 */
export function ResetSampleDialog({ sampleName }: { readonly sampleName: string }) {
  const reduced = useMotionReduced()
  const [state, action, pending] = useActionState(resetSampleAction, INITIAL)
  const [open, setOpen] = useState(false)
  const [closing, setClosing] = useState(false)
  const dialogRef = useRef<HTMLDialogElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const closeTimer = useRef<number | null>(null)

  useEffect(() => {
    if (!open) return
    const dialog = dialogRef.current
    if (dialog !== null && !dialog.open) dialog.showModal()
    dialog?.querySelector<HTMLButtonElement>('[data-autofocus]')?.focus()
  }, [open])

  useEffect(() => {
    if (state.status !== 'ok') return
    requestClose()
    // Every completed action returns a new state object, so a second successful
    // reset in the same session also closes the dialog.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state])

  useEffect(() => {
    return () => {
      if (closeTimer.current !== null) window.clearTimeout(closeTimer.current)
    }
  }, [])

  function requestClose() {
    if (closing) return
    setClosing(true)
    closeTimer.current = window.setTimeout(
      () => {
        dialogRef.current?.close()
        setOpen(false)
        setClosing(false)
        triggerRef.current?.focus()
        closeTimer.current = null
      },
      reduced ? 0 : 140,
    )
  }

  return (
    <>
      <Button ref={triggerRef} variant="secondary" onClick={() => setOpen(true)}>
        Reset sample
      </Button>
      {open ? (
        <dialog
          ref={dialogRef}
          className={styles.dialog}
          aria-labelledby="reset-title"
          onCancel={(event) => {
            event.preventDefault()
            requestClose()
          }}
        >
          <div className={`${styles.dialogPanel} ${closing ? styles.panelExit : styles.panelEnter}`}>
            <h2 id="reset-title" className="ff-heading">
              Reset the synthetic sample?
            </h2>
            <p className="ff-body">
              “{sampleName}” returns to its recorded fixture at a new draft revision. Your own workflows,
              names and drafts are kept exactly as they are.
            </p>
            <p className={`ff-label ${styles.dialogHint}`}>
              Fixtures are synthetic and labelled Sample. Nothing is sent anywhere.
            </p>
            <form action={action} className={styles.dialogActions}>
              <input type="hidden" name="sample_id" value="invoice-intake" />
              <Button variant="secondary" type="button" onClick={requestClose} disabled={pending}>
                Cancel
              </Button>
              <Button variant="primary" type="submit" data-autofocus loading={pending}>
                {pending ? 'Resetting…' : 'Reset sample'}
              </Button>
            </form>
            <p className={styles.commandMessage} data-tone={toneOf(state)} role="status" aria-live="polite">
              {state.message === null ? null : <TextTransition text={state.message} />}
            </p>
          </div>
        </dialog>
      ) : null}
    </>
  )
}
