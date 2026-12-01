// Pure decision logic for the Forecast Lab watchdog. No I/O, so every rule is testable.
//
// Mirrors backend/scripts/publish_forecast_lab.py: a game is issuable when
// now < tip <= now + 14h (research_beta_forecast.HORIZON), and each game is issued once.

export const HORIZON_MS = 14 * 3_600_000
export const SCHEDULE_MAX_AGE_MS = 36 * 3_600_000 // matches the site's 36-hour staleness rule
export const ARTIFACT_MAX_AGE_MS = 36 * 3_600_000
export const COOLDOWN_MS = 60 * 60_000 // at most one dispatch per hour
export const STALL_MS = 45 * 60_000 // a run in progress longer than this is stalled
export const MAX_DISPATCHES_PER_DAY = 6
export const GAME_ID = /^\d{6,12}$/
/** A game closer than this to tip-off is not worth a run: it would start after the game does. */
export const MIN_LEAD_MS = 10 * 60_000

const toMs = (value) => {
  const ms = typeof value === 'string' ? Date.parse(value) : NaN
  return Number.isFinite(ms) ? ms : null
}

/**
 * Canonical game list from the published schedule. Rejects a malformed or
 * incomplete artifact rather than guessing.
 */
export function readSchedule(doc, now) {
  const problems = []
  const generated = toMs(doc?.generated_at)
  // A stale schedule is a warning, not a stop: a missed run must not block its own recovery.
  // The publisher refuses a schedule that is more than 30 hours stale, and fails closed.
  const warnings = []
  if (generated === null) problems.push('schedule: generated_at missing or unparseable')
  else if (now - generated > SCHEDULE_MAX_AGE_MS) warnings.push('schedule: older than 36 hours')
  if (!Array.isArray(doc?.games)) problems.push('schedule: games is not a list')
  const games = []
  for (const g of Array.isArray(doc?.games) ? doc.games : []) {
    const id = String(g?.game_id ?? '')
    const tip = toMs(g?.date_utc)
    if (!GAME_ID.test(id) || tip === null) { problems.push(`schedule: bad game ${JSON.stringify(g?.game_id)}`); continue }
    games.push({ id, tip, label: `${g.away?.abbreviation ?? '?'} @ ${g.home?.abbreviation ?? '?'}` })
  }
  if (doc?.n_games !== undefined && doc.n_games !== games.length + problems.filter((p) => p.includes('bad game')).length) {
    problems.push(`schedule: n_games ${doc.n_games} does not match ${games.length} games`)
  }
  return { games, problems, warnings }
}

/** Game ids already issued in the published player projections. */
export function readIssued(doc, now) {
  const problems = []
  const generated = toMs(doc?.generated_at_utc)
  // The issued set only grows, so an old file can only cause an extra dispatch, which the
  // publisher answers idempotently. Its age is reported, never used to block recovery.
  const warnings = []
  if (generated === null) problems.push('projections: generated_at_utc missing or unparseable')
  else if (now - generated > ARTIFACT_MAX_AGE_MS) warnings.push('projections: older than 36 hours')
  if (!Array.isArray(doc?.games)) problems.push('projections: games is not a list')
  const issued = new Set((Array.isArray(doc?.games) ? doc.games : []).map((g) => String(g?.game_id ?? '')))
  return { issued, problems, warnings }
}

/**
 * Decide whether to dispatch the Forecast Lab workflow.
 * Returns { action: 'dispatch' | 'none' | 'alert', reason, missing, alerts }.
 */
export function decide({ now, schedule, projections, runs, state }) {
  const s = readSchedule(schedule, now)
  const p = readIssued(projections, now)
  const alerts = [
    ...s.problems.map((message) => ({ key: 'stale-artifact', message })),
    ...p.problems.map((message) => ({ key: 'stale-artifact', message })),
    ...[...s.warnings, ...p.warnings].map((message) => ({ key: 'stale-warning', message })),
  ]
  if (s.problems.length || p.problems.length) return { action: 'alert', reason: 'artifacts unusable', missing: [], alerts }

  // Stalled run: alert, and do not add a second run behind it.
  const stalled = runs.active.filter((r) => now - toMs(r.started_at ?? r.created_at) > STALL_MS)
  if (stalled.length) {
    alerts.push({ key: 'stalled-run', message: `workflow run ${stalled[0].id} running for over 45 minutes` })
    return { action: 'alert', reason: 'stalled run', missing: [], alerts }
  }

  const eligible = s.games.filter((g) => g.tip > now && g.tip - now <= HORIZON_MS)
  const missing = eligible.filter((g) => !p.issued.has(g.id))
  if (missing.length === 0) return { action: 'none', reason: 'every eligible game has a projection', missing, alerts }
  // Too close to tip-off for a run to finish in time: nothing to gain, so do not dispatch.
  if (!missing.some((g) => g.tip - now >= MIN_LEAD_MS)) {
    return { action: 'none', reason: 'missing games are too close to tip-off for a run', missing, alerts }
  }

  // Eligible and not yet issued, but a run is already queued or in progress: it will cover them.
  if (runs.active.length) return { action: 'none', reason: 'a run is already queued or running', missing, alerts }

  if (state.lastDispatchAt && now - state.lastDispatchAt < COOLDOWN_MS) {
    return { action: 'none', reason: 'cooldown after the last dispatch', missing, alerts }
  }
  const recent = (state.dispatchesAt ?? []).filter((t) => now - t < 24 * 3_600_000)
  if (recent.length >= MAX_DISPATCHES_PER_DAY) {
    alerts.push({ key: 'dispatch-limit', message: `${recent.length} dispatches in 24 hours; none sent` })
    return { action: 'alert', reason: 'daily dispatch limit reached', missing, alerts }
  }
  return { action: 'dispatch', reason: `${missing.length} eligible game(s) without projections`, missing, alerts }
}

/**
 * After a dispatched run completes, check coverage itself: workflow success is not proof.
 */
export function verifyCoverage({ now, schedule, projections }) {
  const s = readSchedule(schedule, now)
  const p = readIssued(projections, now)
  const eligible = s.games.filter((g) => g.tip > now && g.tip - now <= HORIZON_MS)
  return eligible.filter((g) => !p.issued.has(g.id))
}
