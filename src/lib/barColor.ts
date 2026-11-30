/**
 * Fill for one bar in a player or team stat graph: orange, with the highest bar
 * or tied bars in mint. A graph whose values are all zero has no highest bar.
 */
export const barColor = (value: number, peak: number): string =>
  peak > 0 && value === peak ? 'var(--viz-bar-peak)' : 'var(--viz-bar)'
