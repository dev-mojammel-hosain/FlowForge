'use client'

import Link from 'next/link'
import { usePathname } from 'next/navigation'
import type { ReactNode } from 'react'

import { signOutAction } from '../../../app/(app)/actions'
import { Button } from '../button'
import { FlowIcon, SignOutIcon } from '../icons'
import { CommandPalette } from './command-palette'
import { DESTINATIONS, isCurrent } from './destinations'
import { NavDrawer } from './nav-drawer'
import { announceSignOut } from './session-channel'
import { WorkspaceStatus } from './workspace-status'
import styles from './shell.module.css'

export interface ShellWorkspace {
  readonly state: 'ready' | 'empty' | 'unavailable' | 'denied'
  readonly name: string | null
  readonly role: string | null
}

function roleLabel(role: string | null): string {
  if (role === null) return 'No active membership'
  return `${role.charAt(0).toUpperCase()}${role.slice(1)}`
}

/**
 * D03 workspace shell.
 *
 * The rail lists only destinations that exist in this build, the breadcrumb uses
 * the real workspace name from the authorized read, and the New workflow action
 * is visibly disabled with its reason rather than pretending to work. Status,
 * session and reconnect handling live in small islands.
 */
export function AppShell({ workspace, children }: { workspace: ShellWorkspace; children: ReactNode }) {
  const pathname = usePathname()

  return (
    <div className={styles.shell} data-testid="app-shell">
      <header className={styles.header}>
        <div className={styles.brandGroup}>
          <Link href="/workspace" className={styles.brand} aria-label="FlowForge workspace home">
            <FlowIcon />
            <span className={styles.brandName}>FlowForge</span>
          </Link>
          <nav aria-label="Breadcrumb">
            <ol className={styles.breadcrumbs}>
              <li className={styles.crumbParent}>{workspace.name ?? 'No workspace'}</li>
              <li aria-current="page" className={styles.crumbCurrent}>
                Workspace
              </li>
            </ol>
          </nav>
        </div>
        <div className={styles.headerActions}>
          <span className={`ff-label ${styles.mode}`}>
            <span className={styles.modeDot} aria-hidden="true" />
            Local · P0
          </span>
          <CommandPalette />
          <form
            action={signOutAction}
            className={styles.signOutForm}
            onSubmit={() => announceSignOut()}
          >
            <Button type="submit" variant="secondary" className={styles.signOutButton}>
              <SignOutIcon />
              <span className={styles.signOutLabel}>Sign out</span>
            </Button>
          </form>
          <NavDrawer />
        </div>
      </header>

      <div className={styles.body}>
        <aside className={styles.rail} aria-label="Workspace navigation">
          <div className={styles.railSection}>
            <p className={`ff-label ${styles.railLabel}`}>WORKSPACE</p>
            <nav aria-label="Primary">
              <ul className={styles.railList}>
                {DESTINATIONS.map((destination) => {
                  const current = isCurrent(destination.href, pathname)
                  return (
                    <li key={destination.href}>
                      <Link
                        href={destination.href}
                        className={styles.railLink}
                        aria-current={current ? 'page' : undefined}
                      >
                        {destination.label}
                      </Link>
                    </li>
                  )
                })}
              </ul>
            </nav>
          </div>

          <div className={styles.railSection}>
            <Link href="/workspace#new-workflow" className={styles.newWorkflow}>
              New workflow
            </Link>
            <p id="rail-new-workflow-note" className={`ff-label ${styles.railNote}`}>
              Creates a provisional draft on the workspace page. Nothing runs yet.
            </p>
          </div>

          <div className={styles.railFooter}>
            <p className={`ff-label ${styles.railWorkspace}`}>{workspace.name ?? 'Workspace unavailable'}</p>
            <p className={`ff-label ff-secondary`}>{roleLabel(workspace.role)}</p>
          </div>
        </aside>

        <div className={styles.workspaceArea}>
          <WorkspaceStatus initialState={workspace.state} />
          <main id="main" className={styles.main}>
            {children}
          </main>
        </div>
      </div>
    </div>
  )
}
