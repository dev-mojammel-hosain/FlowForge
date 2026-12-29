'use client'

import { AnimatePresence, motion } from 'motion/react'
import { useId, useRef, useState, type KeyboardEvent } from 'react'

import { useMotionReduced } from '../motion/provider'
import styles from '../styles/ui.module.css'
import { CheckIcon, ChevronDownIcon } from './icons'

const OPTIONS = [
  { id: 'workflow', label: 'Workflow' },
  { id: 'evidence', label: 'Evidence', timecode: '00:12:48' },
] as const

type OptionId = (typeof OPTIONS)[number]['id']

/**
 * Combobox/listbox dropdown with full keyboard support: Arrow keys move,
 * Enter selects, Escape and Tab close. Open/close is 120 ms, instant reduced.
 */
export function Dropdown() {
  const reduced = useMotionReduced()
  const listId = useId()
  const buttonRef = useRef<HTMLButtonElement>(null)
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const [selected, setSelected] = useState<OptionId>('workflow')
  const selectedOption = OPTIONS.find((option) => option.id === selected) ?? OPTIONS[0]
  const activeOption = OPTIONS[active] ?? OPTIONS[0]

  function choose(index: number) {
    const option = OPTIONS[index]
    if (option === undefined) return
    setSelected(option.id)
    setOpen(false)
    buttonRef.current?.focus()
  }

  function onKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      if (!open) {
        setOpen(true)
        setActive(selected === 'workflow' ? 0 : 1)
        return
      }
      setActive((current) =>
        event.key === 'ArrowDown' ? (current + 1) % OPTIONS.length : (current - 1 + OPTIONS.length) % OPTIONS.length,
      )
      return
    }
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      if (open) choose(active)
      else setOpen(true)
      return
    }
    if (event.key === 'Escape') {
      setOpen(false)
      return
    }
    if (event.key === 'Tab') setOpen(false)
  }

  return (
    <div className={styles.dropdown}>
      <button
        ref={buttonRef}
        type="button"
        role="combobox"
        className={styles.dropdownButton}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={listId}
        aria-activedescendant={open ? `${listId}-${activeOption.id}` : undefined}
        aria-label="Library scope"
        onClick={() => setOpen((current) => !current)}
        onKeyDown={onKeyDown}
      >
        <span>{selectedOption.label}</span>
        <ChevronDownIcon />
      </button>
      <AnimatePresence>
        {open ? (
          <motion.ul
            id={listId}
            role="listbox"
            aria-label="Library scope"
            className={styles.dropdownList}
            initial={{ opacity: reduced ? 1 : 0, y: reduced ? 0 : 4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: reduced ? 1 : 0, y: reduced ? 0 : 4 }}
            transition={{ duration: reduced ? 0 : 0.12, ease: [0.22, 1, 0.36, 1] }}
          >
            {OPTIONS.map((option, index) => (
              <li
                key={option.id}
                id={`${listId}-${option.id}`}
                role="option"
                aria-selected={option.id === selected}
                data-active={index === active}
                className={styles.option}
                onMouseEnter={() => setActive(index)}
                onClick={() => choose(index)}
              >
                <span>{option.label}</span>
                {'timecode' in option ? <span className={styles.chipTime}>{option.timecode}</span> : null}
                {option.id === selected ? <CheckIcon /> : null}
              </li>
            ))}
          </motion.ul>
        ) : null}
      </AnimatePresence>
    </div>
  )
}
