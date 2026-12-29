'use client'

import { motion, type HTMLMotionProps } from 'motion/react'
import { forwardRef, type ReactNode } from 'react'

import { useMotionReduced } from '../motion/provider'
import styles from '../styles/ui.module.css'
import { CheckIcon } from './icons'

export type ButtonVariant = 'primary' | 'secondary' | 'destructive' | 'confirmed'

export interface ButtonProps extends Omit<HTMLMotionProps<'button'>, 'children'> {
  readonly variant?: ButtonVariant
  readonly loading?: boolean
  readonly children?: ReactNode
}

/**
 * Control feedback stays inside the 120 ms tier: a tint on hover/focus and a
 * subtle 0.985 press. Loading keeps the label in place and announces busy.
 */
export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = 'primary', loading = false, disabled, children, ...rest },
  ref,
) {
  const reduced = useMotionReduced()
  const isDisabled = disabled === true || loading
  const interaction: Pick<HTMLMotionProps<'button'>, 'whileHover' | 'whileTap'> =
    reduced || isDisabled ? {} : { whileHover: { scale: 0.99 }, whileTap: { scale: 0.985 } }
  return (
    <motion.button
      {...rest}
      {...interaction}
      ref={ref}
      type={rest.type ?? 'button'}
      className={`${styles.button} ${rest.className ?? ''}`.trim()}
      data-variant={variant}
      data-loading={loading ? 'true' : 'false'}
      disabled={isDisabled}
      aria-busy={loading || undefined}
      transition={{ duration: reduced ? 0 : 0.12, ease: [0.22, 1, 0.36, 1] }}
    >
      {loading ? <span className={styles.spinner} aria-hidden="true" /> : null}
      {variant === 'confirmed' && !loading ? <CheckIcon /> : null}
      <span>{children}</span>
    </motion.button>
  )
})
