'use client'

import { useRouter } from 'next/navigation'
import { useId, useMemo, useState } from 'react'
import { searchTodayIndex, type SearchPlayer } from '@/lib/todaySearch'

/** An ARIA combobox: focus stays in the field and arrows move the active result. */
export function TodaySearch({ players }: { players: SearchPlayer[] }) {
  const router = useRouter()
  const id = useId()
  const [query, setQuery] = useState('')
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(-1)
  const results = useMemo(() => searchTodayIndex(query, players), [query, players])
  const hasQuery = query.trim().length > 0
  const showing = open && hasQuery
  const listId = `${id}-results`
  const go = (href: string) => { setOpen(false); router.push(href) }

  const onKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'Escape') {
      if (showing) { setOpen(false); setActive(-1) } else setQuery('')
      return
    }
    if (event.key === 'Enter') {
      const chosen = results[active] ?? (showing ? results[0] : undefined)
      if (chosen) { event.preventDefault(); go(chosen.href) }
      return
    }
    if ((event.key !== 'ArrowDown' && event.key !== 'ArrowUp') || !hasQuery) return
    event.preventDefault()
    setOpen(true)
    if (!results.length) return
    const step = event.key === 'ArrowDown' ? 1 : -1
    setActive(current => current === -1 ? (step === 1 ? 0 : results.length - 1) : (current + step + results.length) % results.length)
  }

  return <section aria-label="Search players and teams" className="relative mb-6">
    <label htmlFor={id} className="eyebrow mb-1.5 block">Search players and teams</label>
    <input id={id} type="search" role="combobox" autoComplete="off" value={query}
      aria-expanded={showing && results.length > 0} aria-controls={listId} aria-autocomplete="list"
      aria-activedescendant={showing && results[active] ? `${listId}-${active}` : undefined}
      placeholder="Try Knicks, GSW or Curry"
      onChange={event => { setQuery(event.target.value); setOpen(true); setActive(-1) }}
      onFocus={() => setOpen(true)}
      onBlur={() => { setOpen(false); setActive(-1) }}
      onKeyDown={onKeyDown}
      className="min-h-[44px] w-full rounded-sm border border-[var(--border-color)] bg-[var(--card-bg)] px-3 text-base text-[var(--text-primary)] placeholder:text-[var(--text-tertiary)] sm:text-sm" />
    <ul id={listId} role="listbox" aria-label="Search results" hidden={!showing || !results.length}
      className="card absolute inset-x-0 z-20 mt-1 max-h-[60vh] overflow-y-auto p-1">
      {results.map((result, index) => <li key={result.key} id={`${listId}-${index}`} role="option" aria-selected={index === active}
        onMouseDown={event => event.preventDefault()} onClick={() => go(result.href)}
        className={`flex min-h-[44px] cursor-pointer items-center gap-3 rounded-sm px-2 text-sm ${index === active ? 'bg-[var(--muted-bg)]' : 'hover:bg-[var(--muted-bg)]'}`}>
        <span className="w-12 shrink-0 font-numeric text-[10px] uppercase tracking-[0.1em] text-[var(--text-tertiary)]">{result.kind === 'team' ? 'Team' : 'Player'}</span>
        <span className="min-w-0 flex-1 truncate text-[var(--text-primary)]">{result.label}</span>
        <span className="shrink-0 font-numeric text-[11px] text-[var(--text-secondary)]">{result.detail}</span>
      </li>)}
    </ul>
    <p role="status" className={showing && !results.length ? 'card absolute inset-x-0 z-20 mt-1 p-3 text-sm text-[var(--text-secondary)]' : 'sr-only'}>
      {!hasQuery || !showing ? '' : results.length
        ? `${results.length} result${results.length === 1 ? '' : 's'}`
        : `No teams or players match “${query.trim()}”. Check the spelling. Players appear here once they have a recent published game.`}
    </p>
  </section>
}
