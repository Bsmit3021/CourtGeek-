'use client'

import Link from 'next/link'
import { PlayerHeadshot } from '@/components/players/PlayerHeadshot'
import { useEffect, useId, useRef, useState } from 'react'

import type { KeyPlayer, KeyPlayers as KeyPlayersData } from '@/lib/keyPlayers'

/** Same threshold as the player page's sportsbook table (courtgeekPlayerProps). */
const STALE_AFTER_MS = 3 * 3_600_000

/**
 * The "Key Players" disclosure at the foot of a Today game card: one player
 * per team, chosen by the published rule in `lib/keyPlayers.ts`. The L5
 * average and the sportsbook line are two different published facts and are
 * labelled as such; neither is a projection.
 */
export function KeyPlayers({ data, gameId, awayName, homeName }: {
  data: KeyPlayersData
  gameId: string
  awayName: string
  homeName: string
}) {
  const [open, setOpen] = useState(false)
  const [stale, setStale] = useState(false)
  const panel = useId()
  const region = useRef<HTMLDivElement>(null)
  // React 18 has no `inert` prop; set the attribute directly.
  useEffect(() => { region.current?.toggleAttribute('inert', !open) }, [open])
  // Today is prebuilt; the odds' age is measured in the reader's browser.
  useEffect(() => {
    if (data.oddsGeneratedAt) setStale(Date.now() - Date.parse(data.oddsGeneratedAt) > STALE_AFTER_MS)
  }, [data.oddsGeneratedAt])

  return (
    <div data-key-players={gameId}>
      <button type="button" aria-expanded={open} aria-controls={panel} onClick={() => setOpen((o) => !o)}
        className="flex min-h-[44px] w-full items-center justify-between text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)]">
        Key Players
        <svg aria-hidden="true" viewBox="0 0 16 16" width="14" height="14"
          className={`transition-transform duration-200 motion-reduce:transition-none ${open ? 'rotate-180' : ''}`}>
          <path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>
      {/* Height animates through grid rows; `inert` keeps a closed panel out of
          the tab order and the accessibility tree. */}
      <div className={`grid transition-[grid-template-rows] duration-200 ease-out motion-reduce:transition-none ${open ? 'grid-rows-[1fr]' : 'grid-rows-[0fr]'}`}>
      <div id={panel} role="region" aria-label="Key players" ref={region} aria-hidden={!open}
        className="grid min-h-0 grid-cols-2 gap-2 overflow-hidden">
        <Player player={data.away} teamName={awayName} gameId={gameId} stale={stale} />
        <Player player={data.home} teamName={homeName} gameId={gameId} stale={stale} />
        <p className="col-span-2 pb-2 text-[10px] leading-relaxed text-[var(--text-tertiary)]">
          {data.away?.line != null || data.home?.line != null
            ? 'Highest L5 points average among players with a published line.'
            : 'Highest L5 points average on each roster; no sportsbook line is published for this game.'}
          {' '}L5 figures are past games, not projections.
        </p>
      </div>
      </div>
    </div>
  )
}

function Player({ player, teamName, gameId, stale }: { player: KeyPlayer | null; teamName: string; gameId: string; stale: boolean }) {
  if (!player) {
    return (
      <div className="rounded-[var(--radius-inner,14px)] border border-[var(--border-color)] p-3 text-[11px] text-[var(--text-secondary)]" data-key-player="unavailable">
        <p className="text-[var(--text-primary)]">{teamName}</p>
        <p className="mt-1">No player with published history.</p>
      </div>
    )
  }
  const hit = player.l5Hit
  return (
    <Link href={`/players/espn/${player.athleteId}?from=${gameId}#prop-observation`} prefetch={false}
      data-key-player={player.athleteId}
      className="block min-w-0 rounded-[var(--radius-inner,14px)] border border-[var(--border-color)] p-3 transition-colors hover:border-[var(--border-hover)]">
      <div className="flex min-w-0 flex-wrap items-center gap-2">
        <PlayerHeadshot identity={{ provider: 'espn', id: player.athleteId }} name={player.name} context="today-props" />
        <div className="min-w-0 flex-1 basis-[4rem]">
          <p className="break-words text-xs font-medium text-[var(--text-primary)]">{player.name}</p>
          <p className="font-numeric text-[10px] text-[var(--text-tertiary)]">{player.team} · {player.category}</p>
        </div>
      </div>
      <dl className="mt-2 space-y-1.5 text-[11px]">
        <div>
          <dt className="text-[var(--text-tertiary)]">Sportsbook line</dt>
          <dd className="numeric text-[var(--text-primary)]" data-line>
            {player.line === null ? 'No line published' : <>{player.line} <span className="text-[10px] text-[var(--text-tertiary)]">· {player.books} book{player.books === 1 ? '' : 's'}{stale ? ' · stale' : ''}</span></>}
          </dd>
        </div>
        <div>
          <dt className="text-[var(--text-tertiary)]">L5 average (past games)</dt>
          <dd className="numeric text-[var(--text-primary)]" data-l5-average>
            {player.l5Average === null ? '—' : player.l5Average.toFixed(1)} <span className="text-[10px] text-[var(--text-tertiary)]">n = {player.l5Sample}</span>
          </dd>
        </div>
        <div>
          <dt className="text-[var(--text-tertiary)]">L5 hit rate</dt>
          <dd className="numeric text-[var(--text-primary)]" data-l5-hit>
            {!hit ? '— no line' : hit.rate === null ? '— no sample'
              : <>{Math.round(hit.rate * 100)}% <span className="text-[10px] text-[var(--text-tertiary)]">{hit.over} of {hit.sample} over{hit.push ? ` · ${hit.push} push` : ''}</span></>}
          </dd>
        </div>
      </dl>
      {player.l5Sample < 5 ? <p className="mt-2 text-[10px] text-[var(--text-tertiary)]">Only {player.l5Sample} published game{player.l5Sample === 1 ? '' : 's'}.</p> : null}
    </Link>
  )
}
