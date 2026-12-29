'use client'

import { motion } from 'motion/react'
import { useRef, type KeyboardEvent } from 'react'

import { useMotionReduced } from '../motion/provider'
import styles from '../styles/ui.module.css'

export interface TabItem {
  readonly id: string
  readonly label: string
  readonly content: string
}

export interface TabsProps {
  readonly items: readonly TabItem[]
  readonly activeId: string
  readonly label: string
  readonly onChange: (id: string) => void
}

/**
 * Tabs with a single shared indicator. Arrow keys, Home and End move and select;
 * only the active tab is in the tab order.
 */
export function Tabs({ items, activeId, label, onChange }: TabsProps) {
  const reduced = useMotionReduced()
  const listRef = useRef<HTMLDivElement>(null)

  function move(event: KeyboardEvent<HTMLDivElement>) {
    const keys = ['ArrowRight', 'ArrowLeft', 'Home', 'End']
    if (!keys.includes(event.key)) return
    event.preventDefault()
    const index = items.findIndex((item) => item.id === activeId)
    let next = index
    if (event.key === 'ArrowRight') next = (index + 1) % items.length
    if (event.key === 'ArrowLeft') next = (index - 1 + items.length) % items.length
    if (event.key === 'Home') next = 0
    if (event.key === 'End') next = items.length - 1
    const target = items[next]
    if (target === undefined) return
    onChange(target.id)
    listRef.current?.querySelector<HTMLButtonElement>(`#tab-${target.id}`)?.focus()
  }

  const active = items.find((item) => item.id === activeId)

  return (
    <div>
      <div role="tablist" aria-label={label} className={styles.tabs} ref={listRef} onKeyDown={move}>
        {items.map((item) => {
          const selected = item.id === activeId
          return (
            <button
              key={item.id}
              id={`tab-${item.id}`}
              type="button"
              role="tab"
              className={styles.tab}
              aria-selected={selected}
              aria-controls={`panel-${item.id}`}
              tabIndex={selected ? 0 : -1}
              onClick={() => onChange(item.id)}
            >
              {item.label}
              {selected ? (
                <motion.span
                  layoutId="ff-tab-indicator"
                  className={styles.tabIndicator}
                  transition={{ duration: reduced ? 0 : 0.18, ease: [0.22, 1, 0.36, 1] }}
                />
              ) : null}
            </button>
          )
        })}
      </div>
      {active === undefined ? null : (
        <div
          id={`panel-${active.id}`}
          role="tabpanel"
          aria-labelledby={`tab-${active.id}`}
          className={styles.tabPanel}
        >
          {active.content}
        </div>
      )}
    </div>
  )
}
