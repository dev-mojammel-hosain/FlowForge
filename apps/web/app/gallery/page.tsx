import { notFound } from 'next/navigation'

import { Gallery } from './gallery'

export const runtime = 'nodejs'

/**
 * Development-only gallery. A production build answers 404 so no product or
 * internal surface ships from the foundation batch.
 */
export default function GalleryPage() {
  if (process.env.NODE_ENV === 'production') notFound()
  return <Gallery />
}
