"""Score archived pregame Forecast Lab estimates against final ESPN box scores. RESEARCH_ONLY.

    python -m backend.scripts.evaluate_forecast_lab --warehouse backend/data/warehouse.sqlite

Reads the write-once snapshots under `backend/data/courtgeek/forecast_lab/snapshots/` and nothing
else: no model is loaded, no prediction is regenerated, and no file is written. A single slate can
never validate a model, and this prints no accuracy claim, no confidence level and no verdict.

What is scored, and what is not:

  * **Pregame only.** A game whose issuance is `late_issued_historical_data_estimate` is excluded;
    so is any game whose recorded issue time is not strictly before its scheduled tip-off, which
    would mean the archive disagrees with itself.
  * **Shown cells only.** A withheld statistic carries no number and is counted as coverage lost,
    never as a zero.
  * **Final games only.** `games` holds results; a game absent from it has not finished, and is
    reported as pending rather than scored.
  * **Played, verified lines only.** A DNP row and a row with a null statistic are excluded with
    their reason. Zero minutes with a real line is kept — the player played.
  * **Issued once, scored once.** A game appearing in more than one snapshot is scored from its
    earliest issuance; the later copies are reported as duplicates.

The 8B baseline is compared on the identical paired sample (`prospective_protocol.paired_keys`), so
a row missing from either side scores neither.
"""
from __future__ import annotations

import argparse
import gzip
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.services.research import beta_forecast as bf  # noqa: E402
from backend.services.research import prospective_protocol as pp  # noqa: E402

SNAPSHOTS = ROOT / "backend/data/courtgeek/forecast_lab/snapshots"
STATS = bf.STATS
Key = Tuple[str, str]  # (game_id, athlete_id)


class Refused(Exception):
    """The archive or the warehouse cannot be read as evidence."""


def load_snapshots(directory: Path) -> List[Dict[str, Any]]:
    """Every archived forecast, oldest issuance first. A snapshot that fails its own hash refuses."""
    docs = []
    for path in sorted(Path(directory).glob("*.json.gz")):
        doc = json.loads(gzip.decompress(path.read_bytes()))
        if not bf.verify(doc):
            raise Refused(f"snapshot does not verify: {path.name}")
        doc["_file"] = path.name
        docs.append(doc)
    return sorted(docs, key=lambda d: d["generated_at_utc"])


def pregame_games(docs: Sequence[Dict[str, Any]]) -> Tuple[Dict[str, Dict[str, Any]], List[Dict[str, str]]]:
    """Each game's earliest pregame issuance, plus everything the archive excludes and why."""
    games: Dict[str, Dict[str, Any]] = {}
    excluded: List[Dict[str, str]] = []
    for doc in docs:
        for g in doc["games"]:
            t = g["timing"]
            gid = g["game_id"]
            if t["mode"] != bf.PREGAME or not t["authentic_pregame"]:
                excluded.append({"game_id": gid, "snapshot": doc["_file"], "reason": "late_issued_estimate"})
                continue
            if not pp.parse(t["issued_at_utc"]) < pp.parse(t["scheduled_tipoff_utc"]):
                excluded.append({"game_id": gid, "snapshot": doc["_file"], "reason": "issued_at_not_before_tipoff"})
                continue
            if gid in games:
                kept, dropped = games[gid], g
                # Snapshots arrive oldest first, but never trust the file order over the archive's
                # own stamps: the earliest issuance is the one that scores.
                if pp.parse(t["issued_at_utc"]) < pp.parse(kept["timing"]["issued_at_utc"]):
                    kept, dropped = g, games[gid]
                    games[gid] = {**g, "snapshot": doc["_file"], "warehouse_sha256": doc["warehouse_sha256"]}
                excluded.append({"game_id": gid, "snapshot": dropped.get("snapshot", doc["_file"]),
                                 "reason": "duplicate_issuance",
                                 "issued_at_utc": dropped["timing"]["issued_at_utc"]})
                continue
            games[gid] = {**g, "snapshot": doc["_file"], "warehouse_sha256": doc["warehouse_sha256"]}
    return games, excluded


def final_games(conn: sqlite3.Connection, game_ids: Sequence[str]) -> Dict[str, str]:
    """Game ids present in `games` (results only), with their recorded date."""
    out: Dict[str, str] = {}
    for gid in game_ids:
        row = conn.execute("SELECT date_utc FROM games WHERE game_id = ?", (gid,)).fetchone()
        if row:
            out[gid] = str(row[0])
    return out


def observed_lines(conn: sqlite3.Connection, game_ids: Sequence[str]) -> Dict[Key, Dict[str, Any]]:
    """Final ESPN lines, keyed by (game_id, athlete_id). Provider-qualified: espn ids only."""
    out: Dict[Key, Dict[str, Any]] = {}
    for gid in game_ids:
        for row in conn.execute(
                "SELECT athlete_id, did_not_play, minutes, pts, reb, ast FROM courtgeek_player_games "
                "WHERE game_id = ? AND provider = 'espn'", (gid,)):
            aid, dnp, minutes, pts, reb, ast = row
            out[(gid, str(aid))] = {"did_not_play": bool(dnp), "minutes": minutes,
                                    "pts": pts, "reb": reb, "ast": ast}
    return out


def metrics(pred: Sequence[float], actual: Sequence[float]) -> Dict[str, Any]:
    """MAE, RMSE and bias (mean signed error: positive means the forecast ran high)."""
    p, a = np.asarray(pred, dtype=float), np.asarray(actual, dtype=float)
    if p.size == 0:
        return {"n": 0, "mae": None, "rmse": None, "bias": None}
    err = p - a
    return {"n": int(p.size), "mae": round(float(np.mean(np.abs(err))), 3),
            "rmse": round(float(np.sqrt(np.mean(err ** 2))), 3), "bias": round(float(np.mean(err)), 3)}


def evaluate(warehouse: Path, *, snapshots: Path = SNAPSHOTS) -> Dict[str, Any]:
    if not Path(warehouse).is_file():
        raise Refused(f"warehouse not found: {warehouse}")
    docs = load_snapshots(snapshots)
    issued, excluded_games = pregame_games(docs)

    conn = sqlite3.connect(f"file:{Path(warehouse).resolve()}?immutable=1", uri=True)
    try:
        finals = final_games(conn, list(issued))
        lines = observed_lines(conn, list(finals))
    finally:
        conn.close()

    # A game is evidence only once its player lines exist. `games` carries a final score, but the
    # per-player box score is loaded separately, so a game with no lines yet is still pending.
    with_lines = {gid for gid, _ in lines}
    pending = [{"game_id": gid, "fixture": g["fixture"], "tipoff_utc": g["tipoff_utc"],
                "issued_at_utc": g["timing"]["issued_at_utc"],
                "reason": "awaiting_box_scores" if gid in finals else "game_not_final"}
               for gid, g in sorted(issued.items()) if gid not in finals or gid not in with_lines]
    scoreable = {gid for gid in finals if gid in with_lines}

    # (stat, key) -> value, for the model, the 8B baseline and the observed result
    model: Dict[str, Dict[Key, Optional[float]]] = {s: {} for s in STATS}
    base: Dict[str, Dict[Key, Optional[float]]] = {s: {} for s in STATS}
    truth: Dict[str, Dict[Key, float]] = {s: {} for s in STATS}
    exclusions: Dict[str, int] = {}
    per_game: Dict[str, Dict[str, Any]] = {}
    cells_issued = 0

    def drop(reason: str) -> None:
        exclusions[reason] = exclusions.get(reason, 0) + 1

    for gid, g in sorted(issued.items()):
        if gid not in scoreable:
            continue
        tip = pp.parse(g["tipoff_utc"])
        if not pp.parse(g["timing"]["issued_at_utc"]) < tip:        # belt and braces: no look-ahead
            raise Refused(f"issued at or after tip-off for {gid}")
        game_keys: List[Key] = []
        for p in g["players"]:
            key: Key = (gid, p["athlete_id"])
            line = lines.get(key)
            shown = [s for s in STATS if p["stats"][s]["value"] is not None]
            cells_issued += len(shown)
            if not shown:
                drop("all_stats_withheld")
                continue
            if line is None:
                drop("no_box_score_line")
                continue
            if line["did_not_play"]:
                drop("did_not_play")
                continue
            for s in shown:
                if line[s] is None:
                    drop(f"null_observed_{s}")
                    continue
                model[s][key] = float(p["stats"][s]["value"])
                truth[s][key] = float(line[s])
                b = p.get("baseline_8b", {}).get(s)
                base[s][key] = None if b is None else float(b)
            game_keys.append(key)
        per_game[gid] = {"fixture": g["fixture"], "tipoff_utc": g["tipoff_utc"],
                         "issued_at_utc": g["timing"]["issued_at_utc"],
                         "minutes_before_tipoff": g["timing"]["minutes_before_tipoff"],
                         "snapshot": g["snapshot"], "players_scored": len(game_keys),
                         "stats": {s: metrics([model[s][k] for k in game_keys if k in model[s]],
                                              [truth[s][k] for k in game_keys if k in model[s]])
                                   for s in STATS}}

    overall: Dict[str, Any] = {}
    for s in STATS:
        keys = sorted(k for k in model[s] if k in truth[s])
        overall[s] = {"model": metrics([model[s][k] for k in keys], [truth[s][k] for k in keys])}
        # The identical eligible sample: a row scores for both pipelines or for neither.
        both = {k: v for k, v in model[s].items() if base[s].get(k) is not None and k in truth[s]}
        paired = pp.paired_keys(both, {k: base[s][k] for k in both})   # asserts the two sets match
        overall[s]["paired_sample"] = {
            "n": len(paired),
            "model_rows_without_baseline": len([k for k in keys if base[s].get(k) is None]),
            "model": metrics([model[s][k] for k in paired], [truth[s][k] for k in paired]),
            "baseline_8b": metrics([base[s][k] for k in paired], [truth[s][k] for k in paired]),
        }

    scored = len(per_game)
    return {
        "schema_version": "forecast-lab-evaluation-1",
        "label": bf.LABEL,
        "not_validated": ("Observed error on a small prospective sample. One slate validates nothing: "
                          "no accuracy claim, confidence level or verdict is made here."),
        "generated_at_utc": bf.snaps.iso(datetime.now(timezone.utc)),
        "snapshots_read": [d["_file"] for d in docs],
        "coverage": {"games_issued_pregame": len(issued), "games_final": len(finals),
                     "games_awaiting_box_scores": len(finals) - len(scoreable),
                     "games_scored": scored, "games_pending": len(pending),
                     "stat_cells_issued": cells_issued,
                     "stat_cells_scored": sum(overall[s]["model"]["n"] for s in STATS)},
        "pending_games": pending,
        "excluded_games": excluded_games,
        "excluded_cells": dict(sorted(exclusions.items())),
        "per_game": per_game,
        "overall": overall,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--warehouse", type=Path, required=True)
    a.add_argument("--snapshots", type=Path, default=SNAPSHOTS)
    args = a.parse_args(argv)
    try:
        out = evaluate(args.warehouse.expanduser(), snapshots=args.snapshots)
    except Refused as exc:
        print(json.dumps({"status": "refused", "reason": str(exc)}), file=sys.stderr)
        return 3
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
