'use client'

import { useEffect, useRef, useState } from 'react'

import styles from './motion.module.css'

/**
 * Values, identifiers and timers update immediately in tabular figures and get
 * one brief surrounding highlight; the text itself never animates.
 */
export function StatusValue({ text, className }: { text: string; className?: string }) {
  const [highlight, setHighlight] = useState(false)
  const previous = useRef(text)
  useEffect(() => {
    if (previous.current === text) return
    previous.current = text
    setHighlight(true)
    const timer = window.setTimeout(() => setHighlight(false), 300)
    return () => window.clearTimeout(timer)
  }, [text])
  const classes = `${className ?? ''} ${highlight ? styles.highlight : ''}`.trim()
  return (
    <span className={classes} aria-live="polite">
      {text}
    </span>
  )
}
