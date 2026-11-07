/** Synthetic observations test boundaries; they are never published coverage. */
import { render, screen, within } from '@testing-library/react'
import { ObservedHistory } from '@/components/players/ObservedHistory'
import type { AthleteIdentity } from '@/lib/athleteIdentity'
import { PlayerProfileView } from '@/components/players/PlayerProfileView'
import {
  playerHistoryView,
  type PlayerHistory,
  type PlayerHistoryArtifact,
  type PlayerHistoryFreshness,
  type PlayerHistoryWindow,
  type PlayerObservation,
} from '@/lib/courtgeekPlayerHistory'
import type { PlayerProfile } from '@/lib/playerProfile'

jest.mock('next/navigation', () => ({ useRouter: () => ({ back: jest.fn() }), useSearchParams: () => new URLSearchParams() }))

const identity = { provider: 'espn', id: '900000001' } as const

const observation = (day: number, extra: Partial<PlayerObservation> = {}): PlayerObservation => ({
  game_id: `40190000${day}`, date_utc: `2026-10-${String(day).padStart(2, '0')}T23:00:00+00:00`,
  season: 2027, season_type: 2, team_id: 1, team: 'Team One', team_abbreviation: 'ONE',
  opponent_team_id: 2, opponent: 'Team Two', opponent_abbreviation: 'TWO', home: true,
  starter: true, ejected: false, minutes: 30, pts: 10 + day, reb: 4, ast: 2,
  source: 'espn:summary', source_hash: `hash-${day}`, observed_at: `2026-10-${String(day).padStart(2, '0')}T23:59:00+00:00`,
  ...extra,
})

const entry = (observations: PlayerObservation[], extra: Partial<PlayerHistory> = {}): PlayerHistory => ({
  identity: { provider: 'espn', athlete_id: identity.id, display_name: 'QA Guard', short_name: 'Q. Guard', guid: 'g-1' },
  window: 10, basis: 'observed', completed_observations: observations.length,
  dnp_games: 0, truncated: false, observations, ...extra,
})

const artifact = (players: Record<string, PlayerHistory>): PlayerHistoryArtifact => ({
  generated_at: '2026-10-28T07:40:00+00:00', schema_version: 6, basis: 'observed',
  window_max: 10, athletes: Object.keys(players).length,
  observations: Object.values(players).reduce((n, p) => n + p.observations.length, 0), players,
})

const twelve = Array.from({ length: 12 }, (_, i) => observation(i + 1))

const show = (
  players: Record<string, PlayerHistory>,
  window: PlayerHistoryWindow = 10,
  who: AthleteIdentity = identity,
) => {
  const view = playerHistoryView(artifact(players), who, window)
  return render(<ObservedHistory view={view} basePath={`/players/espn/${who.id}`} />)
}

const rows = () =>
  within(screen.getByRole('table')).getAllByRole('row').slice(1)
const cells = () => rows().map(row => within(row).getAllByRole('cell').map(cell => cell.textContent))

/* ---------------------------------------------------------- window and order */

test.each([3, 5, 10] as const)('L%i shows that many rows, newest games, oldest first', window => {
  show({ 'espn:900000001': entry(twelve) }, window)
  expect(rows()).toHaveLength(window)
  const dates = cells().map(row => row[0])
  // Oldest first, exactly as the reader supplied.
  expect(dates).toEqual([...dates].sort((a, b) => Date.parse(`${a} UTC`) - Date.parse(`${b} UTC`)))
  // The newest game is always present; the window narrows from the old end.
  expect(dates.at(-1)).toBe('Oct 12, 2026')
  expect(dates[0]).toBe(`Oct ${13 - window}, 2026`)
  expect(screen.getByText(`${window} of 12`)).toBeInTheDocument()
  expect(screen.getByText('L' + window, { selector: 'dd' })).toBeInTheDocument()
})

test('every window is linked, and the current one is marked', () => {
  show({ 'espn:900000001': entry(twelve) }, 5)
  const nav = screen.getByRole('navigation', { name: 'Games shown' })
  expect(within(nav).getAllByRole('link').map(a => a.textContent)).toEqual(['L3', 'L5', 'L10'])
  expect(within(nav).getByRole('link', { name: 'L5' })).toHaveAttribute('aria-current', 'page')
  expect(within(nav).getByRole('link', { name: 'L3' })).toHaveAttribute('href', '/players/espn/900000001?games=3')
})

/* ------------------------------------------------------------- the row itself */

test('a row carries date, orientation, opponent, minutes and the three statistics', () => {
  show({ 'espn:900000001': entry([observation(4, { home: false, minutes: 28.5, pts: 19, reb: 7, ast: 3 })]) })
  expect(cells()).toEqual([['Oct 4, 2026', '@ TWOst', '28.5', '19', '7', '3']])
  expect(screen.getByRole('columnheader', { name: 'MIN' })).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Oct 4, 2026' })).toHaveAttribute(
    'href', '/games/401900004#player-box-scores',
  )
})

test('home and away orientation are distinguished', () => {
  show({ 'espn:900000001': entry([observation(1, { home: true }), observation(2, { home: false }), observation(3, { home: null })]) })
  expect(cells().map(row => row[1])).toEqual(['vs TWOst', '@ TWOst', 'TWOst'])
})

/* ---------------------------------------------------- missing versus real zero */

test('a missing statistic is a dash and a published zero is a zero', () => {
  show({ 'espn:900000001': entry([
    observation(1, { minutes: null, reb: null, ast: null }),
    observation(2, { pts: 0, reb: 0, ast: 0, minutes: 0 }),
  ]) })
  expect(cells()).toEqual([
    ['Oct 1, 2026', 'vs TWOst', '—', '11', '—', '—'],
    ['Oct 2, 2026', 'vs TWOst', '0', '0', '0', '0'],
  ])
  expect(screen.getByText(/shows as “—”, which is not zero/)).toBeInTheDocument()
})

/* -------------------------------------------------------------- DNP and sample */

test('a DNP occupies no row and is reported as its own count', () => {
  show({ 'espn:900000001': entry(
    [observation(1), observation(4)],
    { completed_observations: 2, dnp_games: 2 },
  ) }, 5)
  expect(cells().map(row => row[0])).toEqual(['Oct 1, 2026', 'Oct 4, 2026'])
  expect(screen.getByText('2', { selector: 'dd' })).toBeInTheDocument()
  expect(screen.getByText(/2 completed games are recorded as did-not-play and excluded/)).toBeInTheDocument()
  expect(screen.getByText('2 of 2')).toBeInTheDocument()
})

test('no DNP says so, rather than leaving the reader to assume it', () => {
  show({ 'espn:900000001': entry([observation(1)]) })
  expect(screen.getByText(/No completed game is recorded as did-not-play/)).toBeInTheDocument()
})

/* ------------------------------------------------- short history and truncation */

test('a short history is shown short, with no padded or invented rows', () => {
  show({ 'espn:900000001': entry([observation(1), observation(2), observation(3)]) }, 10)
  expect(rows()).toHaveLength(3)
  expect(screen.getByText('3 of 3')).toBeInTheDocument()
  expect(screen.getByText(/Every observed played game is shown: 3 in total/)).toBeInTheDocument()
  expect(screen.queryByText('—')).not.toBeInTheDocument()
})

test('a truncated window says how much it is not showing', () => {
  show({ 'espn:900000001': entry(twelve) }, 3)
  expect(screen.getByText(/shows 3 of 12 observed played games. The rest are not displayed here/)).toBeInTheDocument()
})

/* ----------------------------------------------------------- the three absences */

test('an athlete with no completed appearance is empty, and says which', () => {
  show({ 'espn:900000001': entry([], { completed_observations: 0, dnp_games: 3 }) })
  expect(screen.queryByRole('table')).not.toBeInTheDocument()
  expect(screen.getByRole('status')).toHaveTextContent('No completed games observed')
  expect(screen.getByText('3', { selector: 'dd' })).toBeInTheDocument()
  expect(screen.getByText(/1 athletes · 0 observations/)).toBeInTheDocument()
})

test('an athlete absent from the record is a different message', () => {
  show({ 'espn:900000001': entry(twelve) }, 10, { provider: 'espn', id: '404404404' })
  expect(screen.getByRole('status')).toHaveTextContent('not in the observation record')
  expect(screen.queryByRole('table')).not.toBeInTheDocument()
})

test('an unpublished artifact blames the pipeline, not the player', () => {
  render(<ObservedHistory view={playerHistoryView(null, identity, 10)} basePath="/players/espn/900000001" />)
  expect(screen.getByRole('status')).toHaveTextContent('Observed history is unpublished')
  expect(screen.getByText(/gap in the pipeline, not a statement about this player/)).toBeInTheDocument()
  expect(screen.queryByText(/published Oct/)).not.toBeInTheDocument()
})

/* ---------------------------------------------- attribution and observed labels */

test('attribution names the provider, the observation window and the publish time', () => {
  show({ 'espn:900000001': entry([observation(1), observation(2, { source: 'espn:summary' })]) })
  expect(screen.getByText(/Source: espn:summary/)).toBeInTheDocument()
  expect(screen.getByText(/observed through Oct 2, 2026/)).toBeInTheDocument()
  expect(screen.getByText(/published Oct 28, 2026/)).toBeInTheDocument()
  expect(screen.getByText(/schema v6/)).toBeInTheDocument()
  expect(screen.getByText(/espn athlete ID 900000001/)).toBeInTheDocument()
})

test('two providers behind one window are both named', () => {
  show({ 'espn:900000001': entry([observation(1), observation(2, { source: 'espn:live' })]) })
  expect(screen.getByText(/Sources: espn:summary, espn:live/)).toBeInTheDocument()
})

test('every statistic is labelled observed, and nothing is labelled a prediction', () => {
  const { container } = show({ 'espn:900000001': entry([observation(1)]) })
  expect(screen.getByRole('heading', { name: /Recent games observed/ })).toBeInTheDocument()
  // The basis is published as `observed`; the uppercase is the stylesheet's.
  expect(screen.getByText('observed', { selector: 'dd' })).toHaveClass('uppercase')
  expect(screen.getByText(/not a prediction, a projection or an average/)).toBeInTheDocument()
  expect(container.textContent).not.toMatch(/forecast|predict(?!ion, a projection)|probability|projected/i)
})

/* ------------------------------------------------- it joins the existing profile */

const profile: PlayerProfile = {
  identity, status: 'unavailable', reason: 'context_required', game: null,
}

test('the profile no longer renders the Recent games table, but still names the player from history', () => {
  const view = playerHistoryView(artifact({ 'espn:900000001': entry(twelve) }), identity, 5)
  render(<PlayerProfileView profile={profile} history={view} basePath="/players/espn/900000001?game=401900001&team=18" />)
  // The record names the player; the game is optional context, still prompted for.
  expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(view.status === 'observed' ? view.history.identity.display_name : '')
  expect(screen.queryByText('Player profile unavailable')).not.toBeInTheDocument()
  expect(screen.getByText(/Choose a completed game/)).toBeInTheDocument()
  expect(screen.getAllByText('Unavailable')).toHaveLength(3)
  // The history data is kept (Prop observations reads it); only its table is gone.
  expect(screen.queryByText(/Recent games/)).not.toBeInTheDocument()
  expect(screen.queryByRole('table')).not.toBeInTheDocument()
  expect(screen.queryByRole('link', { name: 'L3' })).not.toBeInTheDocument()
})

test('a profile given no history renders no observed section at all', () => {
  render(<PlayerProfileView profile={profile} />)
  expect(screen.queryByRole('table')).not.toBeInTheDocument()
  expect(screen.queryByText(/Recent games/)).not.toBeInTheDocument()
})

/* -------------------------------------------------------------- freshness */

describe('freshness note', () => {
  const base = {
    published_at: '2026-10-28T07:40:00+00:00',
    latest_game_at: '2026-10-12T23:00:00+00:00',
    checked_at: '2026-11-05T11:05:00+00:00',
  }
  const showWith = (freshness: PlayerHistoryFreshness | null, players = { 'espn:900000001': entry(twelve) }) => {
    const view = playerHistoryView(artifact(players), identity, 10)
    return render(<ObservedHistory view={view} freshness={freshness} basePath="/players/espn/900000001" />)
  }
  const note = (container: HTMLElement) => container.querySelector('[data-freshness]')

  test('checked says what was checked, not that the record is complete', () => {
    const { container } = showWith({ ...base, status: 'checked' })
    expect(note(container)).toHaveTextContent('Recently checked')
    expect(note(container)).toHaveTextContent("No completed game this site tracks is newer than this record's latest game (Oct 12, 2026).")
    expect(note(container)).toHaveTextContent('That does not confirm every game is included.')
    expect(note(container)).not.toHaveTextContent(/up to date|Every game this site has recorded as final is included/i)
    expect(note(container)).toHaveTextContent('Published Oct 28, 2026, 3:40 AM ET.')
    expect(note(container)).toHaveTextContent('Results last checked Nov 5, 2026, 6:05 AM ET.')
    expect(note(container)!.querySelector('time')).toHaveAttribute('datetime', base.published_at)
  })

  test('delayed names how many finals the record is missing', () => {
    const { container } = showWith({ ...base, status: 'delayed', missing_games: 3, latest_missing_at: '2026-10-14T02:30:00+00:00' })
    expect(note(container)).toHaveTextContent('Behind')
    expect(note(container)).toHaveTextContent('3 completed games after Oct 12, 2026 are final on this site but not yet in this record (latest Oct 13, 2026).')
    expect(note(container)).toHaveTextContent('Published Oct 28, 2026')
  })

  test('stale says the daily check has stopped and when it last succeeded', () => {
    const { container } = showWith({ ...base, status: 'stale', checked_at: '2026-11-01T11:05:00+00:00' })
    expect(note(container)).toHaveTextContent('Not recently confirmed')
    // Daylight time ended that morning: 11:05 UTC is 6:05 AM EST.
    expect(note(container)).toHaveTextContent('Results last checked Nov 1, 2026, 6:05 AM ET.')
  })

  test('unconfirmed claims no status and shows only what is known', () => {
    const { container } = showWith({ ...base, status: 'unconfirmed', checked_at: null })
    expect(note(container)).toHaveTextContent('could not be confirmed')
    expect(note(container)).toHaveTextContent('Published Oct 28, 2026, 3:40 AM ET.')
    expect(note(container)!.querySelector('strong')).toBeNull()
    expect(note(container)).not.toHaveTextContent(/Recently checked|Behind|Not recently|last checked/)
  })

  test('it also dates the record for an athlete who has no rows', () => {
    const { container } = showWith({ ...base, status: 'checked' }, { 'espn:900000001': entry([]) })
    expect(screen.getByRole('status')).toHaveTextContent('No completed games observed')
    expect(note(container)).toHaveTextContent('Recently checked')
  })

  test('no artifact, or no evidence passed, renders no note', () => {
    const { container } = render(
      <ObservedHistory view={playerHistoryView(null, identity, 10)} freshness={{ ...base, status: 'checked' }} basePath="/p" />,
    )
    expect(note(container)).toBeNull()
    const second = showWith(null)
    expect(note(second.container)).toBeNull()
  })
})
