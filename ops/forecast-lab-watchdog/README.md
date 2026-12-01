# Forecast Lab watchdog

An independent scheduler for the existing `forecast_lab.yml` workflow. It runs as a
Cloudflare Worker every 30 minutes and dispatches the workflow only when a legitimate,
unstarted game inside the 14-hour window has no issued projection.

**Not deployed. Not provisioned. Nothing here is committed or live.**

## What it reads (no warehouse download)
- `backend/data/predictions/game_forecasts.json`: canonical event ids and UTC tip-offs.
- `backend/data/courtgeek/forecast_lab.json`: which games already have projections.
- Workflow run status for `forecast_lab.yml` (queued, in progress, recent).

Both files are about 0.8 MB and 1.6 MB, read through the GitHub contents API.

## Decision rules (`src/decide.js`)
- Eligible: `now < tip <= now + 14h`, matching `research_beta_forecast.HORIZON`.
- Missing: eligible and not in the issued set.
- Dispatch only when something is missing, no run is queued or running, the last dispatch was more than an hour ago, and fewer than 6 dispatches happened in 24 hours.
- A run in progress for more than 45 minutes is reported as stalled and never re-dispatched.
- Stale artifacts (older than 36 hours) or malformed ones alert and never dispatch.
- After a dispatched run completes, the Worker checks coverage itself, not the run's conclusion.

## Configuration
| Name | Kind | Purpose |
|---|---|---|
| `GITHUB_TOKEN` | secret | Fine-grained token for this repository only: Contents read, Actions read and write, Issues write |
| `STATE` | KV namespace | One JSON document: last dispatch, recent dispatches, alert dedupe |
| `DRY_RUN` | var | `true` logs decisions and never dispatches or writes |
| `REPO_OWNER`, `REPO_NAME`, `BRANCH` | vars | Fixed to this repository and `main` |

## Tests (no network)
```bash
cd ops/forecast-lab-watchdog && node --test test/
```
Covers eligibility at the 14-hour boundary, started and issued games, queued and stalled
runs, cooldown, the daily cap, stale and malformed artifacts, post-run coverage, missed-run
recovery, UTC and Eastern boundaries (including the spring clock change), retries, and
alert deduplication.

## Deployment (after approval)
1. Create a KV namespace; put its id in `wrangler.toml`.
2. `npx wrangler secret put GITHUB_TOKEN`, with the scoped token.
3. Run one pass with `DRY_RUN = "true"`; check the logged decision.
4. Set `DRY_RUN = "false"` and deploy with `npx wrangler deploy`.
5. Watch two days of logs before relying on it.

## Costs and limits
- Cloudflare Workers free plan: 100,000 requests a day and 1,000 KV writes a day. Use about 48 invocations and fewer than 200 requests a day.
- CPU: the free plan allows 10 ms of CPU per invocation. On Node 22 the two JSON parses take about 5 ms; the Worker's own CPU time is not yet measured on Cloudflare, so this is an estimate. If it is exceeded, move to the Workers Paid plan.
- GitHub: each dispatch is one API call. A run takes about a minute of Actions time, and most passes dispatch nothing.

## Rollback
Delete the Cron trigger or the Worker (`npx wrangler delete`). The workflow's own
cron, `workflow_run` and manual dispatch are untouched, so the system returns to its
previous behaviour. No repository change to revert.

## Pre-deployment audit (Phase 1)
- **Tests:** 31 mocked tests pass (`node --test test/`). Backend Forecast Lab and publisher regressions: 156 pass.
- **Artifact size and Contents API:** `forecast_lab.json` is 1,587,049 bytes and `game_forecasts.json` is 807,130 bytes. The raw media type returned the full file for the 1.59 MB file, so files above the 1 MB JSON limit are read correctly.
- **Dry run:** makes no GitHub writes and no KV writes, including alerts. Its reads count against API rate limits only, not dispatch quotas.
- **Stale artifacts:** a stale schedule or projections file warns but never blocks recovery. The publisher still refuses a schedule more than 30 hours stale and fails closed.
- **Dispatch safety:** the attempt is recorded before GitHub is called. A dispatch is never retried, so an ambiguous 5xx cannot produce a second dispatch.
- **Imminent tip-off:** a game less than 10 minutes away is not a reason to dispatch.
- **Expired credentials:** a 401 stops the pass with no dispatch and no state change. The Worker logs it, but cannot send an alert without a valid token.

### Known risks
- **Overlapping passes:** KV is eventually consistent. Two passes running at the same moment can both dispatch, as shown by a local test. Cron passes are 30 minutes apart, so this needs a stalled invocation. Even then, the workflow's concurrency group queues the second run, and the publisher's write-once rule makes it harmless. A Durable Object would remove the race if it ever matters.
- **Cloudflare CPU:** not yet measured on Cloudflare. This is a pending deployment gate: deploy with `DRY_RUN = "true"` first, then read the CPU time in the Worker logs. If it exceeds the free limit of 10 ms, move to the paid plan.
- **Platform outages:** if GitHub or Cloudflare is down, the Worker cannot dispatch or alert. The workflow's own schedule remains the fallback.
- **Credentials:** the token must be scoped to this repository and rotated. Expiry shows up only as failed passes in the Worker logs.

### Deployment gate
Before setting `DRY_RUN = "false"`: replace the KV `id` in `wrangler.toml`, store the token with `wrangler secret put GITHUB_TOKEN`, run at least one dry-run pass, and record its CPU time.
