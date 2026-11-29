"""The generator's interval wiring: provenance, and no cell built without an interval block.

`research_beta_forecast` has no fixture-driven test of its own -- it is exercised end to end
through `publish_forecast_lab` -- so what is pinned here is the wiring that would otherwise be
easy to half-do: that the artifact records what the bounds are and where they came from, and that
every cell the generator builds says either what its bounds are or why it has none.
"""
from __future__ import annotations

import ast
import inspect
from pathlib import Path

from backend.scripts import research_beta_forecast as rbf
from backend.services.research import beta_forecast as bf
from backend.services.research import pregame_inference as pi

FROZEN = {"intervals": {"method": pi.INTERVAL_METHOD,
                        "calibration_version": pi.INTERVAL_CALIBRATION_VERSION,
                        "artifact": "player_uncertainty/step8d2-8d54345b/intervals.json",
                        "artifact_sha256": "a" * 64,
                        "prospective_protocol_sha256": "b" * 64,
                        "postprocessing": pi.INTERVAL_POSTPROCESSING,
                        "offsets": {}}}


class TestProvenance:
    def test_the_artifact_records_the_method_target_and_hashes_once(self):
        p = rbf.interval_provenance(FROZEN)
        assert p["status"] == "available"
        assert p["method"] == "frozen_val_early_abs_conformal"
        assert p["calibration_version"] == "step8d2-8d54345b"
        assert p["artifact_sha256"] == "a" * 64
        assert p["prospective_protocol_sha256"] == "b" * 64
        assert p["levels"] == ["0.5", "0.8", "0.9"]
        assert p["stats"] == ["minutes", "pts", "reb", "ast"]
        # the target the offsets were fitted against, and the clipping applied after
        assert "8C.1 L1 median" in p["target_definition"] and "8C.2" in p["target_definition"]
        assert "Not multiplied by P(play)" in p["target_definition"]
        assert "lower = max(point - q, 0)" in p["postprocessing"]
        # no unconditional interval was ever validated, and the artifact says so
        assert p["unconditional"]["status"] == "unavailable"

    def test_the_coverage_claim_is_nominal_and_denies_accuracy(self):
        claim = rbf.interval_provenance(FROZEN)["coverage_claim"]
        assert claim == bf.INTERVAL_NOTICE
        assert "nominal coverage only, not guaranteed accuracy" in claim
        assert "INCONCLUSIVE" in claim

    def test_a_run_without_the_frozen_calibration_says_so_instead(self):
        p = rbf.interval_provenance({})
        assert p == {"status": "unavailable",
                     "reason": "the frozen 8D.2 interval calibration was not loaded for this run"}


class TestEveryCellCarriesABlock:
    def test_a_player_with_no_usable_history_still_says_why_it_has_no_bounds(self):
        """The early return is the one path that builds cells before any prediction exists."""
        game = {"game_id": "401", "home": 1, "away": 2, "tipoff": None}
        out = rbf._player(None, FROZEN, None, game, 1, 2, {"athlete_id": "a1", "name": "One"},
                          {1: "AAA", 2: "BBB"}, {}, None, None, None)
        assert out["reasons"] and out["reasons"][0].startswith("no_history:")
        for cell in [out["minutes"]] + [out["stats"][s] for s in bf.STATS]:
            assert cell["value"] is None and cell["reason"]
            assert cell["intervals"]["status"] == "abstained"
            assert cell["intervals"]["reason"] == "no_conditional_prediction"
            assert bf.intervals_well_formed(cell["intervals"])

    def test_no_cell_is_built_without_an_interval_block(self):
        """A `stat_cell` left on two arguments would publish a v2 cell that claims nothing.

        Read off the source rather than a run: the generator's other branches need a warehouse,
        the frozen boosters and a slate, and this is the property that must hold in all of them.
        """
        tree = ast.parse(Path(inspect.getfile(rbf)).read_text())
        calls = [n for n in ast.walk(tree)
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                 and n.func.attr == "stat_cell"]
        assert calls, "the generator builds its cells with bf.stat_cell"
        assert all(len(c.args) == 3 for c in calls), \
            "every bf.stat_cell call passes an interval block, even an abstaining one"
