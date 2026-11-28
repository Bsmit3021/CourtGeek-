import type { Metadata, Viewport } from 'next'
import { WebAnalytics } from '@/components/analytics/WebAnalytics'
import './globals.css'

// The deployed domain. NEXT_PUBLIC_SITE_URL is not set on the Vercel project,
// so this fallback is what actually ships: the live site serves og:url and
// og:image off this value, and it still named the pre-rename domain, so every
// shared link and preview card pointed at a host CourtGeek no longer uses.
// Setting the variable in Vercel overrides this, exactly as before.
const siteUrl = process.env.NEXT_PUBLIC_SITE_URL || 'https://court-geek.vercel.app'

export const metadata: Metadata = {
  metadataBase: new URL(siteUrl),
  title: {
    default: 'CourtGeek — NBA Research & Predictive Intelligence Dashboard',
    template: '%s · CourtGeek',
  },
  description:
    'NBA research and predictive intelligence: calibrated game and season forecasts scored against the closing line on 14,600 priced games, beside observed player history.',
  manifest: '/manifest.json',
  appleWebApp: { capable: true, statusBarStyle: 'default', title: 'CourtGeek' },
  // Chrome probes /favicon.ico before it reads these tags, so the .ico is
  // generated as well as the SVG — without it every cold load takes a 404.
  icons: {
    icon: [
      { url: '/favicon.svg', type: 'image/svg+xml' },
      { url: '/favicon-32.png', sizes: '32x32', type: 'image/png' },
      { url: '/favicon-16.png', sizes: '16x16', type: 'image/png' },
    ],
    apple: [{ url: '/apple-touch-icon.png', sizes: '180x180', type: 'image/png' }],
    shortcut: '/favicon.ico',
  },
  openGraph: {
    type: 'website',
    siteName: 'CourtGeek',
    title: 'CourtGeek — NBA Research & Predictive Intelligence Dashboard',
    description:
      'NBA research and predictive intelligence: calibrated forecasts scored against the closing line.',
    url: siteUrl,
    images: [{ url: '/brand/og-default.png', width: 1200, height: 630, alt: 'CourtGeek — NBA Research & Predictive Intelligence Dashboard' }],
  },
  twitter: {
    card: 'summary_large_image',
    title: 'CourtGeek — NBA Research & Predictive Intelligence Dashboard',
    description: 'NBA research and predictive intelligence, scored against the closing line.',
    images: ['/brand/og-default.png'],
  },
}

export const viewport: Viewport = {
  width: 'device-width',
  initialScale: 1,
  maximumScale: 5,
  themeColor: '#121214',
}

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html
      lang="en"
      className="dark"
    >
      <head>
        <style>{`:root { --font-sans: ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif; --font-mono-numeric: "SFMono-Regular", Consolas, "Liberation Mono", monospace; --font-display: var(--font-sans); }`}</style>
      </head>
      <body className="min-h-screen bg-[var(--background)] text-[var(--text-primary)] antialiased font-sans">
        <a
          href="#main"
          className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded focus:bg-[var(--card-bg)] focus:px-3 focus:py-2 focus:text-sm focus:font-semibold"
        >
          Skip to main content
        </a>
        {children}
        {/* Vercel Web Analytics: page views, referrers and route popularity.
            Mounted once, here, so every route is counted — except the gated
            Forecast Lab, which the wrapper drops. No custom events. */}
        <WebAnalytics />
      </body>
    </html>
  )
}
