"""Sealing the top-up record: `TeamGameFinding` must survive into it as data. Offline, synthetic.

The top-up record is sealed by canonicalising it with `json.dumps`, and it embeds
`base_validation` / `final_validation`, which carry `team_game_findings` as
`TeamGameFinding` dataclasses. Embedding the objects raised TypeError from inside
`warehouse_topup.topup`, *after* the top-up and its own validation had already succeeded, so a
topped-up warehouse carrying any team-game finding could not be sealed at all -- which took the
whole pregame top-up-and-infer path down with it.

`backend/tests/test_warehouse_publish.py` guards the same bug in the release publisher.
"""
from __future__ import annotations

import inspect
import json

from backend.scripts.validate_warehouse_integrity import TeamGameFinding
from backend.services.research import forecast_quarantine as fq
from backend.services.research import warehouse_topup as wt

FINDING = TeamGameFinding(game_id="401704652", team_espn_id="22",
                          classification="mismatched",      # one of fq.FAILING, so it really quarantines
                          differences={"reb": {"players": 48.0, "team": 41.0}},
                          reason="espn_team_totals_inconsistent")
AS_DICT = {"game_id": "401704652", "team_espn_id": "22",
           "classification": "mismatched",
           "differences": {"reb": {"players": 48.0, "team": 41.0}},
           "reason": "espn_team_totals_inconsistent"}


def test_plain_converts_a_finding_and_keeps_every_field():
    assert wt.plain(FINDING) == AS_DICT


def test_plain_reaches_findings_nested_where_the_record_puts_them():
    record = {"final_validation": {"ok": True, "integrity_failures": [], "team_game_findings": [FINDING]}}
    assert wt.plain(record)["final_validation"]["team_game_findings"] == [AS_DICT]


def test_plain_is_the_identity_on_plain_json_so_no_sealed_hash_moves():
    """`payload_sha` also seals raw ESPN payloads. Those must hash exactly as before."""
    import hashlib

    payload = {"b": [1, 2.5, None, "x"], "a": {"n": True}}
    assert wt.plain(payload) == payload
    before = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    assert wt.payload_sha(payload) == before


def test_payload_sha_seals_a_record_holding_a_finding():
    record = {"label": wt.LABEL, "final_validation": {"ok": True, "team_game_findings": [FINDING]}}
    sealed = wt.payload_sha(record)                      # used to raise TypeError
    assert len(sealed) == 64
    # The seal is over the plain form, so an equal record built from dicts seals identically.
    assert sealed == wt.payload_sha({"label": wt.LABEL,
                                     "final_validation": {"ok": True, "team_game_findings": [AS_DICT]}})


def test_validate_still_hands_the_dataclasses_to_its_in_process_consumers():
    """The conversion belongs at the serialising boundary, never in `validate`.

    `forecast_quarantine._failing_triples` reads findings by attribute. Plainify them inside
    `validate` and the quarantine silently finds nothing to quarantine -- a contaminated game
    would then be forecast from rather than abstained on. This asserts the failure mode directly,
    so the shortcut cannot be taken later by accident.
    """
    assert fq.from_findings([FINDING]).triples, "a failing finding must quarantine something"
    assert not fq.from_findings([AS_DICT]).triples, "dicts are invisible to the quarantine"
    assert "plain(" not in inspect.getsource(wt.validate)
