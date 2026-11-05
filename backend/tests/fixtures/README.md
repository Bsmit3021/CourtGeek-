# ESPN fixtures

Captured responses, used so tests never depend on a live provider.

Each `espn_summary_*.json` holds two sub-objects copied **verbatim** from
`site.web.api.espn.com/.../summary?event=<id>` — `header` and
`boxscore.players`. Nothing was edited; everything else in the response was
dropped, because a full summary is ~369 KB and ~94% of it is articles,
videos, standings and odds that no player parser reads. Provenance is in each
file's `_fixture` block.

| File | Game | Why it is here |
|---|---|---|
| `espn_summary_live_401909877.json` | BKN @ BOS, in progress (Q1) | In-progress game. **9 DNP rows** |
| `espn_summary_final_401909876.json` | 2027, completed | The ordinary case |
| `espn_summary_s2024_401591869.json` | 2024 preseason | 42 rows — preseason runs deep benches |
| `espn_summary_s2016_400830080.json` | 2016 preseason | Pre-`401` game-id format |
| `espn_summary_s2004reg_231028020.json` | 2004 regular season | Oldest era with full coverage; short game-id format |
| `espn_summary_nocoverage_231005006.json` | 2004 preseason | **`boxscore.players` carries column labels and zero athletes** |
| `espn_summary_unconfirmed_401909095.json` | NY @ BOS, 2027, completed | **Athlete 5211983: no `didNotPlay`, `--` minutes, every other cell zero**, absent from the play-by-play — participation unconfirmed |
| `espn_summary_unidentified_dnp_401810126.json` | WSH @ CHI, 2026, completed | **A Chicago entry with no athlete id, guid or name** (`shortName` "Olbrich"), explicit DNP — omitted, rest of the game stored |
| `espn_summary_unidentified_unconfirmed_401810150.json` | CHI @ IND, 2026, completed | The same unidentified entry with `--` minutes and every other cell zero — omitted, rest of the game stored |

## What these fixtures establish

**Player coverage reaches back to 2004 for the regular season.** Two games
sampled per season from 2004 to 2012 (first and last regular-season game of
each) returned 24–30 player rows every time. There is no age cutoff.

**Preseason coverage is patchy in early seasons.** The 2004, 2007 and 2008
preseason openers return a `boxscore.players` block with the full `names`
array and **no athletes at all**. Recent preseason games are fine (2024: 42
rows). `espn_summary_nocoverage_231005006.json` is kept precisely for this:
a parser must report *absent* here, never twelve players who all scored zero.
Preseason is `season_type = 1` and is 2,227 of 31,963 warehouse games.

**A DNP is structurally distinct from a zero.** DNP rows carry
`stats: []` — an empty array, not a row of zeros — plus
`reason: "COACH'S DECISION"`, `active: false`, `ejected: false`. Any parser
that pads a short `stats` array to the label count would manufacture a
14-column line of zeros for a player who never left the bench.

**`stats` is positional.** Values align to `statistics[].names`, which was
identical across all six fixtures and all eras:

```
MIN PTS FG 3PT FT REB AST TO STL BLK OREB DREB PF +/-
```

Stable so far — but order is not promised by the provider, so **parse by
label, not by index**, and store the label set per game so a reordering is
detectable rather than silent.

**`MIN` is a plain integer.** Every value across all fixtures was `1`–`45`;
no `MM:SS`, no decimals. `FG`, `3PT` and `FT` are the hyphenated
made-attempted strings `_SPLIT_STATS` already handles in `espn_loader.py`.

**Every athlete carries both `id` and `guid`** (100% of rows in all
fixtures). Which of the two survives a trade or a name change is still open —
see R-9.

## Not yet captured

An **ejected player** (`ejected: true`). Ejections are rare and finding one
costs a broad scan of games; it should be added before any code branches on
that field.
