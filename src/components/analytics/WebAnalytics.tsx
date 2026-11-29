'use client'

import { Analytics, type BeforeSendEvent } from '@vercel/analytics/next'

/**
 * Vercel Web Analytics, with the Forecast Lab held back.
 *
 * `@vercel/analytics/next` already carries its own `"use client"`, and
 * `beforeSend` is a function, which a server component cannot hand across the
 * boundary — so the filter lives here rather than inline in the root layout.
 *
 * The player projections are the one non-public thing on the site:
 * src/middleware.ts challenges the request that asks for them and serves an
 * authorised response `noindex, nofollow` and `private, no-store`, because
 * publication rights for those estimates are not cleared. Returning null drops
 * the event in the browser before anything is sent, so that request is never
 * recorded.
 *
 * Two shapes reach it. `/beta-forecast` is where the lab used to live and now
 * redirects, and `?tab=players` is the request that asks for the player tab on
 * `/projections`. `/projections` itself is public — the team projections are
 * what it is for, and every reader sees those — so it is recorded like any
 * other page. A reader who switches tabs in the browser records `/projections`
 * with no query, which says nothing about the research artifact and nothing
 * about them.
 *
 * Nothing else is filtered, and nothing needs to be. Credentials never travel
 * in a URL here — the gate reads an Authorization header — and the only query
 * parameters this site uses are view state (`date`, `team`, `home`, `away`,
 * `compareLeft`, `compareRight`, `scoutSeason`, `scoutWindow`). Those carry no
 * identity and are the reason to have page analytics at all.
 */
const PRIVATE_ROUTE = '/beta-forecast'
const PRIVATE_TAB = 'players'

/** null drops the event; anything else is sent unchanged. Exported for its test. */
export function dropPrivateRoutes(event: BeforeSendEvent): BeforeSendEvent | null {
  // `event.url` is absolute in practice. The base is only a fallback so a
  // relative value could not throw.
  const { pathname, searchParams } = new URL(event.url, 'https://court-geek.vercel.app')
  const isPrivate =
    pathname === PRIVATE_ROUTE ||
    pathname.startsWith(`${PRIVATE_ROUTE}/`) ||
    searchParams.get('tab') === PRIVATE_TAB
  return isPrivate ? null : event
}

export function WebAnalytics() {
  return <Analytics beforeSend={dropPrivateRoutes} />
}
