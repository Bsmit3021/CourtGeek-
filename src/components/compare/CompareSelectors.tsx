'use client'

import { useRouter } from 'next/navigation'
import { useId, useMemo, useState, useTransition } from 'react'
import { compareHref, type CompareSelection, type Side } from '@/lib/compareParams'
import { searchPlayerCatalog, type SearchPlayer } from '@/lib/todaySearch'
import { cn } from '@/lib/utils'

const teamText = (player: SearchPlayer) =>
  player.currentTeam ?? (player.lastTeam ? `Last game: ${player.lastTeam}` : 'Team unavailable')

/**
 * Two player fields and a swap. The URL is the only record of the choice, so a
 * shared or reloaded link shows the same comparison.
 */
export function CompareSelectors({ players, selection }: { players: SearchPlayer[]; selection: CompareSelection }) {
  const router = useRouter()
  const [pending, start] = useTransition()
  const go = (next: CompareSelection) => start(() => router.push(compareHref(next), { scroll: false }))
  const byId = useMemo(() => new Map(players.map((p) => [p.id, p])), [players])
  const picker = (side: Side) => {
    const other = side === 'a' ? 'b' : 'a'
    return (
      <PlayerPicker label={side === 'a' ? 'Player 1' : 'Player 2'} players={players}
        selected={byId.get(selection[side] ?? '') ?? null}
        taken={byId.get(selection[other] ?? '') ?? null}
        onChoose={(id) => go({ ...selection, [side]: id })} />
    )
  }

  return (
    <section aria-label="Choose players" aria-busy={pending} className="mb-4">
      <div className="grid items-end gap-2 md:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)]">
        {picker('a')}
        {selection.a && selection.b ? (
          <button type="button" onClick={() => go({ a: selection.b, b: selection.a })}
            className="min-h-[44px] rounded-md border border-[var(--border-color)] px-3 text-xs text-[var(--text-primary)] hover:border-[var(--border-hover)]">
            <span aria-hidden="true">⇄ </span>Swap players
          </button>
        ) : <span aria-hidden="true" className="hidden md:block" />}
        {picker('b')}
      </div>
      <p role="status" className={pending ? 'mt-2 text-xs text-[var(--text-secondary)]' : 'sr-only'}>
        {pending ? 'Loading comparison…' : ''}
      </p>
    </section>
  )
}

/** An ARIA combobox: focus stays in the field and arrows move the active result. */
function PlayerPicker({ label, players, selected, taken, onChoose }: {
  label: string
  players: SearchPlayer[]
  selected: SearchPlayer | null
  /** The other side's player, who cannot be chosen again. */
  taken: SearchPlayer | null
  onChoose: (id: string | null) => void
}) {
  const id = useId()
  /** Null while the field simply names the selected player. */
  const [query, setQuery] = useState<string | null>(null)
  const [active, setActive] = useState(-1)
  const matches = useMemo(() => searchPlayerCatalog(query ?? '', players), [query, players])
  const results = matches.filter((p) => p.id !== taken?.id)
  const blocked = !!taken && matches.some((p) => p.id === taken.id)
  const showing = !!query?.trim()
  const listId = `${id}-results`
  const close = () => { setQuery(null); setActive(-1) }
  const choose = (player: SearchPlayer) => { close(); if (player.id !== selected?.id) onChoose(player.id) }

  const onKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'Escape') return close()
    if (event.key === 'Enter') {
      const chosen = results[active] ?? results[0]
      if (showing && chosen) { event.preventDefault(); choose(chosen) }
      return
    }
    if ((event.key !== 'ArrowDown' && event.key !== 'ArrowUp') || !results.length) return
    event.preventDefault()
    const step = event.key === 'ArrowDown' ? 1 : -1
    setActive((current) => current === -1 ? (step === 1 ? 0 : results.length - 1) : (current + step + results.length) % results.length)
  }

  const note = !showing ? '' : [
    blocked ? `${taken!.name} is already selected on the other side.` : '',
    results.length ? `${results.length} result${results.length === 1 ? '' : 's'}` : blocked ? '' : `No players match “${query!.trim()}”.`,
  ].filter(Boolean).join(' ')

  return (
    <div className="relative min-w-0">
      <label htmlFor={id} className="eyebrow mb-1.5 block">{label}</label>
      <div className="flex gap-1">
        {/* Not type="search": its own clear button would sit beside Remove and only blank the text. */}
        <input id={id} type="text" role="combobox" autoComplete="off"
          aria-expanded={showing && results.length > 0} aria-controls={listId} aria-autocomplete="list"
          aria-activedescendant={showing && results[active] ? `${listId}-${active}` : undefined}
          value={query ?? selected?.name ?? ''} placeholder="Search by player name"
          onChange={(event) => { setQuery(event.target.value); setActive(-1) }}
          onFocus={(event) => event.target.select()}
          onBlur={close} onKeyDown={onKeyDown}
          className="min-h-[44px] w-full min-w-0 rounded-md border border-[var(--border-color)] bg-[var(--input-bg)] px-3 text-base text-[var(--text-primary)] placeholder:text-[var(--text-tertiary)] sm:text-sm" />
        {selected ? (
          <button type="button" aria-label={`Remove ${selected.name}`} onClick={() => { close(); onChoose(null) }}
            className="min-h-[44px] min-w-[44px] shrink-0 rounded-md border border-[var(--border-color)] text-[var(--text-secondary)] hover:border-[var(--border-hover)]">
            <span aria-hidden="true">×</span>
          </button>
        ) : null}
      </div>
      <ul id={listId} role="listbox" aria-label={`${label} results`} hidden={!showing || !results.length}
        className="card absolute inset-x-0 z-20 mt-1 max-h-[50vh] overflow-y-auto p-1">
        {results.map((player, index) => (
          <li key={player.id} id={`${listId}-${index}`} role="option" aria-selected={index === active}
            onMouseDown={(event) => event.preventDefault()} onClick={() => choose(player)}
            className={cn('flex min-h-[44px] cursor-pointer items-center gap-3 rounded-sm px-2 text-sm hover:bg-[var(--muted-bg)]',
              index === active && 'bg-[var(--muted-bg)]')}>
            <span className="min-w-0 flex-1 truncate text-[var(--text-primary)]">{player.name}</span>
            <span className="shrink-0 font-numeric text-[11px] text-[var(--text-secondary)]">
              {teamText(player)}{player.position ? ` · ${player.position}` : ''}
            </span>
          </li>
        ))}
      </ul>
      <p role="status" className={showing && (blocked || !results.length)
        ? cn('card absolute inset-x-0 z-20 p-3 text-sm text-[var(--text-secondary)]', results.length ? 'bottom-full mb-1' : 'mt-1') : 'sr-only'}>
        {note}
      </p>
    </div>
  )
}
