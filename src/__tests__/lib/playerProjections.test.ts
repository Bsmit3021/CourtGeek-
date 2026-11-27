/**
 * The player-projection artifact loader.
 *
 * Every fixture here is synthetic. The point of the suite is that a row
 * cannot authorize itself: `validated` is re-derived from the envelope's
 * evidence, so a `true` written into a row changes nothing.
 */
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

import {
  PLAYER_PROJECTIONS_SCHEMA,
  getPlayerProjections,
  parsePlayerProjections,
} from '@/lib/artifacts'

const AUTH_OPEN = {
  authorized: true,
  checks: { action_pill_enabled: true, evaluation_published: true },
  failed_checks: [],
  quarantined_thresholds: { pts: [7.5], reb: [], ast: [] },
  freeze_sha256: 'a'.repeat(64),
  model_id: 'test-protocol/test-module',
  trained_through_utc: '2026-01-01T01:00:00+00:00',
}

const AUTH_SHUT = {
  ...AUTH_OPEN,
  authorized: false,
  checks: { action_pill_enabled: false, evaluation_published: false },
  failed_checks: ['action_pill_enabled', 'evaluation_published'],
}

const row = (over: unknown, extra: Record<string, unknown> = {}) => ({
  athleteId: '1', gameId: 'g1', stat: 'pts', threshold: 24.5, value: 26.1,
  probabilityOver: over, validated: true,
  issuedAtUtc: '2026-11-27T22:00:00Z', trainedThroughUtc: '2026-01-01T01:00:00+00:00',
  modelId: 'test-protocol/test-module', bookmaker: null, ...extra,
})

const artifact = (auth: unknown, projections: unknown[], release = 'public') => ({
  schema_version: PLAYER_PROJECTIONS_SCHEMA,
  label: 'RESEARCH_ONLY',
  release,
  generated_at_utc: '2026-11-27T22:30:00Z',
  authorization: auth,
  projections,
  projections_sha256: 'b'.repeat(64),
})

describe('parsePlayerProjections', () => {
  it('validates a row only when the envelope authorizes it', () => {
    const open = parsePlayerProjections(artifact(AUTH_OPEN, [row(0.71)]))
    expect(open.projections[0].validated).toBe(true)
  })

  it('ignores a row that declares itself validated when the gate is shut', () => {
    // The row says `validated: true`. It is not the row's decision.
    const shut = parsePlayerProjections(artifact(AUTH_SHUT, [row(0.71)]))
    expect(shut.projections[0].validated).toBe(false)
  })

  it('refuses to validate a row with no probability', () => {
    const out = parsePlayerProjections(artifact(AUTH_OPEN, [row(null)]))
    expect(out.projections[0].validated).toBe(false)
    expect(out.projections[0].probabilityOver).toBeNull()
  })

  it('refuses to validate a probability outside 0-1', () => {
    const out = parsePlayerProjections(artifact(AUTH_OPEN, [row(1.4)]))
    expect(out.projections[0].validated).toBe(false)
  })

  it('refuses to validate a quarantined threshold', () => {
    // 7.5 is quarantined by the freeze's own measured ECE exceedance.
    const out = parsePlayerProjections(artifact(AUTH_OPEN, [row(0.82, { threshold: 7.5 })]))
    expect(out.projections[0].validated).toBe(false)
  })

  it('compares a quarantined threshold on cents, so 7.50 is 7.5', () => {
    const out = parsePlayerProjections(artifact(AUTH_OPEN, [row(0.82, { threshold: 7.50 })]))
    expect(out.projections[0].validated).toBe(false)
  })

  it('rejects an unknown schema', () => {
    expect(() => parsePlayerProjections({ ...artifact(AUTH_OPEN, []), schema_version: 'x' }))
      .toThrow(/unsupported schema/)
  })

  it('rejects a missing authorization block', () => {
    expect(() => parsePlayerProjections(artifact(undefined, [])))
      .toThrow(/authorization evidence missing/)
  })

  it('rejects an unrecognised release', () => {
    expect(() => parsePlayerProjections(artifact(AUTH_OPEN, [], 'everywhere')))
      .toThrow(/release must be/)
  })

  it('rejects a missing freeze hash', () => {
    expect(() => parsePlayerProjections(artifact({ ...AUTH_OPEN, freeze_sha256: '' }, [])))
      .toThrow(/freeze hash missing/)
  })
})

describe('getPlayerProjections', () => {
  const write = (body: unknown) => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'cg-proj-'))
    const file = path.join(dir, 'player_projections.json')
    fs.writeFileSync(file, JSON.stringify(body))
    return file
  }

  it('reports absence rather than an empty forecast', () => {
    const r = getPlayerProjections('public', { COURTGEEK_PLAYER_PROJECTIONS_FILE: '/nope/x.json' })
    expect(r.status).toBe('unavailable')
  })

  it('refuses a relative override path', () => {
    const r = getPlayerProjections('public', { COURTGEEK_PLAYER_PROJECTIONS_FILE: 'x.json' })
    expect(r).toEqual({ status: 'unavailable', reason: 'projection path must be absolute' })
  })

  it('refuses a research-only artifact on the public surface', () => {
    const file = write(artifact(AUTH_SHUT, [row(0.71)], 'research_only'))
    const r = getPlayerProjections('public', { COURTGEEK_PLAYER_PROJECTIONS_FILE: file })
    expect(r.status).toBe('unavailable')
    expect(r.status === 'unavailable' && r.reason).toMatch(/research-only/)
  })

  it('serves the same artifact on the research surface, still unvalidated', () => {
    const file = write(artifact(AUTH_SHUT, [row(0.71)], 'research_only'))
    const r = getPlayerProjections('research', { COURTGEEK_PLAYER_PROJECTIONS_FILE: file })
    expect(r.status).toBe('ok')
    if (r.status !== 'ok') return
    const found = r.lookup('1', 'g1', 'pts')
    expect(found?.validated).toBe(false)
    expect(found?.value).toBe(26.1)
  })

  it('looks a row up by athlete, game and stat, and misses cleanly', () => {
    const file = write(artifact(AUTH_OPEN, [row(0.71)]))
    const r = getPlayerProjections('public', { COURTGEEK_PLAYER_PROJECTIONS_FILE: file })
    expect(r.status).toBe('ok')
    if (r.status !== 'ok') return
    expect(r.lookup('1', 'g1', 'pts')?.validated).toBe(true)
    expect(r.lookup('1', 'g1', 'reb')).toBeNull()
    expect(r.lookup('2', 'g1', 'pts')).toBeNull()
  })

  it('reports a malformed artifact as unavailable, with the reason', () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'cg-proj-'))
    const file = path.join(dir, 'player_projections.json')
    fs.writeFileSync(file, '{not json')
    const r = getPlayerProjections('public', { COURTGEEK_PLAYER_PROJECTIONS_FILE: file })
    expect(r.status).toBe('unavailable')
  })
})
