import { easternDay } from './courtside'

/**
 * The NBA day starts at 1:00 AM America/New_York. Between midnight and 1 AM
 * the previous evening's slate is still the current one (late tips and
 * overtime finish then); from 1 AM the new Eastern date's slate takes over.
 *
 * Subtracting one real hour before converting to Eastern time is DST-safe:
 * on the spring-forward night 1:00 EST is followed by 3:00 EDT and the switch
 * happens at 1:00 EST; on the fall-back night the switch happens at the
 * first 1:00 EDT and the repeated hour stays on the new day.
 */
export const NBA_DAY_STARTS_AT_HOUR = 1

export function nbaDay(now: Date): string {
  return easternDay(new Date(now.getTime() - NBA_DAY_STARTS_AT_HOUR * 3_600_000).toISOString())
}

/**
 * The slate Today and Games show: the first published day on or after the
 * current NBA day. Both pages are prebuilt, so "now" is the build: the 1:00
 * AM ET slate-refresh run commits the new day and its push rebuilds them.
 * A past day's slate is never chosen just because it is still in the file;
 * on a day without games the next published game day is shown.
 */
export function selectSlateIndex(days: ReadonlyArray<readonly [string, unknown]>, now: Date): number {
  const today = nbaDay(now)
  return days.findIndex(([day]) => day >= today)
}
