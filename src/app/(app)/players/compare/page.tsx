import { CompareSelectors } from '@/components/compare/CompareSelectors'
import { ComparisonView, PlayerCard, type TeamLogos } from '@/components/compare/ComparisonView'
import { HistoryFreshness } from '@/components/players/HistoryFreshness'
import { PhotoCredits } from '@/components/players/PhotoCredits'
import { getGameForecasts, getLiveRecord } from '@/lib/artifacts'
import { readSelection, type CompareProblem } from '@/lib/compareParams'
import { getPlayerHistoryArtifact, playerHistoryFreshness } from '@/lib/courtgeekPlayerHistory'
import { getRosterIndex } from '@/lib/courtgeekRosterIndex'
import { getIngestionHealth } from '@/lib/ingestion'
import { playerCatalog } from '@/lib/playerCatalog'
import { comparedPlayer } from '@/lib/playerComparison'
import { loadPublicForecast } from '@/lib/publicForecast'

export const metadata = { title: 'Compare players', description: 'Two NBA players side by side: recent games, trends, consistency and published estimates.' }

const PROBLEM: Record<CompareProblem, string> = {
  unknown_a: 'The first player in this link is not in the published player catalog. Choose a player.',
  unknown_b: 'The second player in this link is not in the published player catalog. Choose a player.',
  duplicate: 'A player cannot be compared with themselves. Choose a different second player.',
}

// Read per request: the selection is in the URL, and whether a game is still
// ahead is judged against now. Every input is a published file on disk.
export default async function ComparePage({ searchParams }: {
  searchParams: Promise<Record<string, string | string[] | undefined>>
}) {
  const query = await searchParams
  const now = new Date()
  const history = getPlayerHistoryArtifact()
  const roster = getRosterIndex()
  const catalog = playerCatalog(history, roster, now)
  const { selection, problems } = readSelection(query, new Set(catalog.map((p) => p.id)))

  const schedule = getGameForecasts()?.games ?? []
  const forecast = loadPublicForecast()
  const build = (id: string | null) => {
    const entry = catalog.find((p) => p.id === id)
    return entry ? comparedPlayer(entry, { history, schedule, forecast, now }) : null
  }
  const a = build(selection.a)
  const b = build(selection.b)
  const logos: TeamLogos = {}
  for (const game of schedule) for (const side of [game.home, game.away]) logos[side.abbreviation] ??= side.logo

  const freshness = history
    ? playerHistoryFreshness(history, { finals: getLiveRecord()?.games ?? null, ingestion: getIngestionHealth() })
    : null
  const chosen = [a, b].flatMap((p) => (p ? [p] : []))

  return (
    <div>
      <header className="mb-4">
        <p className="eyebrow">Players</p>
        <h1 className="mt-1 text-2xl">Compare Players</h1>
      </header>

      {catalog.length ? <CompareSelectors players={catalog} selection={selection} /> : (
        <p role="status" className="card p-4 text-sm text-[var(--text-secondary)]">
          Player data is not published right now, so there is nothing to compare.
        </p>
      )}

      {problems.map((problem) => (
        <p key={problem} role="alert" data-compare-problem={problem} className="mb-3 text-sm text-[var(--accent-warn)]">{PROBLEM[problem]}</p>
      ))}

      {chosen.length ? (
        <div className="mb-3 grid grid-cols-2 gap-2">
          {a ? <PlayerCard side="a" player={a} logos={logos} /> : <Empty label="Player 1" />}
          {b ? <PlayerCard side="b" player={b} logos={logos} /> : <Empty label="Player 2" />}
        </div>
      ) : null}

      {a && b ? (
        <ComparisonView players={{ a, b }} freshness={freshness ? <HistoryFreshness freshness={freshness} /> : (
          <p role="status" className="mb-3 text-xs text-[var(--accent-warn)]">Game history is not published right now.</p>
        )} />
      ) : catalog.length ? (
        <p role="status" data-compare-prompt className="card p-4 text-sm text-[var(--text-secondary)]">
          {chosen.length ? 'Choose a second player to see the comparison.' : 'Choose two players to compare their recent games, trends, consistency and published estimates.'}
        </p>
      ) : null}

      <PhotoCredits players={chosen} context="player-profile" />
      {a && b ? (
        <p className="mt-2 max-w-2xl text-[11px] leading-relaxed text-[var(--text-tertiary)]">
          Full-season averages and shooting efficiency are not shown: the published history holds at most 20 appearances per
          player and no shooting records.{roster ? ` Teams and positions come from the ESPN roster last changed ${new Date(roster.retrievedAt).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'America/New_York' })}.` : ''}
        </p>
      ) : null}
    </div>
  )
}

function Empty({ label }: { label: string }) {
  return (
    <div className="card flex min-w-0 items-center justify-center border-dashed p-3 text-center text-xs text-[var(--text-secondary)]">
      {label} not chosen
    </div>
  )
}
