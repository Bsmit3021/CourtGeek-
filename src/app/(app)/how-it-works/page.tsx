import Link from 'next/link'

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
          CourtGeek shows scores and player results, and estimates for upcoming games. The estimates come from a computer model.
          This page explains where the numbers come from and where they fall short.
        </p>
      </header>

      <Section id="data" title="Where the data comes from">
        <p>Scores, schedules, standings, rosters and player box scores come from ESPN’s public pages. Betting prices come from sportsbook odds feeds.</p>
        <p>Pages show the time each figure was last published. Scores during a game are refreshed in your browser while the page is open.</p>
      </Section>

      <Section id="history" title="Player history">
        <p>
          Averages on player pages and in the directory cover a player’s most recent completed games this season, up to 20.
          Games a player sat out are not counted, and the page says how many games each average uses.
        </p>
      </Section>

      <Section id="projections" title="Estimates for upcoming games">
        <p>
          Game predictions give each team’s chance of winning, an expected score and an expected total. Player estimates give expected
          minutes, points, rebounds and assists if the player plays, plus a chance of playing where one is published.
        </p>
        <p>
          Estimates are made before tip-off and are not updated during the game. An estimate issued after tip-off uses only earlier data.
          A dash means the figure is withheld, and the page gives the reason.
        </p>
      </Section>

      <Section id="season" title="Season projections">
        <p>
          Season projections play out the rest of the season many thousands of times using the same model. The chances on the Teams and
          Season Projections pages are the share of those simulations in which each result happened.
        </p>
        <p>
          Projected standings are estimates, not results. Current records are on <Link href="/standings" className={link}>Standings</Link>.
        </p>
      </Section>

      <Section id="trends" title="Trends and consistency">
        <p>
          A player is labelled Trending Up or Trending Down when the average over their most recent games moved by a set amount compared
          with the games just before them. Otherwise the label is Relatively Stable. A player needs at least 10 recent games for a label.
        </p>
        <p>
          Trend labels describe games already played. A change of that size often comes from ordinary game-to-game variation, so it does not
          predict what happens next. Consistency shows the middle half of games, the lowest and highest results, and the typical swing.
        </p>
      </Section>

      <Section id="accuracy" title="How accurate it has been">
        <p>
          The model is tested by replaying past seasons, using only the information that existed before each game. In those tests the
          betting market’s prices were more accurate than this model. The current figures are on the{' '}
          <Link href="/projections#evidence" className={link}>Season Projections page</Link>.
        </p>
        <p>
          Testing of the player estimates was inconclusive, so read them as experimental.
        </p>
      </Section>

      <Section id="limits" title="What it does not cover">
        <ul className="list-disc space-y-1 pl-5">
          <li>Injuries, rest decisions, roster changes and lineup news are not inputs to the estimates.</li>
          <li>Estimates assume a player plays; they are not reduced for the chance of sitting out.</li>
          <li>Old betting prices may lack verified times, so comparisons with them are less certain.</li>
          <li>Nothing here is betting advice, and it does not recommend any wager.</li>
          <li>Award watchlists are not built from a verified contender list yet.</li>
        </ul>
      </Section>

      <p className="text-xs text-[var(--text-tertiary)]">
        Questions about a specific figure? Each page states the date it was published and what it is based on.
      </p>
    </div>
  )
}
