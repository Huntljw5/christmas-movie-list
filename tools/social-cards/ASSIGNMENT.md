# C2: Automated 1200×675 Social-Card PNG Generator (Copilot assignment, Wave C)

Purpose: a deterministic generator that turns Debate Card and Uncut Guide data from `data.json` into 1200×675 light-mode PNGs that match the look of the Tuesday *Die Hard vs. Gremlins* screenshot. C5 runs it to build the evergreen batch, and C1 can point stub images at C5's output.

## Assignment header
| Field | Value |
| --- | --- |
| Repo | `Huntljw5/christmas-movie-list` (live at https://christmasmoviearchive.com) |
| Base branch | `main` |
| Base commit | `50f9b69b94f2acd79557fcc8085a0e651fc21349` ("GoatCounter: strip existing query from path so ?view= isn't duplicated") |
| Working branch | `wave-c/c2-card-generator` |
| Dependency | Parallel with C1, C3, C4 on Dec 26. C5 depends on C2, so C2 should merge before C5 starts. |
| Status | **STAGED ONLY.** The Dec 26 code hold is in force. Nothing gets branched, committed, opened as a PR, or sent to Copilot until Jeffery approves on or after Dec 26, 2026. |
| Operating memo | `JEFF-SHARED-GITHUB-ENGINEERING-GUIDANCE-2026-12-22` |

## Workflow (memo steps, in order)
1. Jeffery approves this task on or after Dec 26.
2. Re-verify the base right before branching: `git fetch origin && git rev-parse origin/main`. If it isn't `50f9b69b94f2acd79557fcc8085a0e651fc21349`, record the new SHA in the PR and re-check the file allowlist.
3. Create branch `wave-c/c2-card-generator` from that commit.
4. Commit a small assignment file (this document's acceptance criteria) to the branch, e.g. `tools/social-cards/ASSIGNMENT.md`.
5. Open a **draft** PR into `main`.
6. Post a PR conversation comment starting with `@copilot` (the block below).
7. Confirm Copilot acknowledged and actually started.
8. Copilot implements and commits.
9. An independent reviewer inspects the diff, runs the verification commands, and challenges Copilot's claims.
10. Record the results. Jeffery decides on the merge. **No auto-merge.**

## File ownership
**Allowlist (create only):**
- `tools/social-cards/**`: generator script, README, pinned dependency list, font notes, and any bundled freely licensed font
- `tools/social-cards/samples/**`: a few sample PNGs only
- `tools/social-cards/ASSIGNMENT.md` (workflow step 4)

**Do Not Touch:** `index.html`, `data.json`, `CNAME`, `elf-bowling/**`, `.nojekyll`, `README.md`, `og-card*.png` and other existing images, the GoatCounter snippets, and the other C-tasks' paths: `share/**`, `tools/share-stubs/**` (C1), `tools/healthcheck/**`, `.github/**` (C3), `robots.txt`, `sitemap.xml`, `guides/**`, `tools/seo/**` (C4), `assets/social/**`, `docs/**` (C5).

## Visual bar
`/workspace/christmas_movies/x_thread_screenshots/x_post1_tue_diehard_vs_gremlins.png` (3104×1888, outside the repo; attach or share it with the reviewer): light cream background, two white rounded cards, poster thumbnails, a "Christmas Meter" gradient bar with "91% Christmas" / "94% Christmas", green CASE FOR and pink CASE AGAINST panels, and a gold-outline "Guide Verdict" pill.

## Copy-paste @copilot instruction
````text
@copilot Implement C2 on this existing draft PR and branch (wave-c/c2-card-generator). Build a deterministic social-card PNG generator under tools/social-cards/.

Scope: create files only under tools/social-cards/. Do NOT modify index.html, data.json, CNAME, elf-bowling/, README.md, og-card*.png, share/, assets/, guides/, tools/healthcheck/, tools/seo/ or docs/. Read data.json; never write it.

Requirements:
- Python or Node. No paid APIs. No network access at build time. Headless "google-chrome --headless --screenshot" rendering an HTML template, or Pillow, are both acceptable.
- Output exactly 1200x675 PNG, light mode: cream background, white rounded card, optional poster thumbnail, title + year, "Christmas Meter" with meterPct, CASE FOR and CASE AGAINST panels, "Guide Verdict: <verdict>".
- Debate cards come from data.json debateCards[] with fields title, year, imdbId, caseFor, caseAgainst, meterPct, verdict, id. Example: Die Hard 1988 meterPct 91 verdict "Nakatomi Christmas Party MVP"; Gremlins 1984 meterPct 94 verdict "Do Not Feed After Midnight Mass".
- Uncut cards come from data.json items[] fields title, year, runtime, versionStatus, versionNote, bestUncut, collectorEdition, presClass. Example ids: s:frosty-the-snowman:1969, m:the-muppet-christmas-carol:1992, s:how-the-grinch-stole-christmas:1966, m:cash-on-demand:1961.
- Poster thumbnails: use text-only layout by default. A cached or locally available poster is NOT proof of permission for public reuse; include poster imagery only if its reuse rights are documented and approved. Never download posters or remote fonts during a build.
- CLI modes: --debate <id>, --matchup <idA> <idB>, --uncut <id>, --all-debates, --uncut-top <n>, --out <dir>. --out must be able to point outside the repo.
- Stable filenames, e.g. debate-die-hard.png, matchup-die-hard-vs-gremlins.png, uncut-frosty-the-snowman-1969.png.
- Card text must be copied verbatim from the data fields (wrapping is fine, rewriting is not). If verbatim text cannot fit legibly, FAIL with a nonzero exit and name the card, rather than silently truncating or shrinking it to an illegible size; an approved alternative format may be used instead.
- Escape all untrusted strings from data.json before rendering. Reject ids or output names that contain path separators or traversal, reject filename collisions, and reject null or over-long fields.
- Output safety: never write through a symlink/hardlink or onto an input file; do not overwrite existing output unless --overwrite is passed explicitly.
- Two output profiles from one common source layout: the default 1200x675 profile for attached/post images, and a separate deterministic 1200x630 OG profile (e.g. --profile og) for link previews. Do not make the 1200x630 version by blindly cropping 45px off the 1200x675 image.
- Preserve source id, year and field provenance for each output.
- Define a deterministic ordering for --uncut-top selection and document it.
- Rendering must be deterministic and offline: pin the renderer and font files (bytes) and record the font license; fix inputs, fonts, locale and device scale.
- Fonts: bundle or pin a freely licensed serif (e.g. Liberation Serif or DejaVu Serif, both installed on the review box) so output is identical across machines. Document the choice.
- Deterministic: same input gives byte-identical (or pixel-identical) PNGs. Fix any timestamps in PNG metadata if needed.
- Add tools/social-cards/README.md with install and usage, and commit 2-4 sample PNGs under tools/social-cards/samples/. Samples must be text-only or use permitted synthetic/reference imagery, and the PR must describe them so an independent reviewer can review them without access to local paths.

When done, list the files you created, the commands you ran, and the PNG dimensions you measured.
````

## Acceptance criteria
1. Running the generator twice produces byte-identical PNGs (or identical pixel hashes).
2. Every post-profile output is exactly 1200×675, and every OG-profile output is exactly 1200×630, produced by a separate deterministic profile from the common layout (not a crop).
3. All 20 debate cards render without overflow or clipped text.
4. A side-by-side review against `x_post1_tue_diehard_vs_gremlins.png` passes the reviewer's visual check.
5. Builds work offline, with no poster or remote font downloads, and make no writes to `data.json` or other source files. No unauthorized poster reuse: text-only unless reuse rights are documented.
6. The diff is limited to `tools/social-cards/`.
7. **Zero paid overages:** included Copilot Pro+ capacity only. **No auto-merge.**

## Local verification commands (reviewer, repo root)
```bash
git diff --name-only main...HEAD                      # only tools/social-cards/**
git diff main...HEAD -- CNAME index.html data.json elf-bowling/   # must be empty
# replace the generator command with the one documented in tools/social-cards/README.md
GEN="python3 tools/social-cards/generate.py"           # or: node tools/social-cards/generate.mjs
$GEN --all-debates --out /tmp/cards_a
$GEN --matchup m:die-hard:1988 m:gremlins:1984 --out /tmp/cards_a
$GEN --uncut s:frosty-the-snowman:1969 --out /tmp/cards_a
file /tmp/cards_a/*.png                               # every file "1200 x 675"
ls /tmp/cards_a/debate-*.png | wc -l                   # expect 20
python3 -c "from PIL import Image; import glob; print({Image.open(f).size for f in glob.glob('/tmp/cards_a/*.png')})"
# (superseded: absolute-path hashes differ between dirs; use the relative-path check at the end of this file)
$GEN --all-debates --out /tmp/cards_b && $GEN --matchup m:die-hard:1988 m:gremlins:1984 --out /tmp/cards_b && $GEN --uncut s:frosty-the-snowman:1969 --out /tmp/cards_b
# see "Replacement determinism check (relative paths)" below
```


## Dot PR #73 required edits (applied locally Wed Dec 23, 2026)
Source: `/workspace/christmas_movies/incoming/bridge/pr-73/2026-12-23_CHRISTMAS_WAVE_C_PLAN_002_REPLY.md`. These are part of the acceptance criteria before any dispatch.

8. **Sizes:** 1200×675 for attached/post and evergreen images, plus a **separate deterministic 1200×630 OG profile** when link previews need one. No blind 45px crop.
9. **Pinned rendering:** pinned renderer and font bytes with license recorded; deterministic inputs, fonts, locale and device scale; offline execution with no remote font or poster fetch.
10. **Poster rights:** text-only if image rights or identity are unavailable; a cached poster is not proof of permission for public reuse.
11. **Reviewable samples:** a permitted synthetic/reference visual sample for the independent reviewer, not a local inaccessible path.
12. **Input/output safety:** escape all untrusted strings; reject filename/path traversal and collisions, null and over-long fields; no output alias; no overwrite except explicit opt-in.
13. **Provenance:** preserve source id/year and field provenance.
14. **Coverage tests:** 20 distinct debate ids; representative long/Unicode text; matchup; uncut variants; missing image; both output sizes; contrasting accessible colors; no clipped content at mobile preview size.
15. **Fit failure:** fail if verbatim text can't fit, rather than silently truncating or shrinking illegibly; approved alternative format allowed.
16. **Determinism check:** compare sorted **relative** manifest paths plus byte or pixel hashes. (The earlier `sha256sum /tmp/cards_a/*` vs `/tmp/cards_b/*` diff failed purely because the paths differ; it is replaced below.)
17. **No network / no source writes** tests; deterministic ordering defined for `--uncut-top`.

### Replacement determinism check (relative paths), reviewer
```bash
# after generating /tmp/cards_a and /tmp/cards_b as documented in tools/social-cards/README.md
( cd /tmp/cards_a && find . -type f -name '*.png' | LC_ALL=C sort | while read -r f; do printf '%s  %s\n' "$(sha256sum "$f" | cut -d' ' -f1)" "$f"; done ) > /tmp/cards_a.rel
( cd /tmp/cards_b && find . -type f -name '*.png' | LC_ALL=C sort | while read -r f; do printf '%s  %s\n' "$(sha256sum "$f" | cut -d' ' -f1)" "$f"; done ) > /tmp/cards_b.rel
diff /tmp/cards_a.rel /tmp/cards_b.rel && echo DETERMINISTIC
# dimensions per profile
python3 -c "from PIL import Image; import glob; print(sorted({(f.split('/')[2], Image.open(f).size) for f in glob.glob('/tmp/cards_*/*.png')}))"
git status --short                                    # generator must not write data.json or other sources
```
