/** @jest-environment node */
import { forecastLabAccess } from '@/middleware'

const basic = (pw: string) => `Basic ${Buffer.from(`any:${pw}`).toString('base64')}`

describe('forecastLabAccess', () => {
  it('is open in development', () => {
    expect(forecastLabAccess(null, undefined, 'development')).toBe('allow')
  })
  it('fails closed in production without a configured password', () => {
    expect(forecastLabAccess(basic('x'), undefined, 'production')).toBe('hidden')
  })
  it('challenges missing or wrong credentials and admits the right ones', () => {
    expect(forecastLabAccess(null, 'secret', 'production')).toBe('challenge')
    expect(forecastLabAccess(basic('nope'), 'secret', 'production')).toBe('challenge')
    expect(forecastLabAccess('Basic !!!', 'secret', 'production')).toBe('challenge')
    expect(forecastLabAccess(basic('secret'), 'secret', 'production')).toBe('allow')
  })
})
