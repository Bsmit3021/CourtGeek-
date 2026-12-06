import Link from 'next/link'

import { PROJECTION_TIMING } from '@/lib/playerProjection'
import { TREND_THRESHOLD } from '@/lib/playerTrends'

export const metadata = { title: 'How it works' }
export const dynamic = 'force-static'

const link = 'text-[var(--accent-info)] underline underline-offset-4'

function Section({ id, title, children }: { id: string; title: string; children: React.ReactNode }) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="card mb-4 scroll-mt-20 p-4 sm:p-5">
      <h2 id={`${id}-title`} className="text-sm">{title}</h2>
      <div className="mt-2 space-y-2 text-sm leading-relaxed text-[var(--text-secondary)]">{children}</div>
    </section>
  )
}

/** Plain-language account of what CourtGeek publishes and what it cannot tell you. */
export default function HowItWorksPage() {
  return (
    <div>
      <header className="mb-6">
        <p className="eyebrow">About this site</p>
        <h1 className="mt-1 text-2xl">How it works</h1>
        <p className="mt-2 max-w-2xl text-sm leading-relaxed text-[var(--text-secondary)]">
          Scores and player results, and estimates for upcoming games. The estimates come from a computer model.
        </p>
      </header>

      <Section id="data" title="Sources and timing">
        <p>Scores, schedules, standings, rosters and box scores come from ESPN. Player betting lines come from a separate sportsbook feed.</p>
        <p>Each page shows when its figures were last published. Standings are rechecked about every five minutes while a page is open. Live scores refresh in your browser during a game.</p>
      </Section>

      <Section id="history" title="Player history">
        <p>
          The game chart on a player page shows the latest ten completed games this season. Its averages, highest and lowest use the same ten.
          The player directory averages cover up to the latest 20 completed games. Games a player sat out are not counted.
        </p>
        <p>
          The change above the chart compares the newer half of the latest games with the half before it, using up to 10 games. It is a difference in past averages, not a forecast.
        </p>
      </Section>

      <Section id="trends" title="Trending players">
        <p>
          Trending Up or Trending Down needs the average to move by at least {TREND_THRESHOLD.pts} points, {TREND_THRESHOLD.reb} rebound or{' '}
          {TREND_THRESHOLD.ast} assist per game, and that move to be large compared with how much the player’s games varied. Everything else is
          No Clear Trend, which does not prove a player has been steady.
        </p>
        <p>Trend labels describe games already played. Some still happen by chance, and none predicts what happens next.</p>
      </Section>

      <Section id="projections" title="Predictions for upcoming games">
        <p>
          Game predictions come from a margin and total model built on team Elo ratings, with a home-court advantage. They give each team’s chance
          of winning, an expected score and an expected total. Player predictions are experimental research estimates from a separate model: expected
          minutes, points, rebounds and assists if the player plays, plus a chance of playing where one is published.
        </p>
        <p>{PROJECTION_TIMING} Until then a game has none.</p>
        <p>
          Estimates are made before tip-off and are not updated during the game. A dash means the figure is withheld, and the page gives the reason.
        </p>
      </Section>

      <Section id="season" title="Season projections">
        <p>
          Season projections play out the rest of the season 20,000 times, game by game, using team Elo ratings and home-court advantage, then the
          play-in and playoff bracket. Each simulation gives every team one strength offset for the whole season, because a team that is better
          than its rating is better in all of its games. The playoff chances on <Link prefetch={false} href="/season" className={link}>Teams</Link> are
          the share of those simulations in which each result happened.
        </p>
        <p>Projected standings are estimates, not results.</p>
      </Section>

      <Section id="accuracy" title="How accurate it has been">
        <p>
          The game model is tested by replaying past seasons, using only the information that existed before each game, and scored with the Brier
          score, where lower is better. In those tests the betting market’s prices were more accurate than this model.
        </p>
        <p>Testing of the player predictions was inconclusive, so no accuracy is claimed for them.</p>
      </Section>

      <Section id="limits" title="What it does not cover">
        <ul className="list-disc space-y-1 pl-5">
          <li>Injuries, rest decisions, roster changes and lineup news are not inputs to the estimates.</li>
          <li>Estimates assume a player plays; they are not reduced for the chance of sitting out.</li>
          <li>Old betting prices may lack verified times, so comparisons with them are less certain.</li>
          <li>Nothing here is betting advice, and it does not recommend any wager.</li>
        </ul>
      </Section>
    </div>
  )
}
