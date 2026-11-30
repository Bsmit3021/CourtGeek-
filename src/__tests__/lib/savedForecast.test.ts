/** @jest-environment node */
/** The published pre-game snapshots, and copies altered to prove they are refused. */
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { gunzipSync, gzipSync } from 'node:zlib'

import { getArchivedGame } from '@/lib/history'
import { getSavedPlayerForecast, readSnapshots, sealMatches, SNAPSHOT_DIR } from '@/lib/savedForecast'

const DIR = path.join(process.cwd(), SNAPSHOT_DIR)
const files = fs.readdirSync(DIR).filter((f) => f.endsWith('.json.gz')).sort()
const text = (name: string) => gunzipSync(fs.readFileSync(path.join(DIR, name))).toString('utf8')

test('every published snapshot matches its own seal', () => {
  expect(files.length).toBeGreaterThan(0)
  for (const name of files) expect(sealMatches(text(name), JSON.parse(text(name)).forecast_sha256)).toBe(true)
})

test('every game read was issued before its tip-off, and carries only the public fields', () => {
  const games = [...readSnapshots(DIR).values()]
  expect(games.length).toBeGreaterThan(0)
  for (const { game } of games) {
    expect(game.timing.mode).toBe('pregame')
    expect(Date.parse(game.timing.issued_at_utc)).toBeLessThan(Date.parse(game.tipoff_utc))
    expect(JSON.stringify(game)).not.toMatch(/baseline_8b|sha256|freshness/)
  }
  // A finished game found by id agrees with the archive.
  const finished = games.find(({ game }) => getArchivedGame(game.game_id))!
  expect(getArchivedGame(finished.game.game_id)!.game.home).toBe(finished.game.home)
  expect(getSavedPlayerForecast(finished.game.game_id)).toEqual(finished)
  expect(getSavedPlayerForecast('not-a-game')).toBeNull()
})

test('an altered, renamed, unreadable or missing snapshot contributes nothing', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'snapshots-'))
  const name = files[0]
  const original = text(name)
  expect(sealMatches(original.replace(/"participation": 0\.\d/, '"participation": 0.0'), JSON.parse(original).forecast_sha256)).toBe(false)
  expect(sealMatches(original, 'nonsense')).toBe(false)
  const write = (file: string, body: string) => fs.writeFileSync(path.join(dir, file), gzipSync(body))
  write(name, original.replace(/"tipoff_utc": "2026/, '"tipoff_utc": "2036'))
  write('20260101T000000Z-000000000000.json.gz', original)
  fs.writeFileSync(path.join(dir, 'broken.json.gz'), 'not gzip')
  expect(readSnapshots(dir).size).toBe(0)
  expect(readSnapshots(path.join(dir, 'absent')).size).toBe(0)
  write(name, original)
  expect(readSnapshots(dir).size).toBeGreaterThan(0)
  fs.rmSync(dir, { recursive: true, force: true })
})
