'use client'

import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { useEffect, useRef, useState, type KeyboardEvent } from 'react'

import { SearchIcon } from '../icons'
import { IconButton } from '../icon-button'
import { useMotionReduced } from '../../motion/provider'
import { DESTINATIONS, filterDestinations } from './destinations'
import styles from './shell.module.css'

/**
 * Command list for implemented destinations only.
 *
 * Ctrl/Command+K opens it from anywhere, the input keeps focus, Enter follows
 * the first match, Escape closes and focus returns to the trigger. It is also a
 * normal button, so it is never hover- or shortcut-exclusive.
 */
export function CommandPalette() {
  const reduced = useMotionReduced()
  const router = useRouter()
  const dialogRef = useRef<HTMLDialogElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const closeTimer = useRef<number | null>(null)
  const [open, setOpen] = useState(false)
  const [closing, setClosing] = useState(false)
  const [query, setQuery] = useState('')

  useEffect(() => {
    function onKeyDown(event: globalThis.KeyboardEvent) {
      if (event.key.toLowerCase() !== 'k') return
      if (!event.ctrlKey && !event.metaKey) return
      event.preventDefault()
      setQuery('')
      setOpen(true)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])

  useEffect(() => {
    if (!open) return
    const dialog = dialogRef.current
    if (dialog !== null && !dialog.open) dialog.showModal()
    inputRef.current?.focus()
  }, [open])

  useEffect(() => {
    return () => {
      if (closeTimer.current !== null) window.clearTimeout(closeTimer.current)
    }
  }, [])

  function requestClose(restoreFocus: boolean) {
    if (closing) return
    setClosing(true)
    closeTimer.current = window.setTimeout(
      () => {
        dialogRef.current?.close()
        setOpen(false)
        setClosing(false)
        if (restoreFocus) triggerRef.current?.focus()
        closeTimer.current = null
      },
      reduced ? 0 : 140,
    )
  }

  function go(href: string) {
    requestClose(false)
    router.push(href)
  }

  const results = filterDestinations(query)

  function onInputKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === 'Enter') {
      const first = results[0]
      if (first !== undefined) {
        event.preventDefault()
        go(first.href)
      }
    }
    if (event.key === 'ArrowDown') {
      const panel = dialogRef.current
      const target = panel?.querySelector<HTMLAnchorElement>('[data-result]')
      if (target != null) {
        event.preventDefault()
        target.focus()
      }
    }
  }

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        className={styles.searchTrigger}
        onClick={() => {
          setQuery('')
          setOpen(true)
        }}
        aria-haspopup="dialog"
        aria-label="Search destinations"
        aria-keyshortcuts="Control+K Meta+K"
      >
        <SearchIcon />
        <span className={styles.searchLabel}>Search</span>
        <kbd className={styles.kbd}>Ctrl K</kbd>
      </button>

      {open ? (
        <dialog
          ref={dialogRef}
          className={styles.dialog}
          aria-labelledby="command-title"
          onCancel={(event) => {
            event.preventDefault()
            requestClose(true)
          }}
        >
          <div className={`${styles.dialogPanel} ${closing ? styles.panelExit : styles.panelEnter}`}>
            <h2 id="command-title" className="ff-heading">
              Go to
            </h2>
            <label className="ff-label" htmlFor="command-input">
              Filter destinations
            </label>
            <input
              ref={inputRef}
              id="command-input"
              className={styles.commandInput}
              type="text"
              value={query}
              autoComplete="off"
              onChange={(event) => setQuery(event.target.value)}
              onKeyDown={onInputKeyDown}
            />
            <ul className={styles.results} aria-label="Destinations">
              {results.length === 0 ? (
                <li className={styles.noResults} role="status">
                  No implemented destination matches “{query.trim()}”. Planned sections appear only once
                  their route exists.
                </li>
              ) : (
                results.map((destination, index) => (
                  <li key={destination.href}>
                    <Link
                      href={destination.href}
                      data-result
                      data-autofocus={index === 0 ? 'true' : undefined}
                      className={styles.result}
                      onClick={(event) => {
                        event.preventDefault()
                        go(destination.href)
                      }}
                    >
                      <span className="ff-body">{destination.label}</span>
                      <span className={`ff-label ${styles.resultHint}`}>{destination.description}</span>
                    </Link>
                  </li>
                ))
              )}
            </ul>
            <div className={styles.dialogFooter}>
              <span className={`ff-label ${styles.dialogHint}`}>
                {DESTINATIONS.length} implemented destination{DESTINATIONS.length === 1 ? '' : 's'}
              </span>
              <IconButton label="Close" onClick={() => requestClose(true)}>
                <span aria-hidden="true">Esc</span>
              </IconButton>
            </div>
          </div>
        </dialog>
      ) : null}
    </>
  )
}
