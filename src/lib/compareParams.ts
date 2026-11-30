/**
 * The comparison page's shareable URL: `/players/compare?a=espn:1&b=espn:2`.
 * Client-safe and pure. A player is named only by canonical provider identity,
 * and the same player can never fill both sides.
 */

export const COMPARE_PATH = '/players/compare'

export type Side = 'a' | 'b'
export type CompareSelection = Record<Side, string | null>
export type CompareProblem = 'unknown_a' | 'unknown_b' | 'duplicate'

export function compareHref({ a, b }: CompareSelection): string {
  const query = (['a', 'b'] as const).flatMap((side) => {
    const id = side === 'a' ? a : b
    return id ? [`${side}=espn:${id}`] : []
  })
  return query.length ? `${COMPARE_PATH}?${query.join('&')}` : COMPARE_PATH
}

/** `known` is the published catalog; anything else is refused and reported. */
export function readSelection(
  query: Record<string, string | string[] | undefined>,
  known: ReadonlySet<string>,
): { selection: CompareSelection; problems: CompareProblem[] } {
  const problems: CompareProblem[] = []
  const read = (side: Side): string | null => {
    const raw = [query[side]].flat()[0]
    if (!raw) return null
    const id = /^espn:([1-9]\d{0,15})$/.exec(raw)?.[1]
    if (id && known.has(id)) return id
    problems.push(`unknown_${side}`)
    return null
  }
  const a = read('a')
  let b = read('b')
  if (a && a === b) {
    problems.push('duplicate')
    b = null
  }
  return { selection: { a, b }, problems }
}
