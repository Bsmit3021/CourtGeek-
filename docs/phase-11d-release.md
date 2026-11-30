# Phase 11D: release candidate

Checked 2026-11-30. Candidate `b595d35` on `feat/consumer-experience`; `main` at
`a172c84`. **Recommendation: NO-GO for production** until the blockers below are
closed. Nothing has been merged into `main` or deployed to production.

## Integration

- `main` advanced by six automated publication commits during this phase. One
  conflict: `backend/data/courtgeek/player_history.json`. Resolved in merge
  `45f16b7` by keeping `main`'s newer file. Candidate is 0 commits behind.
- After the merge, `backend/data/` differs from `main` only in
  `history/matchups.json` (rebuilt in Phase 11A.1; its page is not served).
  Predictions, saved snapshots and forecast files are identical to `main`. The
  branch no longer changes the history file, so later publication commits should
  merge without that conflict.
- `b595d35` upgrades `next` and `eslint-config-next` 15.5.27 → 15.5.29.
- Against `main`, the workflow change is one comment line. Behaviour changes
  through the publisher: it now writes up to 20 games per player, not 10.
- Model code and parameters are not part of the diff.

## Artifact compatibility

- The kept `player_history.json` holds 10 games per player. Pages work with it;
  trends compare 5 games with 5 until the first publication run after release,
  which publishes 20.
- The new publisher was run in a scratch copy over both `main`'s 10-game file and
  the branch's 20-game file, with the 2026-11-29 warehouse: both succeeded and
  reproduced the committed 20-game file. It was not re-run against the
  warehouse published later on 2026-11-30.
- On the merged data: 503 histories with no contract problems; 1,452 trend and
  consistency rows, 2,395 estimate figures and 103 saved-prediction pages agree
  with the files (one displayed `+0.0` is a published +0.008).

## Checks

| Check | Result on the candidate |
|---|---|
| Frontend tests | 1,168 passed |
| Backend tests | 1,822 passed, 1 deprecation warning |
| Lint, typecheck, build, `git diff --check` | Clean |
| Browser behaviour, interaction, axe (local build) | 32 passed, 22 passed, 0 violations |
| GitHub CI | **Never run on this branch.** It runs on pull requests and `main` only |
| Secrets | No credential pattern in the branch history, tracked files or client bundle |

## Vercel

Project `court-geek`, Hobby plan, connected to `Bsmit3021/CourtGeek-` (private).

| Setting | Value |
|---|---|
| Production branch and domain | `main`, `court-geek.vercel.app` |
| Preview protection | Vercel Authentication, Standard Protection; no exceptions, shareable links or bypass secrets. Anonymous requests redirect to Vercel sign-in |
| Environment variables | One: `FORECAST_LAB_PASSWORD` (Production and Preview). The candidate does not read it. `NEXT_PUBLIC_SITE_URL` is unset; the code default is the production URL |
| Node.js | 26.x. CI uses 20; local checks used 22 |
| Deployment checks | None: a push to `main` goes to production without waiting for CI |
| Account | Two-factor authentication is not enabled |

Build machine `iad1`; `npm install`. Branch protection is unavailable on this
GitHub plan.

### Preview of `1b8ab89` (before integration)

Build succeeded in 1m 56s. 113 functions, largest 7.64 MB (as Vercel reports
them); middleware covers the three redirected route families. 36 requests
returned the expected status: retained pages and APIs 200, unknown routes 404,
comparison and head-to-head redirect to Players and Predictions. Saved
prediction comparison, projections page, standings, scoreboard read and resized
logos worked; nothing was prefetched on load. No runtime errors were logged in
the 30-minute window viewed. Live in-game scores were not observable.

### Preview of `b595d35`

Build succeeded in 1m 56s with Next.js 15.5.29; the build log reports no
critical advisory (17 moderate, 4 high across all dependencies). The same checks
passed against the newer data (schedule published 2026-11-30, 2:02 PM ET): 36
requests returned the expected status, `/api/health` is `ok`, a player profile
shows an upcoming estimate and a 10-game history with 5-against-5 trends, a
completed game shows its saved prediction against the result, standings and the
scoreboard loaded, and nothing was prefetched on load. Anonymous requests to both
preview addresses redirect to Vercel sign-in. No runtime logs appeared in the
30-minute window viewed. Live in-game scores were not observable.

## Security

- `npm audit --omit=dev` after the upgrade: no critical; two high (`postcss`,
  `source-map-js`) and one moderate (`next`, through `postcss`). These are CSS
  build tooling.
- Production (`main`) still runs 15.5.27. Of the advisories read: the image
  library flaw needs `sharp` below 0.35.5 (0.35.5 is installed); the Server
  Actions flaw needs Server Actions (none here); one is scoped to self-hosting;
  the cookie leak needs cookies set on edge routes (none here). This is a reading
  of the advisories, not an exploit test.
- The image optimization endpoint answers on the preview for `a.espncdn.com`
  addresses, although no page uses it.

## Sources, terms and permissions

Terms read 2026-11-30. This is not legal advice. Public availability is not
treated as permission, and no written permission from any provider is on record.

| Material | Terms | Finding |
|---|---|---|
| ESPN scores, standings, box scores, rosters, injuries, history (scheduled jobs, browser reads, committed files, pages) | [Disney Terms of Use](https://disneytermsofuse.com/english/), updated 2024-05-24, covers ESPN | **Conflicts with published terms.** Licence is personal and non-commercial, with no right to distribute; automated extraction needs express written permission. No API or data licence route was found |
| ESPN-hosted team marks, resized through ESPN | Same; marks belong to NBA Properties and the teams ([NBA Terms](https://www.nba.com/termsofuse), updated 2026-07-13) | **No permission.** Framing is barred; hot-linking is not named. The resizer is undocumented |
| NBA statistics clause | NBA Terms, section 9 | **Unresolved whether it applies**: it governs NBA.com statistics and this project reads ESPN. If it applied, it limits use to news or private non-commercial purposes and bars comprehensive databases without consent |
| Player prop lines (The Odds API) | [Terms](https://the-odds-api.com/terms-and-conditions.html), 2026-08-31 | **Permitted:** website display, including commercial, and storage. **Prohibited:** redistribution through your own API, feed or downloads. No route serves the props file; keep the repository private. Attribution optional; gambling-safety wording encouraged where betting is promoted |
| Historical prices and market benchmark (ESPN `pickcenter`) | Disney Terms | **No permission** |
| MVP watchlist (ESPN expert order and points, copied by hand) | Disney Terms | **No permission.** Whether the bare facts are protectable is unresolved |
| Public `/api/v1/*` responses (open CORS): schedule, venues, logo URLs, ratings, standings, projections, benchmark | Above | **No redistribution permission.** The site itself reads only `standings`; `scripts/courtside_audit.mjs` reads `courtside` |
| Hosting | [Vercel Terms](https://vercel.com/legal/terms), section 4 | Hobby is for personal or non-commercial use only |
| Code | MIT fork of Hardwood | Notice retained |
| Athlete photos | None; initials only | No issue while the registry is empty |

Production already publishes most of this material, so releasing does not create
the exposure, but it widens it.

### Smallest restrictions or corrections (not implemented; owner decides)

1. Remove the five `/api/v1` routes the site does not use (`games`, `courtside`,
   `projections`, `ratings`, `accuracy`); keep `standings`.
2. Show team codes instead of ESPN marks (the existing fallback).
3. Withdraw the MVP watchlist unless ESPN permits it.
4. Correct the README: it names ESPN as the only data source.
5. For ESPN data, either get written permission, move to a licensed provider, or
   restrict the production site to its owner while this is open. Items 1–3 do not
   resolve it.
6. Keep the project non-commercial, or move to a paid Vercel plan.

## Release blockers

1. Data and logo permissions are unresolved or conflict with published terms. An
   owner decision, recorded in writing, is required.
2. CI has not run on the candidate. Open the pull request and require all three
   jobs to pass.
3. Not tested: Safari, Firefox, screen readers, physical devices, real browser
   zoom and text settings, and a live game night.

Open, not blocking: player-estimate testing inconclusive; weekly benchmark
disabled (evidence dated 2026-10-26); model fingerprint mismatch unresolved; the
deferred head-to-head file will go stale; Node version differs between CI and
Vercel; no deployment checks; two-factor authentication off.

Known functional limitations (from `phase-11c-report.md`): a team mark's
placeholder can clip under added text spacing; long names can break mid-word at
200% text; some figure grids change column count at in-between widths; history
bars are under 24px on phones (Previous and Next buttons do the same job);
unknown ids that stream a not-found view answer 200; wide tables scroll sideways
with enlarged text.

## Pull request description

> **Release: consumer experience, accessibility and performance**
>
> **What changes**
> - Consumer navigation and pages: Today, Games, Players, Predictions, Teams,
>   Season Projections, Standings, How It Works.
> - Player history widens from 10 to 20 games; trend labels require a change that
>   stands out from game-to-game variation.
> - Accessibility fixes, enlarged-text layouts, standings timeout and retry.
> - Much less downloaded per page; team marks requested at display size.
> - Next.js 15.5.29.
>
> **What goes away:** head-to-head (`/predict`) and player comparison redirect
> (307) to Predictions and Players. See `docs/deferred-features.md`.
>
> **Data and jobs:** no model change. The daily publisher writes up to 20 games;
> until its first run after merge, pages show 10. `main`'s newer artifacts were
> kept.
>
> **Verification:** see `docs/phase-11d-release.md`. Not tested: Safari, Firefox,
> screen readers, physical devices.
>
> **Open before merge:** data and logo permissions; CI.
>
> **Rollback:** use the procedure in `docs/phase-11d-release.md`. A plain revert
> is not enough.
>
> 🤖 Generated with [Claude Code](https://claude.com/claude-code)

## Release checklist

Before merging
- [ ] Written owner decision on each licensing row
- [ ] Pull request open; backend, research and frontend CI jobs pass
- [ ] `git fetch`; branch is 0 behind `main`, or merged again keeping `main`'s artifacts
- [ ] Protected preview of the final commit checked
- [ ] Manual browser, screen reader and device checks, or a written acceptance of the gap
- [ ] No publication workflow running (`gh run list`)
- [ ] Record the `main` commit and production deployment being replaced
- [ ] Explicit approval to merge

Merge
- [ ] Use a **merge commit** (not squash or rebase)

After merging
- [ ] Production build succeeds
- [ ] Pages, redirects and `/api/health` respond; standings and scoreboard load
- [ ] The next Daily Forecast run succeeds, republishes the warehouse and writes 20-game history
- [ ] Watch one game night through to final scores

## Rollback

**A. Immediate, only before the next publication commit.** Vercel dashboard →
production deployment → Instant Rollback. On Hobby only the
[immediately previous deployment](https://vercel.com/docs/instant-rollback) is
eligible; every automated commit to `main` creates a deployment, so within hours
the previous one is the release itself. A rollback also stops new pushes from
reaching production, so published data stops updating until a deployment is
promoted again (`vercel promote <deployment>`).

**B. Durable.** Needs approval to push to `main`. Do it while no workflow runs.

```bash
git fetch origin && git switch main && git pull --ff-only
```
```bash
git revert -m 1 --no-commit <release-merge-sha>
```
```bash
git checkout <release-merge-sha>^1 -- backend/data/courtgeek/player_history.json
```
```bash
git commit -m "Revert consumer release and restore 10-game player history" && git push origin main
```

The third command is required once any run has published 20-game history. The old
publisher refuses to write a smaller file ("would shrink the published
artifact", reproduced in a scratch copy). That step has no
`continue-on-error`, so by the workflow's conditions the job would then skip its
later steps, including **Republish the warehouse**. In simulation the revert had
no conflicts and returned code and workflows to the pre-release state; the old
publisher accepted a restored file that matched its warehouse.

After B, confirm the next Daily Forecast run succeeds. If A was used first,
promote the revert's deployment. Releasing again later requires reverting the
revert.
