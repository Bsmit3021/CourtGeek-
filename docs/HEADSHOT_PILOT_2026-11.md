# Licensed player headshots: Phase 1 pilot (2026-11-07)

Ten current NBA players, discovered with `backend/scripts/discover_headshots.py`
from free sources only: Wikidata SPARQL and the Wikimedia Commons API. **Every
candidate is pending review. Nothing was downloaded, and the site registry
(`src/data/athleteImages.json`) is empty**, so the site still shows initials for
everyone.

## Method
- **Identity:** each ESPN athlete ID is matched to Wikidata only through the "ESPN
  NBA player ID" property (P3685), with the exact ID. Names are recorded as
  `name_hint` for the reviewer and are never used to match. An ID on more than one
  Wikidata item is rejected.
- **Candidates:** the item's image (P18) on Commons, with its file page, author,
  licence, licence URL, attribution flag, usage terms and restrictions, taken from
  Commons `extmetadata`.
- **Licence classification:** `eligible` means CC0, public domain, or CC BY with
  author and licence URL. `needs licence review` covers share-alike terms and any
  file with Commons restrictions (for example `personality` rights). `rejected`
  covers missing, non-free or unattributable licensing.
- **Review manifest:** `backend/data/courtgeek/headshot_review.json`, keyed by ESPN
  ID. Each candidate has separate `copyright_review`, `likeness_review` and
  `approval` records, each with status, reviewer, date and notes. All are `pending`.

## Coverage
- **Wikidata item found:** 10 of 10.
- **Photo candidate found:** 10 of 10.
- **Eligible for review (CC BY, no restrictions):** 4 of 10.
- **Licence review needed first:** 6 of 10.
- **Rejected:** 0 of 10. The rejection paths (no Wikidata item, ambiguous ID,
  missing or non-free licence, missing author) are covered by fixture tests in
  `backend/tests/test_discover_headshots.py`.

## Candidates

| Player (hint) | ESPN ID | Wikidata | Commons file | Author | Licence | Classification |
|---|---|---|---|---|---|---|
| LeBron James | `1966` | [Q36159](https://www.wikidata.org/wiki/Q36159) | [LeBron James (51959977144) (cropped2).jpg](https://commons.wikimedia.org/wiki/File:LeBron_James_(51959977144)_(cropped2).jpg) | Erik Drost | [CC BY 2.0](https://creativecommons.org/licenses/by/2.0) | eligible — attribution licence |
| CJ McCollum | `2490149` | [Q5006560](https://www.wikidata.org/wiki/Q5006560) | [2025 C.J. McCollum (cropped).jpg](https://commons.wikimedia.org/wiki/File:2025_C.J._McCollum_(cropped).jpg) | All-Pro Reels | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0) | needs licence review — share-alike terms must be reviewed |
| Giannis Antetokounmpo | `3032977` | [Q8991894](https://www.wikidata.org/wiki/Q8991894) | [Giannis Antetokounmpo (51915153421) (cropped).jpg](https://commons.wikimedia.org/wiki/File:Giannis_Antetokounmpo_(51915153421)_(cropped).jpg) | Erik Drost | [CC BY 2.0](https://creativecommons.org/licenses/by/2.0) | eligible — attribution licence |
| Nikola Jokic | `3112335` | [Q17281073](https://www.wikidata.org/wiki/Q17281073) | [Nikola Jokic free throw (cropped).jpg](https://commons.wikimedia.org/wiki/File:Nikola_Jokic_free_throw_(cropped).jpg) | All-Pro Reels | [CC BY-SA 2.0](https://creativecommons.org/licenses/by-sa/2.0) | needs licence review — share-alike terms must be reviewed |
| Luka Doncic | `3945274` | [Q19844712](https://www.wikidata.org/wiki/Q19844712) | [Luka Doncic (51914951721) (cropped1).jpg](https://commons.wikimedia.org/wiki/File:Luka_Doncic_(51914951721)_(cropped1).jpg) | Erik Drost | [CC BY 2.0](https://creativecommons.org/licenses/by/2.0) | needs licence review — restrictions: personality |
| Stephen Curry | `3975` | [Q352159](https://www.wikidata.org/wiki/Q352159) | [Stephen Curry Shooting (cropped) (cropped).jpg](https://commons.wikimedia.org/wiki/File:Stephen_Curry_Shooting_(cropped)_(cropped).jpg) | Cyrus Saatsaz | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0) | needs licence review — share-alike terms must be reviewed |
| Jayson Tatum | `4065648` | [Q21623063](https://www.wikidata.org/wiki/Q21623063) | [Jayson Tatum (51688503300) (cropped).jpg](https://commons.wikimedia.org/wiki/File:Jayson_Tatum_(51688503300)_(cropped).jpg) | Erik Drost | [CC BY 2.0](https://creativecommons.org/licenses/by/2.0) | eligible — attribution licence |
| Shai Gilgeous-Alexander | `4278073` | [Q32860369](https://www.wikidata.org/wiki/Q32860369) | [2023-08-09 Deutschland gegen Kanada (Basketball-Länderspiel) by Sandro Halank–108.jpg](https://commons.wikimedia.org/wiki/File:2023-08-09_Deutschland_gegen_Kanada_(Basketball-L%C3%A4nderspiel)_by_Sandro_Halank%E2%80%93108.jpg) | Sandro Halank, Wikimedia Commons | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0) | needs licence review — restrictions: personality |
| Anthony Edwards | `4594268` | [Q60951627](https://www.wikidata.org/wiki/Q60951627) | [Anthony Edwards Argentina v Egypt 7 July 2026-069 (cropped).jpg](https://commons.wikimedia.org/wiki/File:Anthony_Edwards_Argentina_v_Egypt_7_July_2026-069_(cropped).jpg) | Bryan Berlin | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0) | needs licence review — restrictions: personality |
| Victor Wembanyama | `5104157` | [Q72941595](https://www.wikidata.org/wiki/Q72941595) | [Victor Wembanyama San Antonio Spurs 2024.jpg](https://commons.wikimedia.org/wiki/File:Victor_Wembanyama_San_Antonio_Spurs_2024.jpg) | Frenchieinportland | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0) | eligible — attribution licence |

## Notes for reviewers
- **A licence is not a clearance.** A Commons licence covers the photograph's
  copyright only. Whether an athlete's likeness may appear beside player and
  sportsbook data is a separate publicity-rights question. That is why
  `likeness_review` exists, and it is never set automatically.
- **Personality-rights warnings:** three files carry Commons' warning (Dončić,
  Gilgeous-Alexander, Edwards). Treat them as needing legal review even where the
  copyright licence is permissive.
- **Share-alike:** CC BY-SA files may require derivatives such as the resized
  thumbnail to be shared under the same licence. Installing one requires
  `"licence_terms_accepted": true` in its `copyright_review`.
- **Sizing:** installed photos are Commons' 256px thumbnails, and the credit says
  "Resized".

## Approving the first photographs
1. Open `backend/data/courtgeek/headshot_review.json` and pick a candidate.
2. Check its Commons file page and Wikidata item. The item must list the same ESPN
   ID under P3685, and the photo must show that player.
3. Confirm the licence, author and attribution text on the file page. For CC BY-SA,
   decide whether share-alike terms are acceptable for the site.
4. Decide the likeness and publicity question for public, and possibly commercial,
   use, with legal advice where needed.
5. Only then edit that candidate's three records to `"status": "approved"`, each
   with `"reviewer"` (a real name) and `"reviewed_at"` (an ISO date). Add
   `"licence_terms_accepted": true` to `copyright_review` for share-alike files.
6. Run `.venv/bin/python -m backend.scripts.discover_headshots install-approved`.
   It downloads only fully approved candidates to `public/athletes/espn/{id}.jpg`
   and rewrites `src/data/athleteImages.json` with each photo's permission and
   attribution.
7. Run `npx jest && npm run build` and review the profile and roster pages. The
   profile shows "Photo: author, licence, via Wikimedia Commons".
8. To withdraw a photo, set any of the three records back to `pending` and run
   step 6 again. The registry drops it, and the site falls back to initials.
