import type { Metadata } from 'next'
import localFont from 'next/font/local'
import type { ReactNode } from 'react'

import { MotionProvider } from '@/motion/provider'
import '@/styles/tokens.css'
import '@/styles/globals.css'

const inter = localFont({
  src: [{ path: '../src/fonts/inter-variable-latin.woff2', weight: '100 900', style: 'normal' }],
  variable: '--font-inter',
  display: 'swap',
  preload: true,
})

const plexMono = localFont({
  src: '../src/fonts/ibm-plex-mono-400-latin.woff2',
  weight: '400',
  style: 'normal',
  variable: '--font-mono',
  display: 'swap',
  preload: true,
})

export const metadata: Metadata = {
  title: 'FlowForge · Design foundation',
  description: 'D01 semantic tokens, primitives, motion inventory and reduced-motion variants.',
}

export const runtime = 'nodejs'

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={`${inter.variable} ${plexMono.variable}`}>
      <body>
        <a className="skip-link" href="#main">
          Skip to content
        </a>
        <MotionProvider>{children}</MotionProvider>
      </body>
    </html>
  )
}
