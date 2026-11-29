'use client'

import { Analytics } from '@vercel/analytics/next'

/**
 * Vercel Web Analytics.
 *
 * There is no route to hold back any more. `/beta-forecast` used to be the one non-public page on
 * the site, and its `beforeSend` filter went with the gate when the player-stat estimates were
 * published on `/forecast`; the old route is a redirect, so a visit to it is recorded as the
 * public page it lands on.
 *
 * Nothing needs filtering. Credentials never travel in a URL here, and the only query parameters
 * this site uses are view state (`date`, `team`, `home`, `away`, `compareLeft`, `compareRight`,
 * `scoutSeason`, `scoutWindow`). Those carry no identity and are the reason to have page analytics
 * at all.
 */
export function WebAnalytics() {
  return <Analytics />
}
