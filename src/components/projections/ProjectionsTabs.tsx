'use client'

import { useState, type ReactNode } from 'react'

/*
 * The two projections tabs. Both panels are rendered on the server and handed in as children, so
 * switching tabs never fetches anything and the player panel is simply absent from the response
 * when the visitor is not authorised -- there is nothing here that could reveal it.
 *
 * When the player panel is locked the tab is a link rather than a button: the server has to see
 * the request to challenge for credentials, so `?tab=players` goes back through the middleware.
 */

export type PlayerAccess = 'available' | 'locked'
export const TABS = ['players', 'team'] as const
export type Tab = (typeof TABS)[number]
const LABEL: Record<Tab, string> = { players: 'Player Projections', team: 'Team Projections' }

export function ProjectionsTabs({
  access, initial, players, team,
}: {
  access: PlayerAccess
  initial: Tab
  players: ReactNode
  team: ReactNode
}) {
  const [tab, setTab] = useState<Tab>(initial)
  const locked = access === 'locked'

  return (
    <div>
      <div
        className="mb-5 flex gap-1 overflow-x-auto rounded-full border border-[var(--border-color)] p-1"
        role="tablist"
        aria-label="Projections"
        data-testid="projections-tabs"
      >
        {TABS.map((t) => {
          const selected = tab === t
          const className = `min-h-[36px] shrink-0 rounded-full px-4 text-xs font-semibold transition-colors ${
            selected ? 'is-selected' : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
          }`
          // The locked player tab must reach the server, which is what prompts for credentials.
          if (t === 'players' && locked) {
            return (
              <a
                key={t}
                href="?tab=players"
                role="tab"
                aria-selected={selected}
                className={className}
                data-testid={`projections-tab-${t}`}
              >
                {LABEL[t]}
              </a>
            )
          }
          return (
            <button
              key={t}
              type="button"
              role="tab"
              aria-selected={selected}
              onClick={() => setTab(t)}
              className={className}
              data-testid={`projections-tab-${t}`}
            >
              {LABEL[t]}
            </button>
          )
        })}
      </div>

      <div role="tabpanel" hidden={tab !== 'players'} data-testid="projections-panel-players">
        {tab === 'players' ? players : null}
      </div>
      <div role="tabpanel" hidden={tab !== 'team'} data-testid="projections-panel-team">
        {tab === 'team' ? team : null}
      </div>
    </div>
  )
}
