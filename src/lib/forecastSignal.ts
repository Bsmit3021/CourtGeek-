/**
 * What the Action Pill is allowed to say about one player-stat row.
 *
 * **The pill is the only place CourtGeek would ever state a direction.** So
 * the rule it enforces is the whole point of this module: an `over` or
 * `under` signal requires a published threshold, a published projection for
 * the same target, AND a calibrated probability that the backend has
 * independently validated. All three, for the same player and game. Any one
 * missing and the row is `unavailable` with the reason said out loud.
 *
 * **A historical hit rate is not a probability.** `propObservation.hitRate`
 * counts how often completed games cleared a line. Eight of the last ten is
 * a fact about the past; it is not an 80% chance of the next one. Printing it
 * inside the pill as "82%" would be exactly the fabrication the brief
 * forbids, so this module never derives a probability from it. The hit rate
 * is carried separately, for the detail panel, labelled as a count.
 *
 * **Today every row resolves to `unavailable`.** The published forecast
 * artifact is `RESEARCH_ONLY` with evaluation verdict `8D.1 INCONCLUSIVE`,
 * and says in its own text that "no calibrated probability, confidence level
 * or accuracy figure is claimed". There is therefore nothing to calibrate a
 * direction against. That is a backend gap, not a UI one: when a validated
 * calibration publishes, `evaluateSignal` starts returning `over`/`under`
 * and the pill lights up with no change to the component.
 */

import type { SlatePlayer } from './allPlayersToday'
import { hitRate, type HitRate, type PropKey } from './propObservation'

/** Why a row cannot state a direction. Each maps to a sentence a reader gets. */
export type UnavailableReason =
  | 'no_line'
  | 'no_projection'
  | 'no_calibration'
  | 'not_validated'
  | 'no_sample'
  | 'threshold_moved'
  | 'provider_mismatch'
  | 'invalid_metadata'
  | 'trained_after_issue'
  | 'issued_after_tipoff'
  | 'no_tipoff'

export const UNAVAILABLE_TEXT: Record<UnavailableReason, string> = {
  no_line: 'No line posted',
  no_projection: 'No projection published',
  no_calibration: 'Probability not calibrated',
  not_validated: 'Model not validated',
  no_sample: 'No completed games published',
  threshold_moved: 'Line moved since the projection',
  provider_mismatch: 'Priced by a different book',
  invalid_metadata: 'Projection metadata incomplete',
  trained_after_issue: 'Trained past its own issue time',
  issued_after_tipoff: 'Issued after tip-off',
  no_tipoff: 'No scheduled tip-off',
}

export type SignalDirection = 'over' | 'under' | 'pass' | 'unavailable'

export interface ForecastSignal {
  direction: SignalDirection
  /** The evaluated threshold. Always a published line, never an estimate. */
  threshold: number | null
  /** How many books listed `threshold`. */
  books: number
  /**
   * The model's calibrated probability for `direction`, 0-1. Non-null ONLY on
   * `over`/`under`, and only from a validated calibration.
   */
  probability: number | null
  /** Set on every state except `over`/`under`. */
  reason: UnavailableReason | null
  /** Past games against `threshold`. A count, never shown as a probability. */
  history: HitRate | null
  /** The published L10 series, oldest first; null entries are unpublished. */
  values: Array<number | null>
}

/**
 * A validated, calibrated projection for one player-stat-game.
 *
 * Nothing in the repository produces this yet; it is the shape the backend
 * must publish for a direction to appear. `validated` is the backend's own
 * decision and the frontend never sets it — a `true` written by hand here
 * would not make an unvalidated model valid, it would only hide that it
 * isn't.
 */
export interface CalibratedProjection {
  athleteId: string
  gameId: string
  stat: PropKey
  /**
   * The threshold this probability was computed against.
   *
   * **It is part of the probability, not context for it.** A projection
   * priced at 27.5 says nothing about 28.5, so when the posted line moves
   * the row goes back to having no call rather than carrying the old number
   * onto the new line. Nothing here re-derives a probability for a
   * threshold the model did not evaluate.
   */
  threshold: number
  /** The projected value for the same target as the threshold. */
  value: number
  /** P(value > threshold), from a calibration the backend validated. */
  probabilityOver: number
  validated: boolean
  /** When the backend issued it. Must be strictly before tip-off. */
  issuedAtUtc: string
  /** Last event the model saw. Must not be later than `issuedAtUtc`. */
  trainedThroughUtc: string
  modelId: string
  /**
   * The book whose line `threshold` is, when the projection is priced to one.
   * Null or absent means it was computed against the consensus line. A named
   * book must still be the one the row is showing, or the row has no call.
   */
  bookmaker?: string | null
}

/** A lookup the page passes in. Empty today; see the module note. */
export type ProjectionLookup = (
  athleteId: string,
  gameId: string,
  stat: PropKey,
) => CalibratedProjection | null

/**
 * The threshold below which a validated direction is not worth stating.
 * A calibrated 52% is a coin flip wearing a number, and the pill exists to
 * be acted on. Such a row is `pass`, which is an evaluated outcome and not
 * a missing one.
 */
export const PASS_BAND = 0.6

const finite = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v)

/**
 * An ISO-8601 instant with an explicit zone, as milliseconds.
 *
 * `Date.parse` is far too generous — it accepts `"2026"`, `"Nov 18 2026"` and
 * a bare `"2026-11-18T22:00"` whose meaning depends on the reader's zone. A
 * forecast timestamp that means different things in different places is not
 * a timestamp, so the shape is pinned before it is parsed.
 */
const ISO_UTC = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})$/

export function instantMs(value: unknown): number | null {
  if (typeof value !== 'string' || !ISO_UTC.test(value)) return null
  const ms = Date.parse(value)
  return Number.isFinite(ms) ? ms : null
}

/** Lines are quoted in halves; compare on cents so 27.5 === 27.50. */
const sameThreshold = (a: number, b: number) => Math.round(a * 100) === Math.round(b * 100)

const sameBook = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase()

export function evaluateSignal(
  player: SlatePlayer,
  stat: PropKey,
  projectionFor: ProjectionLookup = () => null,
): ForecastSignal {
  const market = player.markets[stat]
  const threshold = finite(market.line) ? market.line : null
  const values = [...market.values]
  const history = threshold === null ? null : hitRate(values, threshold)

  const base = { threshold, books: market.books, probability: null, history, values }

  if (threshold === null) return { ...base, direction: 'unavailable', reason: 'no_line' }

  const projection = projectionFor(player.athleteId, player.gameId, stat)
  if (!projection) return { ...base, direction: 'unavailable', reason: 'no_projection' }
  // The backend's own verdict. A projection that is not validated cannot
  // carry a direction, however confident its number looks.
  if (!projection.validated) return { ...base, direction: 'unavailable', reason: 'not_validated' }

  // Metadata first: without a well-formed threshold and two parseable
  // instants there is nothing to check the rest against.
  const issued = instantMs(projection.issuedAtUtc)
  const trained = instantMs(projection.trainedThroughUtc)
  if (!finite(projection.threshold) || issued === null || trained === null || !projection.modelId) {
    return { ...base, direction: 'unavailable', reason: 'invalid_metadata' }
  }

  // The threshold is part of the probability. A moved line is a different
  // question, and this one has not been answered for it.
  if (!sameThreshold(projection.threshold, threshold)) {
    return { ...base, direction: 'unavailable', reason: 'threshold_moved' }
  }
  // A projection priced to one book only applies while that book is the one
  // being shown. The consensus line is a different number with the same name.
  if (projection.bookmaker) {
    const shown = market.price?.bookmaker
    if (!shown || !sameBook(projection.bookmaker, shown)) {
      return { ...base, direction: 'unavailable', reason: 'provider_mismatch' }
    }
  }

  // A model cannot have seen events after the moment it was issued.
  if (trained > issued) return { ...base, direction: 'unavailable', reason: 'trained_after_issue' }

  // Pregame or nothing: a projection issued once the ball is up is a
  // postdiction, and the schedule is the only thing that says which it is.
  const tipoff = instantMs(player.commence)
  if (tipoff === null) return { ...base, direction: 'unavailable', reason: 'no_tipoff' }
  if (issued >= tipoff) return { ...base, direction: 'unavailable', reason: 'issued_after_tipoff' }

  if (!finite(projection.probabilityOver) || projection.probabilityOver < 0 || projection.probabilityOver > 1) {
    return { ...base, direction: 'unavailable', reason: 'no_calibration' }
  }

  const over = projection.probabilityOver
  const confidence = Math.max(over, 1 - over)
  if (confidence < PASS_BAND) {
    return { ...base, direction: 'pass', reason: null, probability: confidence }
  }
  return {
    ...base,
    direction: over >= 0.5 ? 'over' : 'under',
    reason: null,
    probability: confidence,
  }
}

/** Mean of the published values; null when none are. Used by the detail panel. */
export function publishedAverage(values: ReadonlyArray<number | null>): number | null {
  const published = values.filter(finite)
  return published.length ? published.reduce((a, b) => a + b, 0) / published.length : null
}

/** `8 of 10 cleared 27.5` — a count, phrased as one. Never a percentage alone. */
export function historyPhrase(history: HitRate | null, threshold: number | null): string | null {
  if (!history || threshold === null || history.sample === 0) return null
  return `${history.over} of ${history.sample} cleared ${threshold.toFixed(1)}`
}
