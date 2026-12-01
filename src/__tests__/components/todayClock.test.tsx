import { act, render, screen } from '@testing-library/react'
import { TodayClock, formatNewYorkTime, msToNextMinute } from '@/components/today/TodayClock'

describe('New York clock', () => {
  it('uses 12-hour time in Eastern, with daylight saving handled by the zone', () => {
    // 15:56 UTC on 1 December is 10:56 AM in New York (EST, UTC-5).
    expect(formatNewYorkTime(new Date('2026-12-01T15:56:00Z'))).toBe('10:56 AM')
    // 14:05 UTC on 1 July is 10:05 AM in New York (EDT, UTC-4).
    expect(formatNewYorkTime(new Date('2026-07-01T14:05:00Z'))).toBe('10:05 AM')
  })

  it('crosses midnight and noon in the correct zone', () => {
    expect(formatNewYorkTime(new Date('2026-12-02T05:00:00Z'))).toBe('12:00 AM')
    expect(formatNewYorkTime(new Date('2026-12-01T17:00:00Z'))).toBe('12:00 PM')
  })

  it('turns over on the minute', () => {
    expect(msToNextMinute(Date.parse('2026-12-01T15:56:00Z'))).toBe(60_000)
    expect(msToNextMinute(Date.parse('2026-12-01T15:56:30Z'))).toBe(30_000)
  })

  it('shows the time and the zone label once mounted', () => {
    jest.useFakeTimers({ now: new Date('2026-12-01T15:56:30Z') })
    render(<TodayClock />)
    expect(screen.getByText('10:56 AM')).toBeInTheDocument()
    expect(screen.getByText('New York · ET')).toBeInTheDocument()
    jest.useRealTimers()
  })

  it('updates when the minute changes, without a reload', () => {
    jest.useFakeTimers({ now: new Date('2026-12-01T15:56:30Z') })
    render(<TodayClock />)
    act(() => { jest.advanceTimersByTime(30_000) })
    expect(screen.getByText('10:57 AM')).toBeInTheDocument()
    jest.useRealTimers()
  })
})
