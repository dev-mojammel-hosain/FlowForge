'use client'

import { AnimatePresence, motion } from 'motion/react'

import styles from './motion.module.css'
import { useMotionReduced } from './provider'

const EASE = [0.22, 1, 0.36, 1] as const

/**
 * Crossfade changed labels in reserved space. First paint is always static, so
 * SSR text is never hidden or delayed; only a user-initiated change animates.
 */
export function TextTransition({
  text,
  className,
  testId,
}: {
  text: string
  className?: string
  testId?: string
}) {
  const reduced = useMotionReduced()
  return (
    <span className={styles.reserved} data-testid={testId}>
      <AnimatePresence initial={false}>
        <motion.span
          key={text}
          className={className}
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: reduced ? 0 : 0.12, ease: EASE }}
        >
          {text}
        </motion.span>
      </AnimatePresence>
    </span>
  )
}
