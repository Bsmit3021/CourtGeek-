# Licensed headshots — Phase 3: controlled first-photo rollout

Pilot candidate: **LeBron James, ESPN 1966**,
[File:LeBron James (51959977144) (cropped2).jpg](https://commons.wikimedia.org/wiki/File:LeBron_James_(51959977144)_(cropped2).jpg)
(CC BY 2.0, Erik Drost). Reviewed in `docs/HEADSHOT_REVIEW_PHASE2_2026-11.md`.

## Status on 2026-11-07: not published

`install-approved` was run against the real manifest and stopped. It reported:

```
1966 ... not published:
  copyright_review.status is 'pending', not 'approved'; copyright_review.reviewer not named; copyright_review.reviewed_at missing
  likeness_review.status  is 'pending', not 'approved'; likeness_review.reviewer not named;  likeness_review.reviewed_at missing
  approval.status         is 'pending', not 'approved'; approval.reviewer not named;         approval.reviewed_at missing
  approval.display_contexts not set
0 approved photo(s) installed
```

After the run, `src/data/athleteImages.json` is `[]` and `public/athletes/`
does not exist. No review decision was recorded or invented.

## Display contexts

A photo appears only where its final `approval` record says it may. The
contexts are:

| Context | Where | Sits beside odds? |
|---|---|---|
| `team-roster` | Team page, Current roster | No |
| `game-roster` | Game page, team rosters | No |
| `player-profile` | Player profile header | **Yes**: prop history and sportsbook table |
| `mvp-watchlist` | Today, MVP watchlist | Same page as Trending Player Props |

- **Recommended for the pilot:** `["team-roster", "game-roster"]`. Then the
  profile and the MVP watchlist keep initials, so the photo never appears
  next to prop odds.
- **Nothing is implied:** if `display_contexts` is missing, empty or has an
  unknown value, the photo is not installed. A registry entry with no
  contexts never renders.
- **Credits:** each roster lists a credit beside it (author, licence link,
  source link, "resized"), in the same context as the photo it credits.
- **Unchanged:** identity matching (exact ESPN id), local `/athletes/...`
  file only, provenance and permission records, the credit requirement, and
  initials as the fallback.

## Publishing the first photo

1. **Copyright review.** A named person works through the LeBron checklist in
   the Phase 2 report, on the linked pages. Then they set
   `athletes."1966".candidates[0].copyright_review` in
   `backend/data/courtgeek/headshot_review.json`:
   ```json
   {"status": "approved", "reviewer": "<full name>", "reviewed_at": "2026-11-DDTHH:MM:SSZ", "notes": "CC BY 2.0, author Erik Drost, Flickr source and FlickreviewR checked"}
   ```
2. **Likeness review.** A named person decides the likeness and publicity
   question for informational roster use, and records the basis and anything
   unresolved:
   ```json
   "likeness_review": {"status": "approved", "reviewer": "<full name>", "reviewed_at": "...", "notes": "<basis; open questions>"}
   ```
3. **Publication approval.** The person allowed to publish signs off and
   chooses the contexts:
   ```json
   "approval": {"status": "approved", "reviewer": "<full name>", "reviewed_at": "...", "display_contexts": ["team-roster", "game-roster"], "notes": "..."}
   ```
4. **Install.** The log should say `1 approved photo(s) installed`:
   ```bash
   .venv/bin/python -m backend.scripts.discover_headshots install-approved
   ```
5. **Check locally.** Run `npx jest && npm run build`. Then check:
   - the PHI team roster shows the photo, with "Photos: LeBron James by Erik Drost, CC BY 2.0 (source)";
   - a PHI game roster shows the same photo and credit;
   - `/players/espn/1966` still shows initials and no credit;
   - every other player shows initials.
6. **Commit and deploy.** Commit `public/athletes/espn/1966.jpg`,
   `src/data/athleteImages.json` and the manifest together, then deploy.

## Withdrawal

1. Set any one of the three records to `pending` or `withdrawn`, then run
   step 4 again. The log shows `withdrawn: removed 1966.jpg`, the registry
   loses the entry, and the file is deleted. This is tested, and was also run
   once against a temporary local placeholder.
2. Commit and redeploy.
3. **Verify on the deployed site:**
   - `curl -sI https://<site>/athletes/espn/1966.jpg` returns `404`;
   - `/teams/PHI` shows initials for LeBron and no "Photos:" line;
   - also check one game page that lists PHI.

**Caches and old copies** (the site is on Vercel, see `vercel.json`):

- **Vercel's CDN:** it serves `public/` files with
  `Cache-Control: public, max-age=0, must-revalidate`, and a new production
  deploy replaces its cache. So the production domain stops serving the file
  as soon as the redeploy is live. Confirm with the `curl` above.
- **Earlier deployments:** every earlier deployment keeps its own immutable
  URL (`<project>-<hash>.vercel.app`), and those still serve the file. After
  a withdrawal, delete or protect those deployments in the Vercel dashboard
  (Deployments → ⋯ → Delete), or turn on Deployment Protection for preview
  URLs.
- **Browsers and third parties:** browsers revalidate because of
  `max-age=0`. Copies already taken by search engines or social previews are
  outside CourtGeek's control. If the image is in Google Images, use Google's
  "Remove outdated content" tool.
- **Git history:** a committed image stays in Git history after withdrawal.
  This is acceptable for a CC BY photo. If a withdrawal is for a legal
  reason, purging history may be needed; get advice first.
