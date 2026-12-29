'use client'

import { AnimatePresence, motion } from 'motion/react'
import { useEffect, useState } from 'react'

import { useMotionReduced } from '../motion/provider'
import styles from '../styles/ui.module.css'
import { Button } from './button'
import { XIcon } from './icons'

type ToastTone = 'question' | 'success' | 'error'

interface ToastItem {
  readonly id: number
  readonly tone: ToastTone
  readonly message: string
}

let nextToastId = 1

function ToastCard({ item, onDismiss }: { item: ToastItem; onDismiss: (id: number) => void }) {
  const reduced = useMotionReduced()
  useEffect(() => {
    const timer = window.setTimeout(() => onDismiss(item.id), 8000)
    return () => window.clearTimeout(timer)
  }, [item.id, onDismiss])
  return (
    <motion.div
      initial={{ opacity: reduced ? 1 : 0, y: reduced ? 0 : 6 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: reduced ? 1 : 0, y: reduced ? 0 : 4 }}
      transition={{ duration: reduced ? 0 : 0.24, ease: [0.22, 1, 0.36, 1] }}
    >
      <div className={styles.toast} data-tone={item.tone} role={item.tone === 'error' ? 'alert' : 'status'}>
        <span className={styles.toastMessage}>{item.message}</span>
        <button
          type="button"
          className={styles.toastDismiss}
          aria-label={`Dismiss ${item.message}`}
          onClick={() => onDismiss(item.id)}
        >
          <XIcon />
        </button>
      </div>
    </motion.div>
  )
}

/** Toast region: presence over 240 ms, 8 s auto-dismiss, manual close, no focus trap. */
export function ToastRegion() {
  const [toasts, setToasts] = useState<readonly ToastItem[]>([])
  const add = (tone: ToastTone, message: string) =>
    setToasts((current) => [...current, { id: nextToastId++, tone, message }])
  const dismiss = (id: number) => setToasts((current) => current.filter((item) => item.id !== id))
  return (
    <div>
      <div className={styles.rowActions}>
        <Button variant="secondary" onClick={() => add('question', 'Check the vendor ID')}>
          Question toast
        </Button>
        <Button variant="secondary" onClick={() => add('success', 'Invoice confirmed')}>
          Success toast
        </Button>
        <Button variant="secondary" onClick={() => add('error', 'Invoice not confirmed')}>
          Error toast
        </Button>
      </div>
      <div className={styles.toastViewport} aria-live="polite" aria-atomic="false">
        <AnimatePresence initial={false}>
          {toasts.map((item) => (
            <ToastCard key={item.id} item={item} onDismiss={dismiss} />
          ))}
        </AnimatePresence>
      </div>
    </div>
  )
}
