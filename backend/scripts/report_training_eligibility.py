"""Training-eligibility report for player models, from a read-only warehouse.

    python -m backend.scripts.report_training_eligibility --read-only PATH \
        [--json OUT.json] [--markdown OUT.md]

Applies `player_eligibility` and `player_features` to every stored player
row and reports eligible samples by target, exclusions by reason code, and
coverage. Opens the file immutable and query-only; writes nothing to it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend/scripts"))

from backend.services.data import player_eligibility as pe  # noqa: E402
from backend.services.data import player_features as pf  # noqa: E402
import validate_warehouse_integrity as v  # noqa: E402

SEASON_TYPES = {2: "regular", 3: "playoffs", 5: "play-in"}


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def build_report(path: Path, manifest: Dict[str, Any], specs) -> Dict[str, Any]:
    warehouse = v.open_read_only(path)
    conn = warehouse.conn
    try:
        observations = pe.load_observations(conn)
        ctx = pe.build_context(conn, manifest, specs)
        verdicts = pe.evaluate_rows(observations, ctx)
        unknown = pe.unknown_appearances(observations, ctx)
        home = {str(r["game_id"]): int(r["home_team_id"]) for r in conn.execute("SELECT game_id, home_team_id FROM games")}
    finally:
        conn.close()
    samples = pf.build_features(verdicts, home, unknown)
    by_key = {(s.game_id, s.athlete_id): s for s in samples}
    reasons = {(e["game_id"], e["team_espn_id"]): e["reason"] for e in manifest["reconciliation_exceptions"]}

    targets: Dict[str, Any] = {}
    for t in pe.TARGETS:
        excluded = Counter(code for vd in verdicts for code in vd.reasons.get(t, []))
        eligible = [vd for vd in verdicts if vd.eligible(t)]
        with_window = {}
        for n in pf.WINDOWS:
            ok = [vd for vd in eligible
                  if (s := by_key.get((vd.observation.game_id, vd.observation.athlete_id))) and s.window_ok(n)]
            with_window[f"L{n}"] = len(ok)
        targets[t] = {"eligible_rows": len(eligible), "excluded_rows": len(verdicts) - len(eligible),
                      "excluded_by_reason": dict(sorted(excluded.items())),
                      "eligible_with_full_window": with_window}

    windows = {}
    for n in pf.WINDOWS:
        c = Counter(code for s in samples for code in s.window_reasons[n])
        windows[f"L{n}"] = {"samples": len(samples), "ok": sum(s.window_ok(n) for s in samples),
                            "flagged_by_reason": dict(sorted(c.items()))}

    seasons = defaultdict(lambda: {"rows": 0, "played": 0, "dnp": 0, "first": None, "last": None})
    for o in observations:
        k = f"{o.season} {SEASON_TYPES.get(o.season_type, o.season_type)}"
        d = seasons[k]
        d["rows"] += 1
        d["played" if not o.did_not_play else "dnp"] += 1
        d["first"] = min(d["first"] or o.date_utc, o.date_utc)
        d["last"] = max(d["last"] or o.date_utc, o.date_utc)

    played = [o for o in observations if not o.did_not_play and o.franchise_game]
    minutes = {"played_rows": len(played),
               "null": sum(o.minutes is None for o in played),
               "zero_verified": sum(o.minutes == 0 and f"{o.game_id}:{o.athlete_id}:{o.source_hash}" in ctx.zero_minute_baseline for o in played),
               "zero_unverified": sum(o.minutes == 0 and f"{o.game_id}:{o.athlete_id}:{o.source_hash}" not in ctx.zero_minute_baseline for o in played),
               "positive": sum((o.minutes or 0) > 0 for o in played)}

    def impact(match) -> Dict[str, Any]:
        rows = [vd for vd in verdicts if match(vd)]
        keys = {(vd.observation.game_id, vd.observation.athlete_id) for vd in rows}
        athletes = {vd.observation.athlete_id for vd in rows if not vd.usable_history}
        contaminated = {n: sum(1 for s in samples if s.athlete_id in athletes and pe.FEATURE_WINDOW_UNUSABLE in s.window_reasons[n]) for n in pf.WINDOWS}
        return {"rows": len(keys), "value_targets_excluded": sum(not vd.eligible("pts") for vd in rows),
                "team_games": len({(vd.observation.game_id, vd.observation.team_espn_id) for vd in rows}),
                "later_samples_with_unusable_window": {f"L{n}": c for n, c in contaminated.items()}}

    status_of = lambda vd: reasons.get((vd.observation.game_id, vd.observation.team_espn_id))
    olbrich = pe.IDENTITY_OMISSION_ATHLETES[("4", "Olbrich")]
    report = {
        "warehouse_sha256": file_sha256(path),
        "total_observations": len(observations),
        "franchise_observations": sum(o.franchise_game for o in observations),
        "date_range": [min(o.date_utc for o in observations), max(o.date_utc for o in observations)],
        "seasons": dict(sorted(seasons.items())),
        "participation": {"played": len(played), "dnp": sum(o.did_not_play and o.franchise_game for o in observations)},
        "minutes": minutes,
        "targets": targets,
        "feature_windows": windows,
        "team_game_status": dict(sorted(Counter(ctx.team_game_status.values()).items())),
        "impact": {
            "d2_pending_correction_rows": impact(lambda vd: pe.PENDING_CORRECTION in vd.reasons.get("pts", [])),
            "d2_team_sides": impact(lambda vd: status_of(vd) == "d2_pending_correction" and vd.team_game_status in pe.OPEN_EXPLAINED),
            "olbrich_team_sides": impact(lambda vd: status_of(vd) == "olbrich_unattributed_line" and vd.team_game_status in pe.OPEN_EXPLAINED),
            "provider_inconsistency_sides": impact(lambda vd: status_of(vd) == "espn_team_totals_inconsistent" and vd.team_game_status in pe.OPEN_EXPLAINED),
            "olbrich_own_samples_with_history_gap": {f"L{n}": sum(1 for s in samples if s.athlete_id == olbrich and pe.FEATURE_HISTORY_GAP in s.window_reasons[n]) for n in pf.WINDOWS},
            "unavailable_games": len(ctx.unavailable_games),
            "samples_with_history_gap": {f"L{n}": sum(1 for s in samples if pe.FEATURE_HISTORY_GAP in s.window_reasons[n]) for n in pf.WINDOWS},
        },
    }
    return report


def markdown(r: Dict[str, Any]) -> str:
    out = [f"# Player training eligibility\n",
           f"Warehouse `{r['warehouse_sha256']}`, {r['total_observations']:,} observations "
           f"({r['franchise_observations']:,} in franchise games), {r['date_range'][0][:10]} to {r['date_range'][1][:10]}.\n",
           "## Eligible rows by target\n", "| Target | Eligible | Excluded | With full L3 / L5 / L10 window | Excluded by reason |", "|---|---|---|---|---|"]
    for t, d in r["targets"].items():
        w = d["eligible_with_full_window"]
        out.append(f"| {t} | {d['eligible_rows']:,} | {d['excluded_rows']:,} | {w['L3']:,} / {w['L5']:,} / {w['L10']:,} | "
                   + ", ".join(f"{k} {n:,}" for k, n in d["excluded_by_reason"].items()) + " |")
    out += ["\n## Feature windows\n", "| Window | Samples | Usable | Flagged by reason |", "|---|---|---|---|"]
    for n, d in r["feature_windows"].items():
        out.append(f"| {n} | {d['samples']:,} | {d['ok']:,} | " + ", ".join(f"{k} {c:,}" for k, c in d["flagged_by_reason"].items()) + " |")
    out += ["\n## Coverage\n", "| Season | Rows | Played | DNP | First | Last |", "|---|---|---|---|---|---|"]
    for k, d in r["seasons"].items():
        out.append(f"| {k} | {d['rows']:,} | {d['played']:,} | {d['dnp']:,} | {d['first'][:10]} | {d['last'][:10]} |")
    m = r["minutes"]
    out.append(f"\nMinutes on {m['played_rows']:,} played franchise rows: {m['positive']:,} positive, "
               f"{m['zero_verified']} verified zero, {m['zero_unverified']} unverified zero, {m['null']} missing.\n")
    out += ["## Impact of unresolved cases\n", "```json", json.dumps(r["impact"], indent=2), "```", ""]
    return "\n".join(out)


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--read-only", type=Path, required=True)
    p.add_argument("--manifest", type=Path, default=v.COVERAGE_MANIFEST)
    p.add_argument("--json", type=Path)
    p.add_argument("--markdown", type=Path)
    args = p.parse_args(argv)
    report = build_report(args.read_only, json.loads(args.manifest.read_text()), pe.load_correction_specs())
    text = json.dumps(report, indent=2)
    if args.json:
        args.json.write_text(text + "\n")
    if args.markdown:
        args.markdown.write_text(markdown(report))
    print(text if not (args.json or args.markdown) else markdown(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
