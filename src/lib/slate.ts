import { easternDay } from './courtside'

/**
 * The slate Today shows: the first published day on or after the US Eastern
 * calendar date at render time. Today is prebuilt, so "render time" is the
 * build — the daily workflow's 04:30 ET run — and a past day's slate is never
 * chosen just because it is still in the forecast file.
 */
export function selectSlateIndex(days: ReadonlyArray<readonly [string, unknown]>, now: Date): number {
  const today = easternDay(now.toISOString())
  return days.findIndex(([day]) => day >= today)
}
