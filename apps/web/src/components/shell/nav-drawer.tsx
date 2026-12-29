'use client'

import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { useEffect, useRef, useState } from 'react'

import { useMotionReduced } from '../../motion/provider'
import { IconButton } from '../icon-button'
import { MenuIcon, XIcon } from '../icons'
import { DESTINATIONS, isCurrent } from './destinations'
import styles from './shell.module.css'

/**
 * Compact-width navigation drawer.
 *
 * The rail collapses below 1024 px; this dialog carries the same implemented
 * destinations plus the honest New workflow state. Opening focuses the first
 * link, Escape closes, and focus always returns to the menu trigger.
 */
export function NavDrawer() {
  const reduced = useMotionReduced()
  const pathname = usePathname()
  const dialogRef = useRef<HTMLDialogElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const closeTimer = useRef<number | null>(null)
  const [open, setOpen] = useState(false)
  const [closing, setClosing] = useState(false)

  useEffect(() => {
    if (!open) return
    const dialog = dialogRef.current
    if (dialog !== null && !dialog.open) dialog.showModal()
    dialog?.querySelector<HTMLAnchorElement>('[data-drawer-link]')?.focus()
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

  return (
    <>
      <IconButton
        ref={triggerRef}
        label="Open navigation"
        className={styles.menuTrigger}
        aria-haspopup="dialog"
        onClick={() => setOpen(true)}
      >
        <MenuIcon />
      </IconButton>

      {open ? (
        <dialog
          ref={dialogRef}
          className={styles.drawerDialog}
          aria-labelledby="drawer-title"
          onCancel={(event) => {
            event.preventDefault()
            requestClose(true)
          }}
        >
          <div className={`${styles.drawerPanel} ${closing ? styles.panelExit : styles.panelEnter}`}>
            <div className={styles.drawerHeader}>
              <h2 id="drawer-title" className="ff-heading">
                Navigation
              </h2>
              <IconButton label="Close navigation" onClick={() => requestClose(true)}>
                <XIcon />
              </IconButton>
            </div>
            <nav aria-label="Primary">
              <ul className={styles.drawerList}>
                {DESTINATIONS.map((destination) => {
                  const current = isCurrent(destination.href, pathname)
                  return (
                    <li key={destination.href}>
                      <Link
                        href={destination.href}
                        data-drawer-link
                        className={styles.drawerLink}
                        aria-current={current ? 'page' : undefined}
                        onClick={() => requestClose(false)}
                      >
                        {destination.label}
                      </Link>
                    </li>
                  )
                })}
              </ul>
            </nav>
            <Link href="/workspace#new-workflow" className={styles.drawerLink} onClick={() => requestClose(false)}>
              New workflow
            </Link>
            <p id="drawer-new-workflow-note" className={`ff-label ${styles.railNote}`}>
              Creates a provisional draft on the workspace page. Nothing runs yet.
            </p>
          </div>
        </dialog>
      ) : null}
    </>
  )
}
