# Step 8D.3A — Pregame data coverage and readiness (RESEARCH_ONLY)

The dry run was on 2026-11-08 at 22:53Z. It took one `dry_run` snapshot of game 401909946 (LAL at DET, tip-off 23:00Z), 6.9 minutes before tip-off. The snapshot is stored separately from the warehouse and the public data folder, it is read-only, and its SHA-256 verifies.

## Can be captured before tip-off (ESPN public endpoints, GET only, free)
| Data | Source | Identity | Timestamp | Dry-run result |
|---|---|---|---|---|
| Game ID, teams, scheduled tip-off, status | site.api scoreboard, one request per date | ESPN event and team IDs | our retrieval time | 15 games over 2 days |
| Team roster (candidate population) | site.web teams/{id}/roster | ESPN athlete_id | our retrieval time; ESPN gives none | 37 players, 2 of 2 rosters |
| Injury status (Out, Day-To-Day, ...) with comment | site.web league injuries | athlete_id from the player-card link, checked against the team roster and the name | ESPN `date` per entry, plus our retrieval time | 3 for this game; league-wide 88 of 88 verified by ID, none unresolved |

## Not captured (unavailable in the current free sources, or not attempted)
- **Starting lineups** and **minutes restrictions**: no structured pregame feed.
- **Official NBA injury report (PDF) and the inactive list** (published about 30 minutes before tip-off): not ingested. ESPN's report is a secondary source, and its update time can lag.
- **Two-way and G-League assignment status**: these players appear on rosters with no flag.
- **Historical replay**: ESPN keeps no injury or roster history. Capture works only going forward, so a missed window can't be recovered.
- **ESPN roster freshness**: the roster endpoint has no "as of" time. A trade made minutes before tip-off may not be reflected. A player on two rosters is flagged `roster_conflict`.

## Guarantees in the implementation
- **Candidates come only from the pregame team rosters** (`candidate_population_source`). Nothing reads a box score, the warehouse or a model.
- **Captures are pregame only.** A capture at or after tip-off, of a game not in the `pre` state, or with any source retrieved after `captured_at` is refused. Captures are timed T−90 and T−30 with ±10 minutes of tolerance and labelled `on_time`, `late` or `early`, never backdated.
- **Gaps are logged, never silent.** The ledger records windows that pass tip-off with no capture (`window_missed`), schedule changes (old and new tip-off), games that disappear from the schedule, source failures and duplicate captures. It is append-only (`ledger.jsonl`), and a duplicate is skipped, never overwritten.
- **Snapshots are immutable**, written with O_EXCL and mode 0444. The content SHA-256 covers everything else in the file, so any edit fails verification.
- **Missing data is marked, never guessed.**
  - Injury report failed: every player is `report_unavailable` / `unknown`, never "healthy".
  - Roster failed: the team is listed in `rosters_missing`.
  - An injury entry that can't be matched exactly (an ID on another team, not on a roster, a name that disagrees, an ambiguous name, or a duplicate report) goes into `unresolved_injury_entries`.

## Readiness for automated collection
**Not yet enabled. These are needed first:**
1. **A scheduler that can hit T−90 and T−30 for every game.** Games tip off at different times, so this means a run every 10–15 minutes during game hours. The daily forecast workflow can't do it. It needs a new workflow, which this step doesn't add.
2. **Durable storage outside git commits from CI.** Many small files per day need an artifact bucket or a dedicated branch, decided by the user.
3. **Clock trust.** `captured_at` is the runner's clock. Record the NTP-synced runner time, and optionally the HTTP `Date` header.
4. **Monitoring of capture rate.** Readiness requires at least 95% of windows `on_time`.
5. **Licensing and terms review** for storing ESPN responses (the same open issue as the D2 payloads).
6. **Optional:** the official NBA injury report PDF and the inactive list, if a free and permitted source is confirmed.
