# Step 8D.3D: prospective pipeline pre-activation audit (RESEARCH_ONLY)

Audited 2026-11-12. All GitHub checks were read-only `GET`s. No ESPN request, release, branch, setting, workflow,
prediction or outcome was created or changed.

**Recommendation: CONDITIONALLY READY for one manually triggered, non-pushing dry run. BLOCKED for prospective
collection.**

Tags used below: **[C]** confirmed in this audit · **[A]** assumption · **[U]** untested integration.

## 1. Verified components

| Area | Finding |
|---|---|
| Freeze chain | **[C]** Protocol `--verify` gives `bb277d3b…`, committed in `9ece4a0` at 2026-11-10 13:20:06 ET. 8/8 model files, 4/4 feature schemas, the interval source and protocol v2 all match. Tracked research artifacts are unchanged. The frozen warehouse archive is still `8d54345b…` |
| Tests | **[C]** Research suites: 412 passed. Full backend suite: 1,615 passed, 1 existing warning |
| Immutable releases API | **[C]** `GET repos/…/immutable-releases` returns `{"enabled": false, "enforced_by_owner": false}`. This is the shape `Publisher.immutability_enabled` reads |
| Release metadata | **[C]** Assets carry `id`, `name`, `size`, `state`, `updated_at` and `digest: "sha256:<hex>"`; releases carry `immutable`, `draft` and `published_at`. All of these match `GitHubTransport` |
| Release inventory | **[C]** Only `warehouse-latest` exists. It is mutable, and its `warehouse.sqlite.gz` was replaced at 2026-11-12 00:14Z. The resolver correctly refuses it. No dated release and no frozen `research-warehouse-frozen-8d54345b` release exist |
| Authentication | **[C]** The local `gh` token has `repo` and `workflow` scopes and admin rights. Repo Actions defaults: `default_workflow_permissions: read`; the draft workflow requests `contents: write` explicitly |
| Branches | **[C]** Only `main` exists. `research/prospective` does not |
| Season types | **[C]** The frozen warehouse stores ESPN season types 1, 2, 3 and 5 (37 play-in games), so play-in = 5 is ESPN's own value |
| Exception scoping | **[C]** All 22 open exceptions classify as open-explained under the frozen rules, so a release listing them is consumable |
| Components (synthetic) | **[C]** Release reader and publisher, the `release` CLI, outcome collector, scorer (status and one-shot analyze), eligible-games ledger with backlog recovery, the cycle orchestrator, and the append-only commit guard |

## 2. Remaining technical blockers

1. **Code is not on `main`.** All 8D.3B–8D.3C code is uncommitted locally. A workflow run checks out `main`, so it
   would run none of it.
2. **No usable release.** Immutability is disabled and no dated or frozen release exists. Every inference attempt is
   refused (`warehouse_release_refused`).
3. **The Actions budget does not fit.** This is a private repository on the free plan (2,000 Actions minutes/month).
   The proposed cadence (`2-59/5`, 15:00–05:59 UTC) is **180 runs/day**. Each run is billed at least 1 minute,
   realistically 2–3 with checkout and `pip install`. That is about 5,400–16,000 min/month, plus the existing CI and
   daily jobs. **[A]** for runtime per run. The runbook's earlier figure of about 270 runs/day was an overestimate.
4. **Storage cannot be protected.** Branch protection and rulesets return HTTP 403 ("Upgrade to GitHub Pro") on this
   plan. Append-only storage is enforced only by `commit_research` inside the workflow, so anyone with push access
   could rewrite `research/prospective`. Integrity is still detectable through the record seals and the ledger hash
   chain, but nothing on GitHub's side prevents a rewrite.
5. **Finality rule mismatch (code fix, small).** The eligible-games ledger treats a game as final by status name
   (`STATUS_FINAL`, `STATUS_FINAL_OT`). The production ESPN client uses `state == "post"` and `completed is True`.
   Another final status name would leave a game unresolved and block the ledger: it fails closed, but it would
   stall the evaluation. The ledger should use the client's rule.
6. **Game-end wall clock [U].** The outcome collector takes game end from `plays[].wallclock`. Every captured
   fixture was pruned to `header` and `boxscore`, so no fixture shows whether real summaries carry wall clocks. If
   they don't, every outcome is refused (`game_end_unknown`).
7. **No alert when a run never starts.** A HALT fails the run, which triggers GitHub's email notification, and a
   degraded run only warns. If cron runs are skipped entirely, nothing alerts until a later run logs the missed
   windows. A heartbeat check of `status/` age is not implemented.
8. **Draft-then-publish behaviour [U].** Whether GitHub keeps a draft's assets and digests, and marks the release
   immutable when published, has only been tested against the mock.

## 3. Required owner approvals

1. ESPN source use (B6), including private raw-summary handling.
2. Committing the 8D.3B–8D.3C code to `main` (review first).
3. Enabling the repository immutable-releases setting.
4. A producer step in `daily_forecast.yml`, and publishing the first dated release.
5. Publishing the frozen `research-warehouse-frozen-8d54345b` release, and an off-machine backup of `8d54345b`
   (today it exists only on this Mac).
6. Actions capacity (B7): a paid plan, a self-hosted runner, or a narrower schedule.
7. Creating `research/prospective`, and accepting that GitHub can't protect it on this plan (or upgrading).
8. Confirming `PROTOCOL_FREEZE_UTC = 2026-11-10T18:20:06Z`.
9. Copying the workflow into `.github/workflows/` with `schedule` left commented out.

## 4. Protocol-compatibility concerns (frozen protocol not modified)

- **Four subgroups can't be evaluated.** Back-to-back, low vs rotation minutes, DNP in the last 10, and team change
  aren't computed: v5 records don't store their inputs. `decide()` only sees the subgroups it is given, so a GO
  could be issued without those four checks. The scorer reports them as `unavailable_in_record`, but the verdict
  doesn't reflect that. **Decide this before the analysis:**
  - (a) derive the four from the release and top-up warehouse each record names, which is reproducible and pregame
    only, with no protocol change; or
  - (b) treat "not evaluated" as at best INCONCLUSIVE.

  As things stand, the GO decision can't be fully reproduced from the protocol text alone.
- **Actual tip-off.** The protocol defines it as the earlier of the scheduled time and the first play-by-play wall
  clock. The scorer uses the scheduled time. These differ only if a game starts early, which is rare, but it is a
  deviation and should be recorded.
- **Record schema.** The protocol requires at least `pregame-prediction-2`; the scorer accepts v5 only. That is
  stricter and compatible.
- **Window.** The protocol lists T−30 as a subgroup; the scorer reports T−30 separately and keeps it out of the
  decision, as the protocol's `windows` section states.

## 5. Minimal steps to a first controlled live dry run

1. Get approval for B6 (ESPN), review and commit the code, create `research/prospective` (an empty orphan branch),
   and add the workflow under `.github/workflows/` with `schedule` commented out.
2. Fix blocker 5 (finality rule) with synthetic tests.
3. Trigger it manually on a game day: `workflow_dispatch`, `dry_run: true`. This uses a scratch copy and pushes
   nothing. Expect:
   - ledger scans and backlog to succeed;
   - snapshots to be captured;
   - inference to be **refused** with `warehouse_release_refused` (expected until a release exists);
   - `status` to show capture 0.
4. From the run's output, check on real ESPN data: `season.type`, status `state`/`completed`/name, scoreboard dates,
   and, the morning after, whether the summary has `plays[].wallclock`.
5. Only after a published immutable release: one more manual dry run before T−90 to exercise the full inference
   path, then review before any non-dry run.

## 6. Recommendation

**CONDITIONALLY READY** for step 5.3 (a manual, non-pushing dry run) once approval 1 and approvals 2, 7 and 9 are
given and blocker 5 is fixed. **BLOCKED** for prospective collection until blockers 2–4 and 6–8 are resolved and the
subgroup question in section 4 is decided.
