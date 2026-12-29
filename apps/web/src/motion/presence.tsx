'use client'

import { AnimatePresence, motion } from 'motion/react'
import type { ReactNode } from 'react'

import { useMotionReduced } from './provider'

const EASE = [0.22, 1, 0.36, 1] as const

/**
 * Presence primitive for dialogs and toasts: opacity plus 4–8 px travel,
 * 240 ms entry and a shorter 140 ms exit. Reduced motion mounts instantly.
 */
export function Presence({ show, children }: { show: boolean; children: ReactNode }) {
  const reduced = useMotionReduced()
  const variants = {
    hidden: { opacity: reduced ? 1 : 0, y: reduced ? 0 : 6 },
    visible: { opacity: 1, y: 0, transition: { duration: reduced ? 0 : 0.24, ease: EASE } },
    exit: { opacity: reduced ? 1 : 0, y: reduced ? 0 : 4, transition: { duration: reduced ? 0 : 0.14, ease: EASE } },
  }
  return (
    <AnimatePresence initial={false}>
      {show ? (
        <motion.div initial="hidden" animate="visible" exit="exit" variants={variants}>
          {children}
        </motion.div>
      ) : null}
    </AnimatePresence>
  )
}
