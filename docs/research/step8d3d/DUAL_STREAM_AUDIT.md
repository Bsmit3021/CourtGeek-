# Dual-stream validation architecture audit (RESEARCH_ONLY)

Audit only. No code, protocol, model, record, workflow or release was changed.

- **Stream A — prediction accuracy:** one analysis, run once, only when the protocol authorizes it.
- **Stream B — data integrity:** runs continuously and never reads model-performance metrics.

## 1. Architecture map

```
            Stream B (every cycle, no metrics)                        Stream A (once, when authorized)
ESPN scoreboard ─► eligible-games ledger ─┐
ESPN rosters ────► pregame snapshot ──────┤
GitHub release ──► resolver + scoping ────┼─► pregame record (v5) ──┐
                                          │                         ├─► rows() ─► metrics() ─► evaluate() ─► decide()
ESPN summary ────► outcome + tip-off ─────┘                         │      ▲
                                                                    │      └── admissible keys only
status: capture, timing, hashes, ledger completeness, tip-off, alerts
```

The streams join on `(game_id, athlete_id, window)`, the prediction `record_sha256`, and the outcome `outcome_sha256`.
Each outcome also lists the SHA-256 of every prediction record it settles.

## 2. Component assignments

| Component | Stream | Notes |
|---|---|---|
| `warehouse_release` resolver and publisher, `exception_scope` | B | Provenance, immutability, hashes |
| Snapshot collector (`collect`, `window_ok`, `window_missed`) | B | |
| `predict_game` timing rule and `verify_record` | B | Run at creation; re-checked by the scorer (`timing_errors`) |
| Scorer `record_checks` (frozen model, schema and interval hashes, authenticity) | B | |
| Eligible-games ledger (hash chain, finality, completeness, backlog) | B | |
| Outcome collector (24 h settle, labels, sealed sources) and `tipoff_evidence` / `tipoff_check` | B | Labels are data. Stream B never compares them with predictions |
| `operational()`, `status`, `monitor`, cycle exit codes, `commit_research` | B | |
| `candidate_eligible`, `paired_keys` | **Shared** | Population rules |
| `rows()` | **Shared** | Eligibility *and* a join that carries prediction values |
| `metrics()`, `evaluate()`, `decide()`, `paired_bootstrap` | A | |
| `analyze` (gated by `analysis_due`, HALT, ledger completeness, one-shot file) | A | |

## 3. Where the streams share logic, and what must separate

1. **`rows()`** returns row dicts that include prediction values, and `status` calls it to count scored rows. No
   metric is computed and tests check that `status` exposes none. But Stream B currently *holds* prediction values.
   **Split** it into:
   - `admissible_keys()` for Stream B: keys and exclusion reasons only;
   - an attach step used only inside `metrics()`.
2. **The paired-population gate** (`paired_keys`) is an integrity gate, but it is only evaluated inside `metrics()`.
   Stream B can't see a pairing failure until the one-shot analysis. Each record already carries per-endpoint
   `paired_eligible` flags, and outcomes carry `null` for missing statistics. Both are presence checks, not values,
   so Stream B can check pairing continuously.
3. **Timing** uses one function (`timing_violations`) in three places: at creation, at load, and against actual
   tip-off. That is reuse, not duplication. Keep it.

## 4. Shared evidence contract (per game; produced by Stream B, consumed by Stream A)

```json
{
  "game_id": "...",
  "ledger": {"first_observed_at_utc": "...", "final": true, "excluded": null, "ledger_head_sha256": "..."},
  "windows": {
    "T-90": {"snapshot_sha256": "...", "record_sha256": "...", "release_tag": "...",
             "provenance_sha256": "...", "verdict": "admissible|excluded:<reason>|missed"},
    "T-30": {"...": "..."}
  },
  "outcome": {"outcome_sha256": "...", "finalized_at_utc": "...", "references_records": true},
  "actual_tipoff": {"ok": true, "actual_tipoff_utc": "...", "flags": []},
  "players": {"<athlete_id>": {"label": "played|dnp|unknown", "eligible": true,
                               "reason": null, "paired": {"participation": true, "minutes": true}}},
  "verdict": "admissible|excluded|pending|halt"
}
```

- Every field above is already computed by `operational()`, `load_records`, `load_outcomes`, `tipoff_check` and
  `candidate_eligible`. Nothing new needs to be measured.
- `status` would write the verdict set as `status/integrity-<as_of>.json` with its own SHA-256.
- `analyze` would recompute the verdict set, require it to equal the latest written one, embed its hash, and score
  **only** admissible keys.

## 5. How Stream B failures affect the outcome

| Stream B finding | Effect |
|---|---|
| Protocol, frozen model, schema or interval hash mismatch; broken record seal; ledger chain break; tampered outcome or release | **HALT**: the cycle fails, `status` returns halt, `analyze` is refused |
| Timing violation at load (created at or after scheduled tip-off, or an input after creation) | HALT (existing behaviour) |
| Early start before record creation; tip-off evidence missing, invalid or contradictory; game rescheduled | The record is **excluded** and counted. It doesn't halt. Its window counts as **not captured** |
| No snapshot or record for an eligible game, or a release refusal | Missed window: lowers capture; never back-filled |
| Unknown outcome label, missing statistic | That row or statistic is excluded; reported |
| Ledger incomplete (unread dates, unresolved games) | Denominator not final: `analyze` is refused |
| Capture below 95%, paired populations differ | Gate failure: the verdict is **NO_GO** (protocol) |

**Final release eligibility** (for any later production use) requires all of the following:
- `analysis_due`;
- no HALT;
- the ledger is complete;
- the integrity-manifest hash is embedded in the analysis;
- every protocol gate passes;
- every protocol subgroup is evaluated;
- verdict GO;
- owner approval.

## 6. The four subgroups (requirement 8)

**Confirmed gap.** `evaluate()` passes `decide()` only the degradations it computed: home/away, season type and
injury status. Back-to-back, low vs rotation minutes, DNP in last 10, and team change are listed only as
`unavailable_in_record`. The existing synthetic GO test reaches **GO** with those four unevaluated, so today they
*can* be omitted silently.

**Compatible guard.** If any protocol subgroup is not evaluated, add the reason `subgroup <name> not evaluated`. The
verdict can then be at best INCONCLUSIVE. The protocol's own rule is that anything that is neither NO_GO nor GO is
INCONCLUSIVE, so this changes neither `decide()` nor the protocol.

## 7. Compatibility blockers (resolve before changing anything)

1. **Subgroup inputs can't be reproduced after the fact.** The four labels need pregame player history from the
   *topped-up* warehouse. A record names that database's hash (`final_sqlite_sha256`), but the database itself is a
   runner temp file and isn't kept. Deriving them later wouldn't be exactly reproducible. The only exact route is to
   record the four labels in each pregame record from the same `History` item that inference uses. **No live v5
   record exists yet**, so extending v5 now is compatible; after the first live record it isn't. This is an owner
   decision: extend v5 before activation, or accept an INCONCLUSIVE ceiling.
2. **The protocol is ambiguous about the window subgroup.** It lists "window (T−90, T−30)" as a subgroup, yet says
   T−30 doesn't enter the decision. The scorer reports T−30 separately. The owner should confirm that the window
   subgroup is reported only.
3. No other blocker. The guard, the `rows()` split and the integrity manifest change no frozen artifact, record
   schema or protocol text.

## 8. Smallest implementation plan (after owner decisions; no second scoring system)

1. **Subgroup guard** in `evaluate()`: an unevaluated protocol subgroup caps the verdict at INCONCLUSIVE. A test turns
   today's synthetic GO into INCONCLUSIVE until all subgroups exist.
2. **If approved before activation, record the four labels** in each v5 player block. Use the existing `assemble()`
   item: L10 minutes mean, DNP count in the last 10, team change in the last 10, and back-to-back from the pregame
   schedules already fetched. Both pipelines share these labels. The scorer adds them to its `groups`.
3. **Split `rows()`** into `admissible_keys()` (Stream B) and a value attach step (Stream A only). `status` and the
   cycle use only the former.
4. **Continuous pairing check** in Stream B from `paired_eligible` flags and outcome statistic presence.
5. **Integrity manifest**: `status` writes the per-game verdict set (section 4). `analyze` recomputes it, requires an
   exact match, and embeds its hash.

Each step reuses the existing functions and adds synthetic tests only.
