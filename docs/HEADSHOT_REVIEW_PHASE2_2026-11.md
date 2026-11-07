# Licensed headshots — Phase 2: first four image reviews

Rechecked 2026-11-07 against the live Wikimedia Commons file pages (wikitext and
`extmetadata`) and the live Wikidata items. **Nothing is approved and nothing is
installed.** Every review record in `backend/data/courtgeek/headshot_review.json`
is still `pending`, `src/data/athleteImages.json` is `[]`, and
`public/athletes/` does not exist.

This report records the rights basis and open questions for a human reviewer.
It is not legal advice, and it does not decide the likeness question.

## Summary

| Player (ESPN id) | File | Licence | Copyright requirements | Further review |
|---|---|---|---|---|
| LeBron James (1966) | [LeBron James (51959977144) (cropped2).jpg](https://commons.wikimedia.org/wiki/File:LeBron_James_(51959977144)_(cropped2).jpg) | [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/) | Satisfiable with the planned credit | Likeness (all four) |
| Jayson Tatum (4065648) | [Jayson Tatum (51688503300) (cropped).jpg](https://commons.wikimedia.org/wiki/File:Jayson_Tatum_(51688503300)_(cropped).jpg) | [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/) | Satisfiable with the planned credit | Likeness; small source (333×623); page date mislabelled |
| Giannis Antetokounmpo (3032977) | [Giannis Antetokounmpo (51915153421) (cropped).jpg](https://commons.wikimedia.org/wiki/File:Giannis_Antetokounmpo_(51915153421)_(cropped).jpg) | [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/) | Satisfiable with the planned credit | Likeness; event-specific backdrop |
| Victor Wembanyama (5104157) | [Victor Wembanyama San Antonio Spurs 2024.jpg](https://commons.wikimedia.org/wiki/File:Victor_Wembanyama_San_Antonio_Spurs_2024.jpg) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | Satisfiable with the planned credit (4.0 also requires naming changes; "Resized." does this) | Likeness; self-published, no external licence review |

**What this means:** on the Commons record, all four meet the copyright
requirements CourtGeek can control: credit the author, name and link the
licence, link the source, and say the image was changed. None should go live
until a person has looked at each photo and completed the likeness review.

## Rights basis and display requirements (all four)

- **The licence covers the photograph only.** CC BY lets CourtGeek copy,
  resize and use the photo, including commercially, if it gives attribution.
  It gives no rights in the player's name or likeness.
  [CC FAQ](https://creativecommons.org/faq/#i-m-using-a-cc-licensed-work-that-depicts-a-person-do-i-need-their-permission)
  says publicity and privacy rights are separate questions.
- **Attribution required:** Commons sets `AttributionRequired = true` on all
  four. The profile credit already gives author, licence name with a link,
  source page link, and "Resized." Roster lists now credit the same way
  beside the list (`PhotoCredits`).
- **Modifications:** resizing is allowed. CC BY 4.0 (Wembanyama) requires
  saying the work was modified. CC BY 2.0 does not require that, but the
  credit says it anyway. The crops on Commons were made by other users from
  the originals named below; both versions carry the same licence and author.
- **No endorsement:** CC BY forbids suggesting the photographer endorses
  CourtGeek. The credit text does not suggest that.
- **No restrictions recorded:** Commons `Restrictions` is empty for all four.
  There is no personality-rights template on any of these pages. That template
  is a warning, and its absence does not mean likeness is cleared.

## Likeness and publicity: what the reviewer decides

Player consent is **not** assumed to be universally required, and it is not
assumed to be unnecessary. The question is how the photo is used:

- **Likely lower-risk use:** a photo identifying the subject of a factual
  stats page, next to the player's own name and statistics. In the US, the
  newsworthiness and public-interest defences often cover this kind of
  informational use. This depends on the state and the facts.
- **Points that raise the risk, to check on the live site:**
  - **Sportsbook context:** the profile shows sportsbook lines and prop
    history, and Trending Player Props sits beside them. A reviewer should
    decide whether a photo near betting lines could look like the player
    promotes betting.
  - **Ads, sponsors or paid tiers:** anything on or near the photo that makes
    it look like an endorsement.
  - **Promotional reuse:** using a photo in marketing, social cards, or
    Open Graph images. This is not done today and should stay off.
- **Team and league marks:** jerseys show team and league logos. These are
  incidental in an editorial photo, but they must not be used as CourtGeek
  branding.
- **Where the photos were taken:** the three Erik Drost photos were taken
  from the stands or courtside at public NBA events. Arena ticket terms can
  limit commercial use of photos taken there. Those terms bind the
  photographer, not CourtGeek, but the reviewer may want to note this.

**Open questions to answer before approval:**
1. Is CourtGeek commercial (ads, subscriptions, affiliate links to
   sportsbooks)? If so, get legal advice on the likeness question first.
2. Should photos stay off pages that show sportsbook lines, until that is
   settled?
3. Who signs off the likeness review, and is that person allowed to?

## Individual checklists

Tick each line on the linked page itself, not from this report.

### LeBron James — ESPN 1966

- **File page:** https://commons.wikimedia.org/wiki/File:LeBron_James_(51959977144)_(cropped2).jpg
- **Original:** [LeBron James (51959977144).jpg](https://commons.wikimedia.org/wiki/File:LeBron_James_(51959977144).jpg). Its Flickr licence review passed: FlickreviewR, 2022-03-26, cc-by-2.0, Flickr account EDrost88.
- **Flickr source:** https://www.flickr.com/photos/edrost88/51959977144/
- **Wikidata:** [Q36159](https://www.wikidata.org/wiki/Q36159). P3685 = `1966` (only value); P18 = this file (only value).
- **Licence:** [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/legalcode). Copyright record: `Copyrighted = True`, attribution required.

**Checks**

- [ ] **Identity:** photo shows LeBron James (Lakers #6, Lakers at Cavaliers, 2022-03-21). The ESPN id matches on Wikidata.
- [ ] **Author:** Erik Drost, who matches the Flickr account.
- [ ] **Licence:** still CC BY 2.0 on Flickr today. A later Flickr change does not withdraw the earlier grant, but note it if it has changed.
- [ ] **Credit text:** "Photo: Erik Drost, CC BY 2.0, via Wikimedia Commons. Resized."
- [ ] **Quality:** check the crop quality at 128px.
- [ ] **Likeness:** decided as above.

### Jayson Tatum — ESPN 4065648

- **File page:** https://commons.wikimedia.org/wiki/File:Jayson_Tatum_(51688503300)_(cropped).jpg
- **Original:** [Jayson Tatum (51688503300).jpg](https://commons.wikimedia.org/wiki/File:Jayson_Tatum_(51688503300).jpg). Its Flickr licence review passed: FlickreviewR, 2021-11-25, cc-by-2.0.
- **Flickr source:** https://www.flickr.com/photos/edrost88/51688503300/
- **Wikidata:** [Q21623063](https://www.wikidata.org/wiki/Q21623063). P3685 = `4065648` (only value).
  - P18 now lists **three** images: this file, `Jayson Tatum (51687926198) (cropped).jpg`, and a 2024 White House photo.
  - Only this one was discovered and classified. The others are unreviewed.
- **Licence:** [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/legalcode).

**Checks**

- [ ] **Identity:** photo shows Jayson Tatum (Celtics at Cavaliers, 2021-11-15).
- [ ] **Date and spelling:** the crop's page says 2022-03-07, which is the upload date. The original says 2021-11-15 and the category agrees, so record 2021-11-15. The page also spells the name "Jason". Neither affects the licence.
- [ ] **Size:** the source is small (333×623). Check it looks acceptable at 128px.
- [ ] **Author and licence:** Erik Drost, CC BY 2.0.
- [ ] **Likeness:** decided as above.

### Giannis Antetokounmpo — ESPN 3032977

- **File page:** https://commons.wikimedia.org/wiki/File:Giannis_Antetokounmpo_(51915153421)_(cropped).jpg
- **Licence review on the page itself:** a reviewer named Dudek1337 confirmed the Flickr licence on 2022-03-12.
- **Flickr source:** https://www.flickr.com/photos/edrost88/51915153421/
- **Wikidata:** [Q8991894](https://www.wikidata.org/wiki/Q8991894). P3685 = `3032977` (only value).
  - P18 lists **two** images; the other, `Giannis Antetokounmpo (24845003687) (cropped).jpg`, is unreviewed.
- **Licence:** [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/legalcode).

**Checks**

- [ ] **Identity:** photo shows Giannis Antetokounmpo at the 2022 All-Star Skills Challenge.
- [ ] **Backdrop:** the All-Star event backdrop and sponsor marks may be visible. Confirm the crop doesn't feature a sponsor's branding prominently.
- [ ] **Author and licence:** Erik Drost, CC BY 2.0.
- [ ] **Likeness:** decided as above.

### Victor Wembanyama — ESPN 5104157

- **File page:** https://commons.wikimedia.org/wiki/File:Victor_Wembanyama_San_Antonio_Spurs_2024.jpg
- **Source:** "own work" by Commons user [Frenchieinportland](https://commons.wikimedia.org/wiki/User:Frenchieinportland), who is also the uploader. Licensed with `{{self|cc-by-4.0}}`. No outside source exists, so there is no Flickr-style licence review.
- **Wikidata:** [Q72941595](https://www.wikidata.org/wiki/Q72941595). P3685 = `5104157` (only value).
  - P18 lists **two** images; the other, `Victor Wembanyama.jpg`, is unreviewed.
- **Licence:** [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/legalcode).

**Checks**

- [ ] **Identity:** photo shows Wembanyama (Spurs #1, at Trail Blazers, Moda Center, 2024-12-13).
- [ ] **Authorship:** the uploader appears to be the photographer. Check the user's other uploads look consistent, for example the same camera and the same events. There are no deletion or copyright-violation notices on the page.
- [ ] **Attribution name:** credit "Frenchieinportland". CC BY 4.0 lets the licensor choose the attribution name; the page sets none, so use the username.
- [ ] **Credit text:** it must say the image was changed ("Resized.", present) and link the licence (present).
- [ ] **Likeness:** decided as above.

## Code verified this phase

- **Permission contract:**
  - `PlayerHeadshot` renders a photo only through `permittedAthleteImage`, which needs:
    - the same provider and ESPN id;
    - a local `/athletes/…` path;
    - provenance;
    - `permission.status = permitted` with a basis, a reference and a date.
  - The registry also drops entries without a licence credit (`athleteImageCredit`).
  - The installer writes an entry only when all three review records are `approved`, each with a named reviewer and a date. Share-alike files also need `licence_terms_accepted`. If more than one candidate for a player is approved, none is installed.
- **Withdrawal (fixed):**
  - Before, re-running `install-approved` removed the registry entry but left the photo in `public/athletes/espn/`, where it was still publicly served.
  - Now `prune_assets` deletes every file in that folder that is not in the new registry.
  - This is tested in `test_withdrawing_an_approval_removes_the_registry_entry_and_the_served_file`.
- **Attribution in rosters (added):**
  - `PhotoCredits` lists author, licence link and source for each photo shown in a team roster or game roster.
  - It renders nothing while the registry is empty.
  - The profile credit is unchanged.
- **Fallback:** initials remain the default, and also replace a photo that fails to load.

## Approval steps (per photo; do one, check it, then the next)

1. Work through that player's checklist above, on the linked pages.
2. In `backend/data/courtgeek/headshot_review.json`, under `athletes.<ESPN id>.candidates[0]`, set each of `copyright_review`, `likeness_review` and `approval` to:
   ```json
   {"status": "approved", "reviewer": "<full name>", "reviewed_at": "<YYYY-MM-DDTHH:MM:SSZ>", "notes": "<rights basis and anything unresolved>"}
   ```
   Only a person who did the review fills these in.
3. Install:
   ```bash
   .venv/bin/python -m backend.scripts.discover_headshots install-approved
   ```
4. Run `npx jest && npm run build`. Then check the player profile, the team page roster, and a game roster: the photo should show with its credit, and every other player should show initials.
5. **Withdraw:** set any one of the three records back to `pending` (or `withdrawn`) and run step 3 again. That removes the registry entry and deletes the served file. Redeploy so the file also leaves the live site.
