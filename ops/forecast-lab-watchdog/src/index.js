// Cloudflare Worker: an independent scheduler for the Forecast Lab workflow.
// It reads two committed artifacts, decides, and dispatches the existing workflow only when needed.
// It never writes to the repository and never touches forecasting code or data.

import { decide, verifyCoverage } from './decide.js'

const API = 'https://api.github.com'
const WORKFLOW = 'forecast_lab.yml'
const ALERT_DEDUPE_MS = 6 * 3_600_000

const log = (event, fields = {}) => console.log(JSON.stringify({ event, at: new Date().toISOString(), ...fields }))

/** One GitHub REST call, bounded to two attempts with a short backoff. */
async function gh(env, fetchFn, method, path, { body, raw = false, retry = true } = {}) {
  const headers = {
    Authorization: `Bearer ${env.GITHUB_TOKEN}`,
    Accept: raw ? 'application/vnd.github.raw+json' : 'application/vnd.github+json',
    'X-GitHub-Api-Version': '2022-11-28',
    'User-Agent': 'forecast-lab-watchdog',
  }
  if (body) headers['Content-Type'] = 'application/json'
  let last
  // A dispatch is not idempotent: a 5xx may mean GitHub accepted it, so it is never retried.
  for (let attempt = 1; attempt <= (retry ? 2 : 1); attempt += 1) {
    const res = await fetchFn(`${API}${path}`, { method, headers, body: body ? JSON.stringify(body) : undefined })
    if (res.ok) return raw ? res.text() : res.status === 204 ? null : res.json()
    last = res.status
    if (res.status < 500 && res.status !== 429) break
    await new Promise((r) => setTimeout(r, 2000))
  }
  throw new Error(`GitHub ${method} ${path} failed: ${last}`)
}

const repo = (env) => `/repos/${env.REPO_OWNER}/${env.REPO_NAME}`
const contents = async (env, fetchFn, file) => JSON.parse(await gh(env, fetchFn, 'GET', `${repo(env)}/contents/${file}?ref=${env.BRANCH}`, { raw: true }))

async function activeRuns(env, fetchFn) {
  const out = []
  for (const status of ['queued', 'in_progress']) {
    const data = await gh(env, fetchFn, 'GET', `${repo(env)}/actions/workflows/${WORKFLOW}/runs?status=${status}&per_page=20`)
    out.push(...(data.workflow_runs ?? []).map((r) => ({ id: r.id, status: r.status, created_at: r.created_at, started_at: r.run_started_at ?? r.created_at })))
  }
  return { active: out }
}

async function readState(env) {
  const raw = await env.STATE.get('state', 'json')
  return raw ?? { lastDispatchAt: null, dispatchesAt: [], lastRunId: null }
}

async function alertOnce(env, fetchFn, state, key, message, dryRun, now) {
  const sent = (state.alerts ??= {})[key]
  if (sent && now - sent < ALERT_DEDUPE_MS) return log('alert_suppressed', { key })
  log('alert', { key, message, dryRun })
  state.alerts[key] = now
  if (dryRun) return
  await gh(env, fetchFn, 'POST', `${repo(env)}/issues`, {
    body: { title: `Forecast Lab watchdog: ${key}`, body: `${message}\n\nSent by the Forecast Lab watchdog at ${new Date().toISOString()}. Dedupe window 6 hours.` },
  })
}

/** One pass: the same entry point for the cron trigger and for tests. */
export async function runOnce(env, fetchFn = fetch, now = Date.now()) {
  const dryRun = env.DRY_RUN === 'true'
  const state = await readState(env)
  state.alerts ??= {}
  const [schedule, projections, runs] = await Promise.all([
    contents(env, fetchFn, 'backend/data/predictions/game_forecasts.json'),
    contents(env, fetchFn, 'backend/data/courtgeek/forecast_lab.json'),
    activeRuns(env, fetchFn),
  ])

  // Post-run check: a completed run is judged by its output, not its status.
  if (state.lastRunId) {
    const run = await gh(env, fetchFn, 'GET', `${repo(env)}/actions/runs/${state.lastRunId}`)
    if (run.status === 'completed') {
      const missing = verifyCoverage({ now, schedule, projections })
      if (missing.length) await alertOnce(env, fetchFn, state, 'coverage-missing', `After run ${state.lastRunId} (${run.conclusion}), still without projections: ${missing.map((g) => g.label).join(', ')}`, dryRun, now)
      state.lastRunId = null
    }
  }

  const plan = decide({ now, schedule, projections, runs, state })
  log('decision', { action: plan.action, reason: plan.reason, missing: plan.missing.map((g) => g.id), active: runs.active.length, dryRun })
  for (const a of plan.alerts) await alertOnce(env, fetchFn, state, a.key, a.message, dryRun, now)

  if (plan.action === 'dispatch' && !dryRun) {
    // Record the attempt before calling GitHub, so a lost response or a failed write
    // still holds the cooldown and the daily cap.
    state.lastDispatchAt = now
    state.dispatchesAt = [...(state.dispatchesAt ?? []).filter((t) => now - t < 24 * 3_600_000), now]
    state.pendingDispatch = true
    await env.STATE.put('state', JSON.stringify(state))
    await gh(env, fetchFn, 'POST', `${repo(env)}/actions/workflows/${WORKFLOW}/dispatches`, { body: { ref: env.BRANCH }, retry: false })
    log('dispatched', { missing: plan.missing.map((g) => g.id) })
  }
  if (state.pendingDispatch && !dryRun) {
    const latest = (await activeRuns(env, fetchFn)).active[0] ?? null
    if (latest) { state.lastRunId = latest.id; state.pendingDispatch = false }
  }
  if (!dryRun) await env.STATE.put('state', JSON.stringify(state))
  return plan
}

export default {
  async scheduled(_event, env, ctx) {
    ctx.waitUntil(runOnce(env).catch((err) => log('error', { message: String(err.message ?? err) })))
  },
  async fetch(request, env) {
    // A manual health check. Read-only; it never dispatches.
    if (new URL(request.url).pathname !== '/health') return new Response('not found', { status: 404 })
    const dryRun = env.DRY_RUN === 'true'
    return Response.json({ ok: true, dryRun })
  },
}
