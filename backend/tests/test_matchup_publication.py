"""The published head-to-head pairings must say what they actually assume."""
import json
from pathlib import Path

from backend.scripts.build_history import MATCHUP_NOTE

ARTIFACT = Path(__file__).resolve().parents[1] / "data/history/matchups.json"


def test_note_does_not_claim_a_neutral_court_or_neutral_rest():
    note = MATCHUP_NOTE.lower()
    assert "neutral" not in note
    assert "home-court advantage" in note
    assert "rest can differ" in note
    assert "injuries are not inputs" in note


def test_committed_artifact_carries_the_note_and_covers_every_ordered_pair():
    doc = json.loads(ARTIFACT.read_text())
    assert doc["note"] == MATCHUP_NOTE
    teams = {t["abbreviation"] for t in doc["teams"]}
    pairs = {(m["home"], m["away"]): m["p_home"] for m in doc["matchups"]}
    assert len(teams) == 30 == len(doc["elo"])
    assert len(doc["matchups"]) == 870 == len(pairs)
    assert set(pairs) == {(h, a) for h in teams for a in teams if h != a}
    assert all(0 < p < 1 for p in pairs.values())


def test_committed_pairings_carry_the_home_advantage_the_note_describes():
    pairs = {(m["home"], m["away"]): m["p_home"]
             for m in json.loads(ARTIFACT.read_text())["matchups"]}
    assert all(p + pairs[(away, home)] > 1 for (home, away), p in pairs.items())
