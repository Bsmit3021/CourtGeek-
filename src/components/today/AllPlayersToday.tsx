'use client'

import Link from 'next/link'
import { useEffect, useMemo, useState } from 'react'

import { PlayerHeadshot } from '@/components/players/PlayerHeadshot'
import { SidewaysScroll } from '@/components/primitives/SidewaysScroll'
import type { AllPlayersToday as Data, GameLines, SlatePlayer } from '@/lib/allPlayersToday'
import { getEspnInjuries, type InjuryEntry } from '@/lib/espn'
import { moneyline } from '@/lib/format'
import { isOnSlate, sortPlayers, type DirectoryPlayer, type OffSlatePlayer, type PlayerForm, type Sort, type SortKey } from '@/lib/playerDirectory'
import { PROPS, type PropKey } from '@/lib/propObservation'
import { cn } from '@/lib/utils'

const STALE_AFTER_MS = 3 * 3_600_000
const PAGE = 40
const control = 'min-h-[44px] w-full min-w-0 rounded-md border border-[var(--border-color)] bg-[var(--input-bg)] px-3 text-xs text-[var(--text-primary)] hover:border-[var(--border-hover)]'
const clock = (iso: string) => new Date(iso).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit', timeZone: 'America/New_York' }) + ' ET'
const NO_LINES: Record<Exclude<GameLines, 'published'>, string> = {
  not_posted: 'Sportsbooks have not posted lines for this game yet',
  tipped_before_fetch: 'Lines were not captured before tip-off',
  no_file: 'No sportsbook lines are published for this slate',
}
const time = (iso: string) => new Date(iso).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: 'America/New_York' }) + ' ET'
const POSITION: Record<string, string> = { G: 'Guards', F: 'Forwards', C: 'Centers' }

const SORTS: Array<{ key: SortKey; label: string }> = [
  { key: 'role', label: 'Recent role' }, { key: 'pts', label: 'Points' }, { key: 'reb', label: 'Rebounds' },
  { key: 'ast', label: 'Assists' }, { key: 'min', label: 'Minutes' }, { key: 'games', label: 'Games' }, { key: 'name', label: 'Name' },
]
/** Numbers open highest first; a name opens A to Z. */
const natural = (key: SortKey): Sort => ({ key, descending: key !== 'name' && key !== 'role' })

type Availability = { status: 'loading' } | { status: 'unavailable' } | { status: 'available'; byTeam: Map<string, Map<string, InjuryEntry>>; fetchedAt: string }

type Scope = 'all' | 'slate'

/**
 * The player directory: the published player catalog, or just the displayed
 * slate, as one compact table of per-game averages over up to twenty
 * appearances. Slate players also carry the sportsbook line actually published
 * for one statistic. Line counts are past games, not probabilities; a missing
 * line or average stays missing.
 */
export function AllPlayersToday({ data, teamNames, forms, windowMax = 20, offSlate = [], roleRank, allTeamNames = teamNames }: {
  data: Data
  /** The slate's teams; the injury report is read for these only. */
  teamNames: Record<string, string>
  forms: Record<string, PlayerForm>
  /** The most games per player the history publication carries. */
  windowMax?: number
  /** Catalog players not on the slate. Without them there is only the slate. */
  offSlate?: OffSlatePlayer[]
  /** Recent-role position of every player, for ordering the merged list. */
  roleRank?: Record<string, number>
  /** Names for every team the filter may offer. */
  allTeamNames?: Record<string, string>
}) {
  const beyond = offSlate.length > 0
  // With no games there is no matchup to filter by and no line to show.
  const hasSlate = data.games.length > 0
  const [scopeChoice, setScope] = useState<Scope>(beyond ? 'all' : 'slate')
  const scope: Scope = beyond ? (data.players.length ? scopeChoice : 'all') : 'slate'
  const [query, setQuery] = useState('')
  const [game, setGame] = useState('')
  const [team, setTeam] = useState('')
  const [position, setPosition] = useState('')
  const [stat, setStat] = useState<PropKey>('pts')
  const [withLine, setWithLine] = useState(false)
  const [sort, setSort] = useState<Sort>(natural('role'))
  const [shown, setShown] = useState(PAGE)
  const [now, setNow] = useState<number | null>(null)
  const [availability, setAvailability] = useState<Availability>({ status: 'loading' })

  useEffect(() => setNow(Date.now()), [])
  // One request for the whole slate, made only when there are players to label.
  useEffect(() => {
    if (!data.players.length) return
    let live = true
    const names = Object.values(teamNames)
    getEspnInjuries(names).then((report) => {
      if (!live) return
      if (report.status !== 'available') return setAvailability({ status: 'unavailable' })
      const abbrByName = new Map(Object.entries(teamNames).map(([abbr, name]) => [name.toLowerCase(), abbr]))
      const byTeam = new Map(report.teams.map((t) => [abbrByName.get(t.displayName.toLowerCase()) ?? t.displayName,
        new Map(t.entries.map((e) => [e.player.toLowerCase(), e]))]))
      setAvailability({ status: 'available', byTeam, fetchedAt: new Date().toISOString() })
    }).catch(() => live && setAvailability({ status: 'unavailable' }))
    return () => { live = false }
  }, [data.players.length, teamNames])

  const pool = useMemo<DirectoryPlayer[]>(() => (scope === 'all' ? [...data.players, ...offSlate] : data.players), [scope, data.players, offSlate])
  const teams = useMemo(() => Array.from(new Set(pool.flatMap((p) => p.team ? [p.team] : []))).sort(), [pool])
  const positions = useMemo(() => Array.from(new Set(pool.flatMap((p) => p.position ? [p.position] : []))).sort(), [pool])
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    // A game or a posted line belongs to the slate, so either narrows to it.
    return sortPlayers(pool.filter((p) => (!q || p.name.toLowerCase().includes(q))
      && (!game || (isOnSlate(p) && p.gameId === game)) && (!team || p.team === team) && (!position || p.position === position)
      && (!withLine || (isOnSlate(p) && p.markets[stat].line !== null))), forms, sort, scope === 'all' ? roleRank : undefined)
  }, [pool, scope, roleRank, forms, query, game, team, position, stat, withLine, sort])
  useEffect(() => setShown(PAGE), [scope, query, game, team, position, stat, withLine, sort])

  const stale = now !== null && !!data.oddsGeneratedAt && now - Date.parse(data.oddsGeneratedAt) > STALE_AFTER_MS
  const label = PROPS.find((p) => p.key === stat)!.label
  const gameLines = useMemo(() => new Map(data.games.map((g) => [g.gameId, g.lines])), [data.games])
  const period = Math.min(windowMax, 20)
  const filtering = !!(query || game || team || position || withLine)

  // Named apart from the line-statistic buttons that share the same short text.
  const header = (key: SortKey, text: string, spoken: string, className: string) => {
    const active = sort.key === key
    return (
      <th scope="col" className={cn('px-0.5 text-right sm:px-1.5', className)}
        aria-sort={active ? (sort.descending ? 'descending' : 'ascending') : 'none'}>
        <button type="button" aria-label={`${text}: sort by ${spoken}`} onClick={() => setSort(active ? { key, descending: !sort.descending } : natural(key))}
          className={cn('inline-flex min-h-[36px] w-full items-center justify-end gap-0.5 font-numeric uppercase',
            active ? 'text-[var(--selected-text)]' : 'hover:text-[var(--text-primary)]')}>
          {text}<span aria-hidden="true" className="w-2 text-[9px]">{active ? (sort.descending ? '↓' : '↑') : ''}</span>
        </button>
      </th>
    )
  }

  return (
    <section id="all-players" aria-labelledby="all-players-title" className="min-w-0 scroll-mt-20">
      <div className="mb-2 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <h2 id="all-players-title" className="text-sm">Directory</h2>
        <p className="font-numeric text-[10px] text-[var(--text-tertiary)]" data-all-players-stamp>
          {hasSlate ? data.oddsGeneratedAt
            ? <span className={stale ? 'text-[var(--accent-warn)]' : undefined}>{stale ? 'Stale · ' : ''}Lines {time(data.oddsGeneratedAt)}</span>
            : 'No lines published for this slate' : null}
          {data.historyGeneratedAt ? <>{hasSlate ? ' · ' : ''}Player stats updated {time(data.historyGeneratedAt)}</> : null}
        </p>
      </div>

      {beyond && data.players.length ? (
        <div role="group" aria-label="Players shown" className="mb-2 flex gap-1">
          {([['all', `All players (${data.players.length + offSlate.length})`], ['slate', `On this slate (${data.players.length})`]] as const).map(([value, text]) => (
            <button key={value} type="button" aria-pressed={scope === value}
              onClick={() => { setScope(value); setTeam(''); setPosition(''); if (value === 'all') { setGame(''); setWithLine(false) } }}
              className={cn('min-h-[44px] rounded-md border px-3 text-xs',
                scope === value ? 'is-selected' : 'border-[var(--border-color)] text-[var(--text-secondary)] hover:border-[var(--border-hover)]')}>{text}</button>
          ))}
        </div>
      ) : null}

      {pool.length ? <>
        <div className={cn('grid grid-cols-2 gap-2', hasSlate
          ? 'md:grid-cols-[minmax(160px,1.4fr)_repeat(4,minmax(0,1fr))]' : 'md:grid-cols-[minmax(160px,1.4fr)_repeat(3,minmax(0,1fr))]')}>
          <label className="col-span-2 min-w-0 md:col-span-1">
            <span className="sr-only">Search players</span>
            <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search players" className={control} />
          </label>
          {hasSlate ? <label className="min-w-0"><span className="sr-only">Game</span>
            <select value={game} onChange={(e) => { setGame(e.target.value); setTeam('') }} className={control}>
              <option value="">All games</option>
              {data.games.map((g) => <option key={g.gameId} value={g.gameId}>{g.away} @ {g.home}</option>)}
            </select>
          </label> : null}
          <label className="min-w-0"><span className="sr-only">Team</span>
            <select value={team} onChange={(e) => setTeam(e.target.value)} className={control}>
              <option value="">All teams</option>
              {teams.filter((t) => !game || data.games.some((g) => g.gameId === game && (g.home === t || g.away === t)))
                .map((t) => <option key={t} value={t}>{allTeamNames[t] ?? t}</option>)}
            </select>
          </label>
          <label className="min-w-0"><span className="sr-only">Position</span>
            <select value={position} onChange={(e) => setPosition(e.target.value)} className={control}>
              <option value="">All positions</option>
              {positions.map((p) => <option key={p} value={p}>{POSITION[p] ?? p}</option>)}
            </select>
          </label>
          <label className="min-w-0"><span className="sr-only">Sort by</span>
            <select value={sort.key} onChange={(e) => setSort(natural(e.target.value as SortKey))} className={control}>
              {SORTS.map((option) => <option key={option.key} value={option.key}>Sort: {option.label}</option>)}
            </select>
          </label>
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-2">
          {hasSlate ? <>
            <div role="group" aria-label="Line statistic" className="flex flex-wrap gap-1">
              {PROPS.map((p) => <button key={p.key} type="button" aria-pressed={stat === p.key} onClick={() => setStat(p.key)}
                className={cn('min-h-[44px] min-w-[52px] rounded-md border px-3 font-numeric text-xs',
                  stat === p.key ? 'is-selected' : 'border-[var(--border-color)] text-[var(--text-secondary)] hover:border-[var(--border-hover)]')}>{p.label}</button>)}
            </div>
            <label className="inline-flex min-h-[44px] items-center gap-2 text-xs text-[var(--text-secondary)]">
              <input type="checkbox" checked={withLine} onChange={(e) => setWithLine(e.target.checked)} /> With a {label} line
            </label>
          </> : null}
          <span className="ml-auto font-numeric text-[11px] text-[var(--text-tertiary)]" role="status">{filtered.length} {filtered.length === 1 ? 'player' : 'players'}</span>
        </div>

        <p data-averaging-period className="mb-2 mt-1 text-xs leading-relaxed text-[var(--text-secondary)]">
          Averages per game over each player&apos;s last {period} completed appearances this season, or all of them where there are fewer. GP is the number averaged.
        </p>

        {filtered.length ? (
          <SidewaysScroll label="Player averages table" className="card">
            <table data-player-table className="min-w-[17rem] table-fixed sm:min-w-[28rem] lg:min-w-[38rem] xl:min-w-[44rem]">
              <caption className="sr-only">{scope === 'all' ? 'All published players' : 'Players on this slate'} with per-game averages over up to {period} appearances</caption>
              <thead>
                <tr>
                  <th scope="col" className="px-2" aria-sort={sort.key === 'name' ? (sort.descending ? 'descending' : 'ascending') : 'none'}>
                    <button type="button" aria-label="Player: sort by name" onClick={() => setSort(sort.key === 'name' ? { key: 'name', descending: !sort.descending } : natural('name'))}
                      className="inline-flex min-h-[36px] items-center uppercase hover:text-[var(--text-primary)]">
                      Player{sort.key === 'name' ? <span aria-hidden="true" className="ml-0.5">{sort.descending ? '↓' : '↑'}</span> : null}
                    </button>
                  </th>
                  {header('games', 'GP', 'games played', 'hidden w-14 sm:table-cell')}
                  {header('min', 'MIN', 'minutes', 'hidden w-16 sm:table-cell')}
                  {header('pts', 'PTS', 'points', 'w-12 sm:w-16')}
                  {header('reb', 'REB', 'rebounds', 'w-12 sm:w-16')}
                  {header('ast', 'AST', 'assists', 'w-12 sm:w-16')}
                  {hasSlate ? <th scope="col" className="hidden w-44 px-2 text-right lg:table-cell xl:w-72">{label} line</th> : null}
                </tr>
              </thead>
              <tbody>
                {filtered.slice(0, shown).map((p) => (
                  <Row key={p.athleteId} player={p} form={forms[p.athleteId]} stat={stat} availability={availability} hasSlate={hasSlate}
                    lines={isOnSlate(p) ? gameLines.get(p.gameId) ?? 'not_posted' : 'not_posted'} />
                ))}
              </tbody>
            </table>
          </SidewaysScroll>
        ) : (
          <div className="card p-4">
            <p role="status" className="text-sm text-[var(--text-secondary)]">No players match these filters.</p>
            {filtering ? (
              <button type="button" className="mt-2 min-h-[44px] text-xs text-[var(--accent-info)] underline underline-offset-4"
                onClick={() => { setQuery(''); setGame(''); setTeam(''); setPosition(''); setWithLine(false) }}>Clear filters</button>
            ) : null}
          </div>
        )}
        {filtered.length > shown ? (
          <button type="button" onClick={() => setShown((n) => n + PAGE)} className={`${control} mt-3`}>
            Show more ({filtered.length - shown} left)
          </button>
        ) : null}

        <details className="mt-2 text-xs text-[var(--text-secondary)]">
          <summary className="min-h-[44px] cursor-pointer py-3">About these numbers</summary>
          <p className="max-w-2xl pb-2 leading-relaxed">
            Averages leave out any game that published no value for that statistic. &ldquo;Recent role&rdquo; orders players by
            average minutes over their last 10 completed games, then points + rebounds + assists, never by odds or a model.
            Player names, teams and positions come from the ESPN roster
            {data.rosterRetrievedAt ? ` retrieved ${time(data.rosterRetrievedAt)}` : ''}; &ldquo;All players&rdquo; also includes
            athletes known only from the game history, shown with their last recorded team.
            {hasSlate ? <> Lines and injury status apply to this slate only. Line: the one listed by the most sportsbooks for this game (ties: the lower line); the price shown is the most
            recently updated book at that line, and every book is on the player&apos;s page. &ldquo;Over&rdquo; counts the
            games averaged that finished above the line; a push is in the count but is neither over nor under. These are past
            results, not probabilities. Status is ESPN&apos;s injury report{availability.status === 'available' ? `, fetched ${time(availability.fetchedAt)}` : ''};
            a player not on it is shown as &ldquo;No injury listed&rdquo;, which does not confirm the player will play.</> : null}
          </p>
        </details>
      </> : <p role="status" className="card p-4 text-sm text-[var(--text-secondary)]">
        No players are available for this slate: the roster snapshot or schedule is not published.
      </p>}
    </section>
  )
}

const average = (value: number | null | undefined) => (value === null || value === undefined ? '—' : value.toFixed(1))

function Row({ player, form, stat, availability, lines, hasSlate }: {
  player: DirectoryPlayer
  form: PlayerForm | undefined
  stat: PropKey
  availability: Availability
  lines: GameLines
  hasSlate: boolean
}) {
  const slate = isOnSlate(player) ? player : null
  const market = slate?.markets[stat] ?? { line: null, books: 0, price: null }
  const label = PROPS.find((p) => p.key === stat)!.label
  const over = form?.over[stat]
  const games = form?.games ?? 0
  const anyLine = !!slate && PROPS.some(({ key }) => slate.markets[key].line !== null)
  const noLine = !slate ? 'Not on this slate' : anyLine ? `No ${label} line` : lines === 'published' ? 'No PTS, REB or AST line for this player' : NO_LINES[lines]
  const team = player.team ?? ('lastTeam' in player && player.lastTeam ? `Last game: ${player.lastTeam}` : 'Team unavailable')
  const hits = over && over.sample ? `over in ${over.over} of ${over.sample}` : null
  const cell = 'numeric px-0.5 text-right align-middle text-xs sm:px-1.5 sm:text-[13px]'
  const ink = (key: SortKey) => (key === stat ? 'font-semibold text-[var(--text-primary)]' : undefined)

  return (
    <tr data-slate-player={player.athleteId}>
      <td className="px-2 py-1.5 align-middle">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <span className="hidden shrink-0 min-[360px]:block">
            <PlayerHeadshot identity={{ provider: 'espn', id: player.athleteId }} name={player.name} context="today-props" />
          </span>
          <div className="min-w-0 flex-1 basis-[5rem]">
            <Link href={slate ? `/players/espn/${player.athleteId}?from=${slate.gameId}#prop-observation` : `/players/espn/${player.athleteId}`} prefetch={false}
              className="flex min-h-[24px] items-center text-[13px] font-medium text-[var(--text-primary)] hover:text-[var(--accent-brand)]">
              <span className="min-w-0 break-words">{player.name}</span>
            </Link>
            {/* These wrap rather than truncate: the sample size and the count over
                a line must never be cut off on a narrow phone. */}
            <p className="font-numeric text-[10px] leading-snug text-[var(--text-tertiary)]">
              <span data-games-compact className="whitespace-nowrap text-[var(--text-secondary)] sm:hidden">{games} GP · </span>
              {team}{player.position ? ` · ${player.position}` : ''}{slate ? <> · {slate.home ? 'vs' : '@'} {slate.opponent}</> : null}
            </p>
            {slate ? <p className="font-numeric text-[10px] leading-snug text-[var(--text-tertiary)]"><Status player={slate} availability={availability} /></p> : null}
            {hasSlate ? <p className="font-numeric text-[10px] leading-snug text-[var(--text-secondary)] lg:hidden" data-line-compact>
              {market.line === null ? noLine : <>{label} line {market.line}{hits ? <> · <span className="whitespace-nowrap">{hits}</span></> : null}</>}
            </p> : null}
          </div>
        </div>
      </td>
      <td className={cn(cell, 'hidden sm:table-cell')} data-cell="games">{games}</td>
      <td className={cn(cell, 'hidden sm:table-cell')} data-cell="min">{average(form?.min.average)}</td>
      {PROPS.map(({ key }) => <td key={key} className={cn(cell, ink(key))} data-cell={key}>{average(form?.[key].average)}</td>)}
      {hasSlate ? <td className="hidden px-2 text-right align-middle lg:table-cell" data-line={market.line ?? 'none'} data-no-lines={anyLine || !slate ? undefined : lines}>
        {market.line === null ? <span className="text-[11px] text-[var(--text-tertiary)]">{noLine}</span> : (
          <>
            <span className="numeric block text-[13px] text-[var(--text-primary)]">{market.line}
              <span className="ml-1 text-[10px] text-[var(--text-tertiary)]">{market.books} {market.books === 1 ? 'book' : 'books'}</span>
            </span>
            {hits ? <span className="block font-numeric text-[10px] text-[var(--text-secondary)]" data-hit>{hits}</span> : null}
            {market.price ? (
              <span className="hidden font-numeric text-[10px] text-[var(--text-tertiary)] xl:block" data-price-source>
                O {moneyline(market.price.over)} · U {moneyline(market.price.under)} · {market.price.bookmaker}{market.price.lastUpdate ? ` ${clock(market.price.lastUpdate)}` : ''}
              </span>
            ) : null}
          </>
        )}
      </td> : null}
    </tr>
  )
}

function Status({ player, availability }: { player: SlatePlayer; availability: Availability }) {
  if (availability.status === 'loading') return <span>Status…</span>
  if (availability.status === 'unavailable') return <span title="ESPN injury report could not be loaded">Status unavailable</span>
  const entry = availability.byTeam.get(player.team)?.get(player.name.toLowerCase())
  return entry
    ? <span data-availability="listed" className="text-[var(--accent-warn)]" title={entry.detail ?? undefined}>{entry.status}</span>
    : <span data-availability="not-listed" title="Not on ESPN's injury report; this does not confirm the player will play">No injury listed</span>
}
