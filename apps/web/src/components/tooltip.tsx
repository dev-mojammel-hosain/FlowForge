'use client'

import { AnimatePresence, motion } from 'motion/react'
import { useId, useState } from 'react'

import { useMotionReduced } from '../motion/provider'
import styles from '../styles/ui.module.css'
import { Button } from './button'

/**
 * Tooltip that opens on focus as well as pointer, closes on Escape and is
 * announced through aria-describedby. Never a hover-only action.
 */
export function Tooltip({ label = 'Hold to preview' }: { label?: string }) {
  const id = useId()
  const reduced = useMotionReduced()
  const [open, setOpen] = useState(false)
  return (
    <span
      className={styles.tooltipWrap}
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
    >
      <Button
        variant="secondary"
        aria-describedby={open ? id : undefined}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onPointerDown={() => setOpen(true)}
        onKeyDown={(event) => {
          if (event.key === 'Escape') {
            setOpen(false)
            event.currentTarget.blur()
          }
        }}
      >
        {label}
      </Button>
      <AnimatePresence>
        {open ? (
          <motion.span
            role="tooltip"
            id={id}
            className={styles.tooltip}
            initial={{ opacity: 0, y: reduced ? 0 : 4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: reduced ? 0 : 4 }}
            transition={{ duration: reduced ? 0 : 0.12, ease: [0.22, 1, 0.36, 1] }}
          >
            Hold to preview. Focus opens this tooltip too.
          </motion.span>
        ) : null}
      </AnimatePresence>
    </span>
  )
}
