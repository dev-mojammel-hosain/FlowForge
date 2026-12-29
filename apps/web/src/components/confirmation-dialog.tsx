'use client'

import { useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react'

import { useMotionReduced } from '../motion/provider'
import { TextTransition } from '../motion/text-transition'
import styles from '../styles/ui.module.css'
import { Button } from './button'

type Stage = 'confirm' | 'saving' | 'confirmed'

/**
 * Native modal dialog: the browser gives the focus trap and Escape handling,
 * restore-focus is explicit, and the panel enters over 240 ms and exits over
 * 140 ms (both instant under reduced motion).
 */
export function ConfirmationDialog() {
  const reduced = useMotionReduced()
  const dialogRef = useRef<HTMLDialogElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const closeTimer = useRef<number | null>(null)
  const [open, setOpen] = useState(false)
  const [closing, setClosing] = useState(false)
  const [stage, setStage] = useState<Stage>('confirm')

  useEffect(() => {
    if (!open) return
    const dialog = dialogRef.current
    if (dialog !== null && !dialog.open) dialog.showModal()
    dialog?.querySelector<HTMLButtonElement>('[data-autofocus]')?.focus()
  }, [open])

  useEffect(() => {
    if (stage !== 'saving') return
    const timer = window.setTimeout(() => setStage('confirmed'), 600)
    return () => window.clearTimeout(timer)
  }, [stage])

  useEffect(() => {
    return () => {
      if (closeTimer.current !== null) window.clearTimeout(closeTimer.current)
    }
  }, [])

  function requestClose() {
    if (closing) return
    setClosing(true)
    closeTimer.current = window.setTimeout(() => {
      dialogRef.current?.close()
      setOpen(false)
      setClosing(false)
      setStage('confirm')
      triggerRef.current?.focus()
      closeTimer.current = null
    }, reduced ? 0 : 140)
  }

  const title = stage === 'confirmed' ? 'Invoice confirmed' : 'Confirm invoice?'
  const body =
    stage === 'confirmed'
      ? 'Invoice IMV-642 is confirmed.'
      : stage === 'saving'
        ? 'Confirming invoice…'
        : 'Check the result for IMV-642.'

  function trapTab(event: ReactKeyboardEvent<HTMLDialogElement>) {
    if (event.key !== 'Tab') return
    const dialog = dialogRef.current
    if (dialog === null) return
    const focusables = Array.from(
      dialog.querySelectorAll<HTMLElement>('button:not([disabled]), [href], input:not([disabled]), select, textarea'),
    )
    const first = focusables[0]
    const last = focusables[focusables.length - 1]
    if (first === undefined || last === undefined) return
    const active = document.activeElement
    if (event.shiftKey && (active === first || !dialog.contains(active))) {
      event.preventDefault()
      last.focus()
    } else if (!event.shiftKey && (active === last || !dialog.contains(active))) {
      event.preventDefault()
      first.focus()
    }
  }

  return (
    <div>
      <Button
        ref={triggerRef}
        variant="primary"
        onClick={() => {
          setStage('confirm')
          setOpen(true)
        }}
      >
        Confirm invoice
      </Button>
      {open ? (
        <dialog
          ref={dialogRef}
          className={styles.dialog}
          aria-labelledby="ff-dialog-title"
          onKeyDown={trapTab}
          onCancel={(event) => {
            event.preventDefault()
            requestClose()
          }}
        >
          <div className={`${styles.dialogPanel} ${closing ? styles.dialogPanelExit : styles.dialogPanelEnter}`}>
            <h2 id="ff-dialog-title" className="ff-heading">
              <TextTransition text={title} />
            </h2>
            <p className={styles.dialogBody}>
              <TextTransition text={body} />
            </p>
            <div className={styles.dialogActions}>
              {stage === 'confirmed' ? (
                <Button variant="primary" data-autofocus onClick={requestClose}>
                  Done
                </Button>
              ) : (
                <>
                  <Button variant="secondary" onClick={requestClose} disabled={stage === 'saving'}>
                    Cancel
                  </Button>
                  <Button
                    variant="primary"
                    data-autofocus
                    loading={stage === 'saving'}
                    onClick={() => setStage('saving')}
                  >
                    {stage === 'saving' ? 'Confirming…' : 'Confirm'}
                  </Button>
                </>
              )}
            </div>
          </div>
        </dialog>
      ) : null}
    </div>
  )
}
