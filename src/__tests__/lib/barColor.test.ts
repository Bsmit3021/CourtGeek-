import { barColor } from '@/lib/barColor'

test('every bar at the highest value is mint and the rest are orange', () => {
  expect([1, 7, 3, 7].map((value) => barColor(value, 7))).toEqual(
    ['var(--viz-bar)', 'var(--viz-bar-peak)', 'var(--viz-bar)', 'var(--viz-bar-peak)'])
})

test('a graph of zeros has no highest bar', () => {
  expect(barColor(0, 0)).toBe('var(--viz-bar)')
})
