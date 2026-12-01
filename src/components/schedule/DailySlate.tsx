'use client'

import Link from 'next/link'
import { Suspense, useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { useSearchParams } from 'next/navigation'

import { DateStrip } from './DateStrip'
import { ScoreCard } from './ScoreCard'
import { useLiveScoreboard } from '@/components/live/LiveScores'
import type { SlateGame } from '@/lib/slateGame'
import { easternDay } from '@/lib/courtside'
import { gameStatus, statusBucket, type ScorePhase } from '@/lib/gameStatus'
import { nbaDay } from '@/lib/slate'
import { useNbaDay } from '@/components/today/SlateRollover'
import { dayLabel } from '@/lib/format'
import { cn } from '@/lib/utils'

const control = 'min-h-[44px] min-w-0 rounded-md border border-[var(--border-color)] bg-[var(--input-bg)] px-3 text-xs text-[var(--text-primary)] hover:border-[var(--border-hover)]'
const textLink = 'inline-flex min-h-[44px] items-center text-xs text-[var(--accent-info)] underline underline-offset-4'

export function validSlateDay(value: string | null): value is string {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false
  const date = new Date(`${value}T12:00:00Z`)
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value
}

/**
 * The day to open with no `?date=`: the reader's current NBA day (1:00 AM ET
 * switch), or the next published game day after it. Falls back to the
 * build's choice when the file holds nothing that late, so a page built
 * before 1 AM still opens on today once the reader's clock has moved on.
 */
export function defaultSlateDay(games: ReadonlyArray<{ date_utc: string }>, now: Date, fallback: string): string {
  const today = nbaDay(now)
  const days = Array.from(new Set(games.map(game => easternDay(game.date_utc)))).sort()
  return days.find(day => day >= today) ?? fallback
}

type StatusFilter = 'all' | ScorePhase

const FILTERS: Array<{ value: StatusFilter; label: string }> = [
  { value: 'all', label: 'All Games' }, { value: 'live', label: 'Live' },
  { value: 'upcoming', label: 'Upcoming' }, { value: 'final', label: 'Final' },
]
/** Order under All Games; a game whose state is unknown (null) comes last. */
const ORDER: Array<ScorePhase | null> = ['live', 'upcoming', 'final', null]

const statusFilter = (value: string | null): StatusFilter =>
  FILTERS.find(filter => filter.value === value)?.value ?? 'all'

/** The current time, read after mount and each minute. */
function useNow(): number | null {
  const [now, setNow] = useState<number | null>(null)
  useEffect(() => {
    setNow(Date.now())
    const timer = setInterval(() => setNow(Date.now()), 60_000)
    return () => clearInterval(timer)
  }, [])
  return now
}

/** Observe Next Link query changes without suspending the server-rendered slate. */
function SlateUrlSync({ restore }: { restore: () => void }) {
  const query = useSearchParams().toString()
  useEffect(() => restore(), [query, restore])
  return null
}

/**
 * One published day's games, with a shareable date, status and team, and real
 * history entries. `/games` shows every filter; Today (`compact`) shows the
 * date strip and the cards.
 */
export function DailySlate({ games, initialDay, compact = false, through, aside, asideLabel = 'League standings', dayAsides, below }: {
  games: SlateGame[]
  initialDay: string
  compact?: boolean
  /** The last day bundled into this page, when it carries part of the schedule. */
  through?: string
  /** Beside the games from `lg`, and directly below them on narrower screens. */
  aside?: ReactNode
  asideLabel?: string
  /** An aside that belongs to one day, shown only with that day. */
  dayAsides?: Record<string, ReactNode>
  /** Under the games, in their column. Given the selected day, or null until the reader's day is known. */
  below?: (day: string | null) => ReactNode
}) {
  const [selection, setSelection] = useState({ day: initialDay, team: '', status: 'all' as StatusFilter })
  const [ready, setReady] = useState(false)
  const teams = useMemo(() => [...new Map(games.flatMap(game => [game.home, game.away])
    .map(side => [side.abbreviation, side])).values()].sort((a, b) => a.name.localeCompare(b.name)), [games])

  const restore = useCallback(() => {
    const params = new URLSearchParams(window.location.search)
    const day = params.get('date')
    const team = params.get('team') ?? ''
    setSelection({ day: validSlateDay(day) ? day : defaultSlateDay(games, new Date(), initialDay),
      team: !compact && teams.some(side => side.abbreviation === team) ? team : '',
      status: compact ? 'all' : statusFilter(params.get('status')) })
    setReady(true)
  }, [games, initialDay, teams, compact])

  // A page with no chosen date follows the reader's NBA day, so an open tab
  // moves to the new day's games at 1:00 AM ET exactly. A chosen ?date stays.
  const readerDay = useNbaDay()
  useEffect(() => {
    if (readerDay && !new URLSearchParams(window.location.search).get('date')) restore()
  }, [readerDay, restore])

  useEffect(() => {
    restore()
    window.addEventListener('popstate', restore)
    return () => window.removeEventListener('popstate', restore)
  }, [restore])

  const select = (change: Partial<typeof selection>) => {
    const chosen = { ...selection, ...change }
    const url = new URL(window.location.href)
    url.searchParams.set('date', chosen.day)
    if (chosen.team) url.searchParams.set('team', chosen.team)
    else url.searchParams.delete('team')
    if (chosen.status !== 'all') url.searchParams.set('status', chosen.status)
    else url.searchParams.delete('status')
    window.history.pushState(null, '', url)
    setSelection(chosen)
  }
  const byDay = useMemo(() => {
    const groups = new Map<string, SlateGame[]>()
    for (const game of games) {
      if (selection.team && ![game.home.abbreviation, game.away.abbreviation].includes(selection.team)) continue
      const day = easternDay(game.date_utc)
      groups.set(day, [...(groups.get(day) ?? []), game])
    }
    return groups
  }, [games, selection.team])
  const dates = [...byDay.keys()].sort()
  const previous = dates.filter(day => day < selection.day).at(-1)
  const next = dates.find(day => day > selection.day)
  const slate = [...(byDay.get(selection.day) ?? [])].sort((a, b) => a.date_utc.localeCompare(b.date_utc))

  // The ESPN scoreboard overlay; it polls only near tip-off.
  const { scores: live, status: read } = useLiveScoreboard(slate.map((game) => ({ id: game.game_id, dateUtc: game.date_utc })))
  const now = useNow()
  const cards = slate.map(game => {
    const status = gameStatus(live[game.game_id], game.date_utc, now, read)
    return { game, status, bucket: statusBucket(status) }
  })
  const countOf = (filter: StatusFilter) =>
    filter === 'all' ? cards.length : cards.filter(card => card.bucket === filter).length
  const shown = selection.status === 'all' ? cards : cards.filter(card => card.bucket === selection.status)

  const unbundled = !!through && selection.day > through
  const behind = !!readerDay && !games.some(game => easternDay(game.date_utc) >= readerDay)
  // Another day's extras are never shown, and a passed day's are withdrawn.
  const passed = !!readerDay && selection.day < readerDay
  const dayAside = aside ?? (passed ? undefined : dayAsides?.[selection.day])
  // The reader's own day has games but this build carries nothing for it yet.
  const asidePending = !!dayAsides && !dayAside && !!readerDay && selection.day === readerDay && slate.length > 0
  const side = dayAside ?? (asidePending ? (
    <div role="status" className="card p-4">
      <h2 className="text-sm">{asideLabel} for this date aren&apos;t published yet</h2>
      <button type="button" onClick={() => window.location.reload()} className={textLink}>Check again</button>
    </div>
  ) : undefined)

  return (
    <div className={cn('grid min-w-0 grid-cols-1 gap-4',
      !!side && 'lg:items-start',
      // The second row absorbs a tall aside, so what follows the games stays directly under them.
      !!side && !!below && 'lg:grid-rows-[auto_1fr]',
      !!side && (compact ? 'lg:grid-cols-[minmax(0,1fr)_280px] xl:grid-cols-[minmax(0,1fr)_360px]'
        : 'lg:grid-cols-[minmax(0,1fr)_280px] xl:grid-cols-[minmax(0,1fr)_310px]'))}>
      <section aria-label="Daily slate" data-ready={ready} className="min-w-0">
        <Suspense fallback={null}><SlateUrlSync restore={restore} /></Suspense>
        <DateStrip day={selection.day} today={readerDay} previous={previous} next={next}
          count={day => byDay.get(day)?.length ?? 0} onSelect={day => select({ day })} />

        {compact ? null : (
          <div className="mt-3 flex flex-col gap-2">
            <div role="group" aria-label="Game status" className="grid grid-cols-4 gap-1 sm:flex">
              {FILTERS.map(filter => (
                <button key={filter.value} type="button" aria-pressed={selection.status === filter.value}
                  onClick={() => select({ status: filter.value })}
                  className={cn('flex min-h-[44px] min-w-0 flex-col items-center justify-center rounded-md border px-1 text-[11px] leading-tight sm:flex-row sm:gap-1.5 sm:px-3 sm:text-xs',
                    selection.status === filter.value ? 'is-selected' : 'border-[var(--border-color)] text-[var(--text-secondary)] hover:border-[var(--border-hover)]')}>
                  <span className="whitespace-nowrap">{filter.label}</span>
                  <span className="numeric text-[10px]">{countOf(filter.value)}</span>
                </button>
              ))}
            </div>
            <div className="flex flex-wrap gap-2">
              <input type="date" aria-label="Game date" value={selection.day} className={`${control} flex-1 basis-[9.5rem] sm:max-w-[12rem]`}
                onChange={event => { if (validSlateDay(event.target.value)) select({ day: event.target.value }) }} />
              <select aria-label="Filter by franchise" value={selection.team} className={`${control} flex-1 basis-[9.5rem] sm:max-w-[16rem]`}
                onChange={event => select({ team: event.target.value })}>
                <option value="">All teams</option>
                {teams.map(team => <option key={team.abbreviation} value={team.abbreviation}>{team.name}</option>)}
              </select>
              <button type="button" className={control} onClick={() => select({ day: nbaDay(new Date()) })}>Today</button>
            </div>
          </div>
        )}

        <div className="mb-2 mt-3 flex min-h-[44px] flex-wrap items-center justify-between gap-x-3">
          <div className="flex flex-wrap items-baseline gap-x-3" aria-live="polite" aria-atomic="true">
            <h2 className="text-base">{dayLabel(selection.day)}</h2>
            <p className="font-numeric text-xs text-[var(--text-secondary)]">{slate.length} published {slate.length === 1 ? 'game' : 'games'}{selection.team ? ` · ${selection.team}` : ''}</p>
          </div>
          {compact ? (
            <Link href={`/games?date=${selection.day}`} prefetch={false} className={textLink}>Filters and full schedule →</Link>
          ) : null}
        </div>
        {behind ? (
          <p role="status" className="card mb-3 p-3 text-xs text-[var(--text-secondary)]">
            Today&apos;s schedule isn&apos;t published yet. The dates here are from an earlier publication.
          </p>
        ) : null}
        {slate.length > 0 && selection.day === readerDay && read !== 'ok' ? (
          <p role="status" data-scoreboard={read} className="mb-2 text-xs text-[var(--text-secondary)]">
            {read === 'loading' ? 'Checking live scores…' : 'Live scores are unavailable right now. Times shown are the published schedule.'}
          </p>
        ) : null}

        {shown.length ? <div data-game-grid className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,225px),1fr))] gap-2.5">
          {/* One grid, ordered by state; every card names its own. */}
          {ORDER.flatMap(bucket => shown.filter(card => card.bucket === bucket)).map(({ game, status }) =>
            <ScoreCard key={game.game_id} game={game} live={live[game.game_id]} status={status} />)}
        </div> : slate.length ? <div className="card p-4">
          <h3 className="text-sm">No {selection.status} games in this view</h3>
          <p className="mt-1 text-xs text-[var(--text-secondary)]">
            {selection.status === 'upcoming'
              ? 'Every game on this date has started or its state is unknown.'
              : 'Live and final states come from ESPN’s current scoreboard, so other dates show their schedule only.'}
          </p>
          <button type="button" className={`${control} mt-3`} onClick={() => select({ status: 'all' })}>Show all games</button>
        </div> : <div className="card p-4">
          <h3 className="text-sm">{unbundled ? 'This date is on the Games page' : 'No published games in this view'}</h3>
          <p className="mt-1 text-xs text-[var(--text-secondary)]">
            {unbundled
              ? 'Today carries the next two weeks of the schedule.'
              : `This snapshot has no ${selection.team ? `${selection.team} ` : ''}fixtures for this date.`}
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            {unbundled ? <Link href={`/games?date=${selection.day}`} prefetch={false} className={textLink}>Open this date in Games →</Link> : null}
            {next && <button type="button" className={control} onClick={() => select({ day: next })}>Go to next published slate →</button>}
            {selection.team && <button type="button" className={control} onClick={() => select({ team: '' })}>Show all teams</button>}
          </div>
        </div>}
        <p className="mt-3 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
          {compact
            ? 'Win chances are pre-game. Scores are from ESPN and do not confirm player availability.'
            : <>Win chances are published pre-game probabilities. Live and final scores come from ESPN&apos;s current scoreboard and do not imply confirmed player availability.</>}
        </p>
      </section>

      {side ? <aside aria-label={asideLabel} className={cn('min-w-0 lg:col-start-2 lg:row-start-1', !!below && 'lg:row-span-2')}>{side}</aside> : null}
      {below ? <div className="min-w-0 lg:col-start-1">{below(ready ? selection.day : null)}</div> : null}
    </div>
  )
}
