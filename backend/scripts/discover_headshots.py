"""Find openly licensed player photos for human review, and install approved ones.

    python3 -m backend.scripts.discover_headshots discover --ids 1966 3975
    python3 -m backend.scripts.discover_headshots install-approved

**Discover** writes candidates to `backend/data/courtgeek/headshot_review.json`,
keyed by ESPN athlete id. Nothing is downloaded and every candidate is
`pending`. **Install** downloads only entries a human has approved on all three
counts and regenerates `src/data/athleteImages.json`, the registry the site's
`permittedAthleteImage` reads. Revoking an approval and re-running install
removes the photo from the registry and deletes its file from
`public/athletes/espn/`.

**Identity comes from ESPN's id only.** A player is matched through
Wikidata's "ESPN NBA player ID" property (P3685) with the exact ESPN athlete
id. Names are never used to approve anything, and an ESPN id that maps to more
than one Wikidata item is rejected as ambiguous.

**Licences are classified, never cleared.** Commons metadata decides whether
a file is even eligible for review:

* `eligible`: CC0, public domain, or CC BY (attribution) with an author,
  licence URL and source page all present.
* `needs_licence_review`: CC BY-SA and other free licences whose terms
  (share-alike) must be explicitly reviewed before use.
* `rejected`: missing, ambiguous, non-free or unverifiable licensing.

A free copyright licence covers the photograph, not the athlete's likeness.
Every candidate therefore carries a separate `likeness_review`, and install
requires `copyright_review`, `likeness_review` and `approval` all `approved`,
each with a named reviewer. No step here approves anything.

Free APIs only: Wikidata SPARQL and the Wikimedia Commons API.
"""

from __future__ import annotations

import argparse
import html
import json
import logging
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence
from urllib.parse import unquote

import httpx

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("discover_headshots")

ROOT = Path(__file__).resolve().parent.parent.parent
MANIFEST = ROOT / "backend" / "data" / "courtgeek" / "headshot_review.json"
REGISTRY = ROOT / "src" / "data" / "athleteImages.json"
PUBLIC = ROOT / "public" / "athletes" / "espn"
ROSTER = ROOT / "backend" / "data" / "courtgeek" / "roster_index.json"
SPARQL = "https://query.wikidata.org/sparql"
COMMONS = "https://commons.wikimedia.org/w/api.php"
USER_AGENT = "CourtGeek-headshot-discovery/0.1 (research tool; manual review)"
ESPN_PROPERTY = "P3685"
THUMB_WIDTH = 256
SCHEMA_VERSION = 1
REVIEW_FIELDS = ("copyright_review", "likeness_review", "approval")
# Must match DISPLAY_CONTEXTS in src/lib/athleteIdentity.ts. The final
# `approval` record lists where a photo may appear; nothing is implied.
# `player-profile` and `mvp-watchlist` sit beside sportsbook lines.
DISPLAY_CONTEXTS = ("team-roster", "game-roster", "player-profile", "mvp-watchlist", "today-props", "award-watchlist")

Fetch = Callable[[str, Dict[str, str]], Any]


def strip_html(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    text = html.unescape(re.sub(r"<[^>]+>", "", value)).strip()
    return re.sub(r"\s+", " ", text) or None


def file_title(commons_url: str) -> str:
    """`.../Special:FilePath/Foo%20Bar.jpg` -> `File:Foo Bar.jpg`."""
    return "File:" + unquote(commons_url.rsplit("/", 1)[1])


def wikidata_matches(espn_ids: Sequence[str], fetch: Fetch) -> Dict[str, List[Dict[str, str]]]:
    """ESPN id -> rows of {item, image?}, from P3685 only."""
    out: Dict[str, List[Dict[str, str]]] = {i: [] for i in espn_ids}
    for start in range(0, len(espn_ids), 50):
        values = " ".join(f'"{i}"' for i in espn_ids[start:start + 50])
        query = (f"SELECT ?item ?espn ?image WHERE {{ VALUES ?espn {{ {values} }} "
                 f"?item wdt:{ESPN_PROPERTY} ?espn . OPTIONAL {{ ?item wdt:P18 ?image }} }}")
        payload = fetch(SPARQL, {"query": query, "format": "json"})
        for b in payload.get("results", {}).get("bindings", []):
            espn = b.get("espn", {}).get("value")
            if espn in out:
                row = {"item": b["item"]["value"].rsplit("/", 1)[1]}
                if "image" in b:
                    row["image"] = b["image"]["value"]
                out[espn].append(row)
    return out


def commons_metadata(titles: Sequence[str], fetch: Fetch) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for start in range(0, len(titles), 50):
        payload = fetch(COMMONS, {"action": "query", "format": "json", "prop": "imageinfo",
                                  "iiprop": "url|extmetadata|mime", "iiurlwidth": str(THUMB_WIDTH),
                                  "titles": "|".join(titles[start:start + 50])})
        query = payload.get("query", {})
        names = {n["to"]: n["from"] for n in query.get("normalized", [])}
        for page in query.get("pages", {}).values():
            info = (page.get("imageinfo") or [None])[0]
            if info:
                out[names.get(page["title"], page["title"])] = info
                out[page["title"]] = info
    return out


def classify_licence(meta: Dict[str, Any]) -> Dict[str, Any]:
    """Licence facts from Commons extmetadata, and whether review may start."""
    ext = meta.get("extmetadata", {})
    get = lambda key: strip_html((ext.get(key) or {}).get("value"))
    short, url = get("LicenseShortName"), get("LicenseUrl")
    author, credit = get("Artist"), get("Credit")
    attribution_required = get("AttributionRequired") == "true"
    facts = {"license": short, "license_url": url, "author": author, "credit": credit,
             "attribution_required": attribution_required, "usage_terms": get("UsageTerms"),
             "restrictions": get("Restrictions")}
    norm = (short or "").lower().replace("-", " ")
    if not short:
        return {**facts, "classification": "rejected", "reason": "no licence recorded"}
    if get("Restrictions"):
        return {**facts, "classification": "needs_licence_review", "reason": f"restrictions: {get('Restrictions')}"}
    if norm.startswith("cc0") or norm in ("public domain", "pd"):
        return {**facts, "classification": "eligible", "reason": "public domain dedication"}
    if re.fullmatch(r"cc by \d(\.\d)?( [a-z]+)?", norm) and " sa" not in norm and " nc" not in norm and " nd" not in norm:
        missing = [k for k, v in (("author", author), ("license_url", url)) if not v]
        if missing:
            return {**facts, "classification": "rejected", "reason": f"attribution licence without {', '.join(missing)}"}
        return {**facts, "classification": "eligible", "reason": "attribution licence"}
    if re.fullmatch(r"cc by sa \d(\.\d)?( [a-z]+)?", norm):
        if not author or not url:
            return {**facts, "classification": "rejected", "reason": "share-alike licence without author or URL"}
        return {**facts, "classification": "needs_licence_review", "reason": "share-alike terms must be reviewed"}
    return {**facts, "classification": "rejected", "reason": f"licence not supported: {short}"}


def pending(field: str) -> Dict[str, Any]:
    return {"status": "pending", "reviewer": None, "reviewed_at": None, "notes": None}


def discover(espn_ids: Sequence[str], names: Dict[str, str], fetch: Fetch, now: datetime,
             previous: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    prev = (previous or {}).get("athletes", {})
    matches = wikidata_matches(list(espn_ids), fetch)
    titles = sorted({file_title(r["image"]) for rows in matches.values() for r in rows if "image" in r})
    meta = commons_metadata(titles, fetch) if titles else {}
    athletes: Dict[str, Any] = {}
    for espn_id in espn_ids:
        rows = matches.get(espn_id, [])
        items = sorted({r["item"] for r in rows})
        base = {"espn_athlete_id": espn_id, "name_hint": names.get(espn_id), "candidates": []}
        if not items:
            athletes[espn_id] = {**base, "status": "rejected", "reason": "no Wikidata item with this ESPN id (P3685)"}
            continue
        if len(items) > 1:
            athletes[espn_id] = {**base, "status": "rejected", "reason": f"ambiguous: ESPN id on {len(items)} Wikidata items",
                                 "identity_evidence": {"property": ESPN_PROPERTY, "value": espn_id, "wikidata_items": items}}
            continue
        evidence = {"property": ESPN_PROPERTY, "value": espn_id, "wikidata_item": items[0],
                    "wikidata_url": f"https://www.wikidata.org/wiki/{items[0]}"}
        candidates = []
        for title in sorted({file_title(r["image"]) for r in rows if "image" in r}):
            info = meta.get(title)
            if not info:
                candidates.append({"file": title, "classification": "rejected", "reason": "file metadata unavailable"})
                continue
            licence = classify_licence(info)
            candidate = {"file": title, "file_page": info.get("descriptionurl"), "image_url": info.get("url"),
                         "thumb_url": info.get("thumburl"), "mime": info.get("mime"), **licence}
            old = next((c for c in prev.get(espn_id, {}).get("candidates", []) if c.get("file") == title), None)
            for field in REVIEW_FIELDS:
                candidate[field] = (old or {}).get(field) or pending(field)
            candidates.append(candidate)
        reviewable = [c for c in candidates if c["classification"] != "rejected"]
        status = "pending_review" if reviewable else "rejected"
        reason = None if reviewable else ("no image on Wikidata" if not candidates else "no candidate with usable licensing")
        athletes[espn_id] = {**base, "status": status, "reason": reason, "identity_evidence": evidence, "candidates": candidates}
    return {"schema_version": SCHEMA_VERSION, "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "sources": ["wikidata:sparql", "commons:api"], "athletes": athletes}


def outstanding(candidate: Dict[str, Any]) -> List[str]:
    """Everything still blocking publication of this candidate; empty = installable."""
    if candidate.get("classification") == "rejected":
        return [f"licence rejected: {candidate.get('reason')}"]
    missing: List[str] = []
    for field in REVIEW_FIELDS:
        review = candidate.get(field) or {}
        if review.get("status") != "approved":
            missing.append(f"{field}.status is {review.get('status')!r}, not 'approved'")
        if not str(review.get("reviewer") or "").strip():
            missing.append(f"{field}.reviewer not named")
        if not _iso(review.get("reviewed_at")):
            missing.append(f"{field}.reviewed_at missing or not an ISO date")
    if candidate.get("classification") == "needs_licence_review" and (candidate.get("copyright_review") or {}).get("licence_terms_accepted") is not True:
        missing.append("copyright_review.licence_terms_accepted not true (share-alike/restricted)")
    contexts = (candidate.get("approval") or {}).get("display_contexts")
    if not isinstance(contexts, list) or not contexts:
        missing.append("approval.display_contexts not set (e.g. [\"team-roster\", \"game-roster\"])")
    elif any(c not in DISPLAY_CONTEXTS for c in contexts):
        missing.append(f"approval.display_contexts has unknown values; allowed: {', '.join(DISPLAY_CONTEXTS)}")
    if not (candidate.get("thumb_url") and candidate.get("file_page")):
        missing.append("thumb_url or file_page missing")
    return missing


def _iso(value: Any) -> bool:
    try:
        datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


def approved(candidate: Dict[str, Any]) -> bool:
    """All three reviews approved by a named reviewer, with display contexts chosen."""
    return not outstanding(candidate)


def registry_entry(espn_id: str, candidate: Dict[str, Any], src: str) -> Dict[str, Any]:
    review = candidate["approval"]
    return {
        "provider": "espn", "subject": {"provider": "espn", "id": espn_id}, "src": src,
        "provenance": {"sourceUrl": candidate["file_page"], "verifiedAt": review["reviewed_at"]},
        "permission": {"status": "permitted",
                       "basis": f"{candidate['license']} (Wikimedia Commons); likeness reviewed by {candidate['likeness_review']['reviewer']}",
                       "reference": candidate["file_page"], "verifiedAt": review["reviewed_at"]},
        "displayContexts": sorted(set(review["display_contexts"]), key=DISPLAY_CONTEXTS.index),
        "attribution": {"author": candidate.get("author"), "license": candidate["license"],
                        "licenseUrl": candidate.get("license_url"), "sourceUrl": candidate["file_page"]},
    }


def install_approved(manifest: Dict[str, Any], download: Callable[[str], bytes], public: Path = PUBLIC) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    for espn_id, athlete in sorted(manifest.get("athletes", {}).items()):
        chosen = [c for c in athlete.get("candidates", []) if approved(c)]
        for c in athlete.get("candidates", []):
            if c not in chosen and c.get("classification") != "rejected":
                logger.info("%s %s not published: %s", espn_id, c.get("file"), "; ".join(outstanding(c)))
        if len(chosen) != 1:
            if len(chosen) > 1:
                logger.warning("%s: more than one approved candidate; none installed", espn_id)
            continue
        candidate = chosen[0]
        ext = {"image/png": "png", "image/webp": "webp"}.get(candidate.get("mime") or "", "jpg")
        if candidate["thumb_url"].lower().endswith(".png"):
            ext = "png"
        public.mkdir(parents=True, exist_ok=True)
        path = public / f"{espn_id}.{ext}"
        path.write_bytes(download(candidate["thumb_url"]))
        entries.append(registry_entry(espn_id, candidate, f"/athletes/espn/{espn_id}.{ext}"))
    prune_assets(public, {Path(e["src"]).name for e in entries})
    return entries


def prune_assets(public: Path, keep: set) -> List[str]:
    """Delete every served photo that is no longer approved.

    A withdrawal must take the file off the site, not just out of the
    registry: anything in `public/athletes/espn/` is publicly served.
    """
    removed: List[str] = []
    if public.is_dir():
        for path in sorted(public.iterdir()):
            if path.is_file() and path.name not in keep:
                path.unlink()
                removed.append(path.name)
                logger.info("withdrawn: removed %s", path.name)
    return removed


def _client() -> httpx.Client:
    return httpx.Client(timeout=20, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    d = sub.add_parser("discover")
    d.add_argument("--ids", nargs="+", required=True, help="ESPN athlete ids (explicit; no bulk mode)")
    d.add_argument("--manifest", default=str(MANIFEST))
    i = sub.add_parser("install-approved")
    i.add_argument("--manifest", default=str(MANIFEST))
    i.add_argument("--registry", default=str(REGISTRY))
    args = parser.parse_args(argv)
    manifest_path = Path(args.manifest)
    previous = json.loads(manifest_path.read_text()) if manifest_path.exists() else None

    if args.command == "discover":
        roster = json.loads(ROSTER.read_text())
        names = {row[0]: row[1] for row in roster["players"]}
        with _client() as client:
            def fetch(url: str, params: Dict[str, str]) -> Any:
                response = client.get(url, params=params)
                response.raise_for_status()
                return response.json()
            out = discover(args.ids, names, fetch, datetime.now(timezone.utc), previous)
        if previous:
            out["athletes"] = {**previous.get("athletes", {}), **out["athletes"]}
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(out, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
        logger.info("%d athletes written to %s; all candidates pending review", len(args.ids), manifest_path)
        return 0

    if not previous:
        logger.error("no review manifest at %s", manifest_path)
        return 1
    with _client() as client:
        def download(url: str) -> bytes:
            response = client.get(url)
            response.raise_for_status()
            return response.content
        entries = install_approved(previous, download)
    Path(args.registry).write_text(json.dumps(entries, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
    logger.info("%d approved photo(s) installed; registry rewritten", len(entries))
    return 0


if __name__ == "__main__":
    sys.exit(main())
