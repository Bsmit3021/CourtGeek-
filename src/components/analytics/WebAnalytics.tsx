'use client'

import { Analytics, type BeforeSendEvent } from '@vercel/analytics/next'

/**
 * Vercel Web Analytics, with the Forecast Lab held back.
 *
 * `@vercel/analytics/next` already carries its own `"use client"`, and
 * `beforeSend` is a function, which a server component cannot hand across the
 * boundary — so the filter lives here rather than inline in the root layout.
 *
 * `/beta-forecast` is the one non-public route on the site: src/middleware.ts
 * gates it behind HTTP Basic and serves it `noindex, nofollow` and
 * `private, no-store`, because publication rights for those estimates are not
 * cleared. Returning null drops the event in the browser before anything is
 * sent, so an authorised reader's visit is never recorded and the route never
 * appears in the dashboard.
 *
 * Nothing else is filtered, and nothing needs to be. Credentials never travel
 * in a URL here — the gate reads an Authorization header — and the only query
 * parameters this site uses are view state (`date`, `team`, `home`, `away`,
 * `compareLeft`, `compareRight`, `scoutSeason`, `scoutWindow`). Those carry no
 * identity and are the reason to have page analytics at all.
 */
const PRIVATE_ROUTE = '/beta-forecast'

/** null drops the event; anything else is sent unchanged. Exported for its test. */
export function dropPrivateRoutes(event: BeforeSendEvent): BeforeSendEvent | null {
  // `event.url` is absolute in practice. The base is only a fallback so a
  // relative value could not throw; either way just the path is read, so a
  // query string never affects the match.
  const { pathname } = new URL(event.url, 'https://court-geek.vercel.app')
  const isPrivate = pathname === PRIVATE_ROUTE || pathname.startsWith(`${PRIVATE_ROUTE}/`)
  return isPrivate ? null : event
}

export function WebAnalytics() {
  return <Analytics beforeSend={dropPrivateRoutes} />
}
