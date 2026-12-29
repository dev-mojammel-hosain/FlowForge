'use client'

import { motion } from 'motion/react'
import { useState } from 'react'

import { useMotionReduced } from '../motion/provider'
import styles from '../styles/ui.module.css'
import { AlertIcon } from './icons'
import { StatusPill, type StatusTone } from './status-pill'

export interface InvoiceRow {
  readonly id: string
  readonly vendor: string
  readonly tone: StatusTone
  readonly label: string
  readonly error?: boolean
}

export interface InvoiceTableProps {
  readonly rows: readonly InvoiceRow[]
  readonly reorderable?: boolean
}

/** Rows keep their identity and selection through a keyed layout change. */
export function InvoiceTable({ rows, reorderable = false }: InvoiceTableProps) {
  const reduced = useMotionReduced()
  const [order, setOrder] = useState<readonly string[]>(() => rows.map((row) => row.id))
  const [selected, setSelected] = useState<string | null>(rows[0]?.id ?? null)
  const ordered = order.flatMap((id) => rows.filter((row) => row.id === id))

  return (
    <div>
      {reorderable ? (
        <p className={styles.rowActions}>
          <button type="button" className={styles.linkButton} onClick={() => setOrder((current) => [...current].reverse())}>
            Reverse row order
          </button>
        </p>
      ) : null}
      <div className={styles.tableScroll}>
      <table className={styles.table}>
        <caption>Invoice check · select a row, then reorder it</caption>
        <thead>
          <tr>
            <th scope="col">Invoice</th>
            <th scope="col">Vendor</th>
            <th scope="col">Status</th>
          </tr>
        </thead>
        <tbody>
          {ordered.map((row) => {
            const isSelected = selected === row.id
            return (
              <motion.tr
                key={row.id}
                layout={reduced ? false : 'position'}
                transition={{ duration: reduced ? 0 : 0.18, ease: [0.22, 1, 0.36, 1] }}
                className={styles.row}
                data-selected={isSelected}
                data-error={row.error === true}
              >
                <td className={styles.monoCell}>{row.id}</td>
                <td>
                  {row.error === true ? (
                    <span className={styles.rowError}>
                      <AlertIcon /> Check vendor
                    </span>
                  ) : (
                    <span className={styles.monoCell}>{row.vendor}</span>
                  )}
                </td>
                <td>
                  <span className={styles.rowActions}>
                    <StatusPill tone={row.tone} label={row.label} />
                    <button
                      type="button"
                      className={styles.linkButton}
                      aria-pressed={isSelected}
                      onClick={() => setSelected(row.id)}
                    >
                      {isSelected ? 'Selected' : 'Select'} {row.id}
                    </button>
                  </span>
                </td>
              </motion.tr>
            )
          })}
        </tbody>
      </table>
      </div>
    </div>
  )
}
