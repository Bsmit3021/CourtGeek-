/**
 * The product is CourtGeek. Hardwood is the open-source foundation it was
 * forked from: credited in README.md and LICENSE, never shown as the brand.
 */
import fs from 'node:fs'
import path from 'node:path'
import { render, screen } from '@testing-library/react'
import { AppShell } from '@/components/shell/AppShell'
import { metadata } from '@/app/layout'

jest.mock('next/navigation', () => ({ usePathname: () => '/' }))

const ROOT = process.cwd()
const read = (rel: string) => fs.readFileSync(path.join(ROOT, rel), 'utf8')
const BRAND = 'CourtGeek — NBA Research & Predictive Intelligence Dashboard'

describe('page metadata', () => {
  test('titles carry the CourtGeek name', () => {
    expect(metadata.title).toEqual({ default: BRAND, template: '%s · CourtGeek' })
    expect(metadata.appleWebApp).toMatchObject({ title: 'CourtGeek' })
  })

  test('Open Graph and Twitter cards are CourtGeek', () => {
    expect(metadata.openGraph).toMatchObject({ siteName: 'CourtGeek', title: BRAND })
    expect(metadata.openGraph?.images).toEqual([expect.objectContaining({ alt: BRAND })])
    expect(metadata.twitter).toMatchObject({ title: BRAND })
  })

  test('no metadata text names Hardwood', () => {
    // The deployment URL is an address, not a label, and is left out.
    const { metadataBase: _url, openGraph, ...rest } = metadata
    const { url: _ogUrl, ...card } = openGraph as Record<string, unknown>
    expect(JSON.stringify({ ...rest, card })).not.toMatch(/hardwood/i)
  })
})

describe('the shell', () => {
  // The desktop rail is icon-width since Stage 2, so its mark is the glyph
  // alone and carries the brand in `aria-label` rather than in visible text.
  // Both marks still have to say CourtGeek to a screen reader and go home.
  test('the rail and mobile marks both name CourtGeek and link home', () => {
    render(<AppShell><h1>Today</h1></AppShell>)
    const marks = screen.getAllByRole('link', { name: /^CourtGeek( home)?$/ })
    expect(marks).toHaveLength(2)
    marks.forEach(mark => expect(mark).toHaveAttribute('href', '/'))
    expect(document.body.textContent).not.toMatch(/hardwood/i)
  })
})

describe('public assets', () => {
  test('the install manifest is CourtGeek', () => {
    const manifest = JSON.parse(read('public/manifest.json'))
    expect(manifest.name).toBe(BRAND)
    expect(manifest.short_name).toBe('CourtGeek')
    expect(JSON.stringify(manifest)).not.toMatch(/hardwood/i)
  })

  test.each(['public/favicon.svg', 'public/brand/icon-maskable.svg', 'public/brand/og-default.svg'])(
    '%s is labelled CourtGeek',
    file => {
      const svg = read(file)
      expect(svg).toMatch(/aria-label="CourtGeek"/)
      expect(svg).toMatch(/<title>CourtGeek/)
      expect(svg).not.toMatch(/hardwood/i)
    },
  )

  test('the social preview card carries the CourtGeek wordmark', () => {
    expect(read('public/brand/og-default.svg')).toMatch(/>COURTGEEK</)
  })
})

describe('source sweep', () => {
  // Browser storage keys and event names keep their original `hardwood`
  // prefix: renaming them would silently drop every visitor's saved
  // preferences. They are identifiers, never rendered.
  const INTERNAL = /hardwood(-following|\.navstack|-navstack-change|-ambient)/gi

  function files(dir: string): string[] {
    return fs.readdirSync(path.join(ROOT, dir), { withFileTypes: true }).flatMap(entry => {
      const rel = path.join(dir, entry.name)
      if (entry.isDirectory()) return files(rel)
      return /\.(tsx?|json|svg)$/.test(entry.name) ? [rel] : []
    })
  }

  test('no route, component or public asset names Hardwood', () => {
    const offenders = ['src/app', 'src/components', 'src/hooks', 'src/lib', 'public'].flatMap(files)
      .flatMap(file => read(file).replace(INTERNAL, '').split('\n')
        .map((line, i) => (/hardwood/i.test(line) ? `${file}:${i + 1}` : null))
        .filter((hit): hit is string => hit !== null))
    // No exception any more. The deployment-URL fallback in the root layout was
    // the last one, and it now names court-geek; the guard is absolute again.
    expect(offenders).toEqual([])
  })

  test('the foundation stays credited', () => {
    expect(read('LICENSE')).toMatch(/Copyright \(c\) 2026 Roni Altshuler/)
    const readme = read('README.md')
    expect(readme.split('\n')[0]).toBe('# CourtGeek')
    expect(readme).toMatch(/## Foundation and attribution/)
    expect(readme).toMatch(/github\.com\/roni-altshuler\/nba_predictor/)
    expect(readme).toMatch(/MIT License/)
  })
})
