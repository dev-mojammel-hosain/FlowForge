'use client'

import { motion, type HTMLMotionProps } from 'motion/react'
import { forwardRef, type ReactNode } from 'react'

import { useMotionReduced } from '../motion/provider'
import styles from '../styles/ui.module.css'

export interface IconButtonProps extends Omit<HTMLMotionProps<'button'>, 'children' | 'aria-label'> {
  readonly label: string
  readonly children: ReactNode
}

/** 44 × 44 target, 120 ms tint and press feedback, never an unlabeled icon. */
export const IconButton = forwardRef<HTMLButtonElement, IconButtonProps>(function IconButton(
  { label, children, disabled, ...rest },
  ref,
) {
  const reduced = useMotionReduced()
  const interaction: Pick<HTMLMotionProps<'button'>, 'whileHover' | 'whileTap'> =
    reduced || disabled === true ? {} : { whileHover: { scale: 0.99 }, whileTap: { scale: 0.985 } }
  return (
    <motion.button
      {...rest}
      {...interaction}
      ref={ref}
      type={rest.type ?? 'button'}
      className={`${styles.iconButton} ${rest.className ?? ''}`.trim()}
      aria-label={label}
      disabled={disabled}
      transition={{ duration: reduced ? 0 : 0.12, ease: [0.22, 1, 0.36, 1] }}
    >
      {children}
    </motion.button>
  )
})
