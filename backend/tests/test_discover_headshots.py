"""Headshot discovery and approval. Recorded Wikidata/Commons responses; no network."""

from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from pathlib import Path

from backend.scripts.discover_headshots import (
    approved, classify_licence, outstanding, discover, install_approved, registry_entry,
)

FIXTURES = Path(__file__).parent / "fixtures"
SPARQL = json.loads((FIXTURES / "wikidata_p3685_pilot.json").read_text())
COMMONS = json.loads((FIXTURES / "commons_imageinfo_pilot.json").read_text())
NOW = datetime(2026, 11, 7, 12, tzinfo=timezone.utc)
PILOT = ["1966", "3975", "4065648", "3945274", "3032977", "3112335", "4278073", "5104157", "2490149", "4594268"]


def fetch(url, params):
    return SPARQL if "sparql" in url else COMMONS


def run(ids=PILOT, sparql=SPARQL, names=None):
    return discover(ids, names or {"1966": "LeBron James"}, lambda u, p: sparql if "sparql" in u else COMMONS, NOW)


def approve(candidate, licence_terms=False):
    for field in ("copyright_review", "likeness_review", "approval"):
        candidate[field] = {"status": "approved", "reviewer": "Reviewer Name", "reviewed_at": "2026-11-08T00:00:00Z", "notes": "ok"}
    candidate["approval"]["display_contexts"] = ["team-roster", "game-roster"]
    if licence_terms:
        candidate["copyright_review"]["licence_terms_accepted"] = True
    return candidate


def test_identity_is_the_exact_espn_id_from_p3685_never_a_name():
    out = run()
    lebron = out["athletes"]["1966"]
    assert lebron["identity_evidence"] == {"property": "P3685", "value": "1966", "wikidata_item": "Q36159",
                                           "wikidata_url": "https://www.wikidata.org/wiki/Q36159"}
    # A name hint that points at someone else changes nothing: matching is by id.
    assert run(names={"1966": "Stephen Curry"})["athletes"]["1966"]["identity_evidence"]["wikidata_item"] == "Q36159"
    # An id Wikidata does not carry is rejected, not guessed.
    assert run(ids=["999999999"])["athletes"]["999999999"]["status"] == "rejected"


def test_an_espn_id_on_two_wikidata_items_is_ambiguous_and_rejected():
    dup = copy.deepcopy(SPARQL)
    row = next(b for b in dup["results"]["bindings"] if b["espn"]["value"] == "1966")
    dup["results"]["bindings"].append({**row, "item": {"type": "uri", "value": "http://www.wikidata.org/entity/Q1"}})
    athlete = run(sparql=dup)["athletes"]["1966"]
    assert athlete["status"] == "rejected" and "ambiguous" in athlete["reason"] and athlete["candidates"] == []


def test_pilot_metadata_is_recorded_and_every_candidate_is_pending():
    out = run()
    assert len(out["athletes"]) == 10
    for athlete in out["athletes"].values():
        assert athlete["status"] == "pending_review"
        for c in athlete["candidates"]:
            assert c["file_page"].startswith("https://commons.wikimedia.org/wiki/File:")
            assert c["license"] and c["author"]
            assert all(c[f]["status"] == "pending" for f in ("copyright_review", "likeness_review", "approval"))
            assert not approved(c)
    assert out["athletes"]["1966"]["candidates"][0]["classification"] == "eligible"
    assert out["athletes"]["3975"]["candidates"][0]["classification"] == "needs_licence_review"  # CC BY-SA
    assert "personality" in out["athletes"]["3945274"]["candidates"][0]["reason"]


def test_licence_classification_rejects_missing_unsupported_and_unattributable():
    ext = lambda **kv: {"extmetadata": {k: {"value": v} for k, v in kv.items()}}
    assert classify_licence(ext())["classification"] == "rejected"
    assert classify_licence(ext(LicenseShortName="CC BY-NC 2.0", Artist="A", LicenseUrl="https://x"))["classification"] == "rejected"
    assert classify_licence(ext(LicenseShortName="CC BY 4.0", LicenseUrl="https://x"))["classification"] == "rejected"  # no author
    assert classify_licence(ext(LicenseShortName="Fair use"))["classification"] == "rejected"
    assert classify_licence(ext(LicenseShortName="CC0"))["classification"] == "eligible"
    assert classify_licence(ext(LicenseShortName="CC BY 4.0", Artist="<a href='x'>Jane</a>", LicenseUrl="https://x"))["author"] == "Jane"


def test_reruns_keep_human_reviews_for_the_same_file():
    first = run()
    approve(first["athletes"]["1966"]["candidates"][0])
    again = discover(PILOT, {}, fetch, NOW, previous=first)
    assert approved(again["athletes"]["1966"]["candidates"][0])


def test_install_needs_all_three_named_approvals_and_licence_terms_for_share_alike(tmp_path):
    out = run()
    downloads = []

    def download(url):
        downloads.append(url)
        return b"jpeg"
    assert install_approved(out, download, tmp_path) == [] and downloads == []

    partial = out["athletes"]["1966"]["candidates"][0]
    approve(partial)
    partial["likeness_review"] = {"status": "pending", "reviewer": None, "reviewed_at": None}
    assert install_approved(out, download, tmp_path) == []

    approve(partial)
    unnamed = out["athletes"]["4065648"]["candidates"][0]
    approve(unnamed)["approval"]["reviewer"] = "  "
    sa = out["athletes"]["3975"]["candidates"][0]
    approve(sa)  # share-alike without licence_terms_accepted
    entries = install_approved(out, download, tmp_path)
    assert [e["subject"]["id"] for e in entries] == ["1966"]
    assert downloads == [partial["thumb_url"]]
    assert (tmp_path / "1966.jpg").read_bytes() == b"jpeg"

    approve(sa, licence_terms=True)
    assert {e["subject"]["id"] for e in install_approved(out, download, tmp_path)} == {"1966", "3975"}


def test_registry_entries_meet_the_frontend_permission_contract_and_carry_attribution():
    c = approve(run()["athletes"]["1966"]["candidates"][0])
    e = registry_entry("1966", c, "/athletes/espn/1966.jpg")
    assert e["subject"] == {"provider": "espn", "id": "1966"} and e["src"] == "/athletes/espn/1966.jpg"
    assert e["permission"]["status"] == "permitted" and e["permission"]["reference"] == c["file_page"]
    assert e["provenance"]["sourceUrl"].startswith("https://")
    assert e["attribution"] == {"author": "Erik Drost", "license": "CC BY 2.0", "licenseUrl": c["license_url"], "sourceUrl": c["file_page"]}


def test_withdrawing_an_approval_removes_the_registry_entry_and_the_served_file(tmp_path):
    out = run()
    lebron = approve(out["athletes"]["1966"]["candidates"][0])
    approve(out["athletes"]["4065648"]["candidates"][0])
    install_approved(out, lambda url: b"jpeg", tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["1966.jpg", "4065648.jpg"]

    lebron["likeness_review"]["status"] = "pending"  # withdrawn on any one of the three counts
    entries = install_approved(out, lambda url: b"jpeg", tmp_path)
    assert [e["subject"]["id"] for e in entries] == ["4065648"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["4065648.jpg"]

    out["athletes"]["4065648"]["candidates"][0]["approval"]["status"] = "withdrawn"
    assert install_approved(out, lambda url: b"jpeg", tmp_path) == []
    assert list(tmp_path.iterdir()) == []


def test_lebron_pilot_is_blocked_until_humans_complete_every_record_including_display_contexts(tmp_path):
    out = run()
    lebron = out["athletes"]["1966"]["candidates"][0]
    blocking = outstanding(lebron)
    assert "copyright_review.status is 'pending', not 'approved'" in blocking
    assert "likeness_review.reviewer not named" in blocking
    assert any(b.startswith("approval.display_contexts not set") for b in blocking)
    assert install_approved(out, lambda url: b"jpeg", tmp_path) == []

    approve(lebron)
    del lebron["approval"]["display_contexts"]
    assert install_approved(out, lambda url: b"jpeg", tmp_path) == []
    lebron["approval"]["display_contexts"] = ["team-roster", "everywhere"]
    assert install_approved(out, lambda url: b"jpeg", tmp_path) == []
    lebron["approval"]["reviewed_at"] = "yesterday"
    lebron["approval"]["display_contexts"] = ["team-roster", "game-roster"]
    assert install_approved(out, lambda url: b"jpeg", tmp_path) == []

    lebron["approval"]["reviewed_at"] = "2026-11-08T00:00:00Z"
    [entry] = install_approved(out, lambda url: b"jpeg", tmp_path)
    assert entry["displayContexts"] == ["team-roster", "game-roster"]
    assert "player-profile" not in entry["displayContexts"]
