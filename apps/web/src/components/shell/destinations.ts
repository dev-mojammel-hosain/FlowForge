/**
 * Destinations this build actually renders.
 *
 * The drawn navigation shows future sections; a destination is only listed here
 * once its route exists, so no link leads to an unfinished screen. Filtering is
 * a plain substring match, which is enough for a command list of implemented
 * routes and cannot accidentally match a hidden or planned section.
 */

export interface Destination {
  readonly href: string
  readonly label: string
  readonly description: string
}

export const DESTINATIONS: readonly Destination[] = [
  {
    href: '/workspace',
    label: 'Workspace',
    description: 'Overview, recent work and the workflows list',
  },
  {
    href: '/workspace/import',
    label: 'Import',
    description: 'Choose a recording and preview it on this device',
  },
]

export function filterDestinations(query: string): readonly Destination[] {
  const needle = query.trim().toLowerCase()
  if (needle === '') return DESTINATIONS
  return DESTINATIONS.filter(
    (destination) =>
      destination.label.toLowerCase().includes(needle) ||
      destination.description.toLowerCase().includes(needle),
  )
}

export function isCurrent(href: string, pathname: string | null): boolean {
  if (pathname === null) return false
  return pathname === href || pathname.startsWith(`${href}/`)
}
