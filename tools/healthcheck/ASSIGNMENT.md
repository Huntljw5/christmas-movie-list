# C3: Read-Only Uncut Guide, Deep-Link & Query-Param Health Checker (Copilot assignment, Wave C)

Purpose: a read-only checker that catches broken deep links, doubled query strings (the earlier `/?view=uncut?view=uncut` pattern), catalog count drift, missing share-stub tags, broken external citations, and repo hygiene problems, without ever writing to a site file.

## Assignment header
| Field | Value |
| --- | --- |
| Repo | `Huntljw5/christmas-movie-list` (live at https://christmasmoviearchive.com) |
| Base branch | `main` |
| Base commit | `50f9b69b94f2acd79557fcc8085a0e651fc21349` ("GoatCounter: strip existing query from path so ?view= isn't duplicated") |
| Working branch | `wave-c/c3-health-checker` |
| Dependency | Parallel with C1, C2, C4 on Dec 26. Checks share/ stubs only if C1 has merged; otherwise it skips them. |
| Status | **STAGED ONLY.** The Dec 26 code hold is in force. Nothing gets branched, committed, opened as a PR, or sent to Copilot until Jeffery approves on or after Dec 26, 2026. |
| Operating memo | `JEFF-SHARED-GITHUB-ENGINEERING-GUIDANCE-2026-12-22` |

## Workflow (memo steps, in order)
1. Jeffery approves this task on or after Dec 26.
2. Re-verify the base right before branching: `git fetch origin && git rev-parse origin/main`. If it isn't `50f9b69b94f2acd79557fcc8085a0e651fc21349`, record the new SHA in the PR and re-check the file allowlist.
3. Create branch `wave-c/c3-health-checker` from that commit.
4. Commit a small assignment file (this document's acceptance criteria) to the branch, e.g. `tools/healthcheck/ASSIGNMENT.md`.
5. Open a **draft** PR into `main`.
6. Post a PR conversation comment starting with `@copilot` (the block below).
7. Confirm Copilot acknowledged and actually started.
8. Copilot implements and commits.
9. An independent reviewer inspects the diff, runs the verification commands, and challenges Copilot's claims.
10. Record the results. Jeffery decides on the merge. **No auto-merge.**

## File ownership
**Allowlist (create only):**
- `tools/healthcheck/**`: script, README, fixtures
- `.github/workflows/healthcheck.yml`: **optional, only if Jeffery asks for CI.** Default is CLI only.
- `tools/healthcheck/ASSIGNMENT.md` (workflow step 4)

**Do Not Touch:** every site file, including `index.html`, `data.json`, `CNAME`, `elf-bowling/**`, `.nojekyll`, `README.md`, images, and the GoatCounter snippets (the checker reads them only). Also the other C-tasks' paths: `share/**`, `tools/share-stubs/**` (C1), `tools/social-cards/**` (C2), `robots.txt`, `sitemap.xml`, `guides/**`, `tools/seo/**` (C4), `assets/social/**`, `docs/**` (C5). It may read them if they exist.

## Checks to implement
1. **Internal deep links:** `/`, `/?view=debate` (+ `card=<id>` for each of the 20 `debateCards[].id`), `/?view=uncut` (+ `col=1`, `all=1`), `/?view=shelves`, `/?view=countdown`, `/?tab=all&beyond=any`, `/?tab=all&max=30&family=10&santa=1`, `/elf-bowling/`. Every `debateCards[].id` must exist in `items[]` (true at `50f9b69`).
2. **Doubled query params:** static scan of `index.html` and `elf-bowling/index.html` for builders that append "?" to `location.href`, `location.search` or `document.URL`. Flag any literal `?view=…?view=`. Confirm the GoatCounter `path` function still contains `p.split('?')[0]`.
3. **Data integrity (report drift, don't hard-fail on intentional catalog updates):** `total == 2891`, `len(debateCards) == 20`, `v38BeyondDistinct == 519`, items with `animType` = 526, items with `collectorEdition` = 35, `presClass == "edited"` = 332.
4. **Share stubs (only if `share/` exists):** required OG/Twitter/canonical tags present, redirect target is a known deep link.
5. **External citations:** URLs from `sourceRefsV37`, `sourceRefsV38`, `uncutSourcesV37`, `collectorSource`, `watchUrl` (about 3,087 unique), parsing nested source objects and de-duplicating normalized URLs while keeping many-to-one provenance. HEAD then GET fallback (also when HEAD is rejected), timeouts, polite rate limit, bounded redirects, cache. Classes: OK (2xx), REDIRECTED (3xx only after the terminal destination is verified), BROKEN (404/410 only after an actual valid endpoint check), BLOCKED/UNKNOWN (401/403/429/5xx/timeout, bot blocks, transient or invalid responses) kept distinct, SKIPPED with `--offline`. Never follow a request onto a private, loopback, link-local or credential-bearing target, including via DNS or redirects (SSRF guard).
6. **Repo hygiene:** `CNAME` equals `christmasmoviearchive.com` (25 bytes, no trailing newline); GoatCounter snippet present in both HTML files; warn about unexpected untracked files such as `desktop_top25.png`.

## Copy-paste @copilot instruction
````text
@copilot Implement C3 on this existing draft PR and branch (wave-c/c3-health-checker). Build a read-only health checker under tools/healthcheck/.

Scope: create files only under tools/healthcheck/. Do NOT modify index.html, data.json, CNAME, elf-bowling/, README.md, images, share/, guides/, tools/social-cards/, tools/seo/ or docs/. Do not add .github/workflows/ unless the PR description says CI was approved. The checker must never write to any site file. Reports go to the path given by --report (default outside the repo).

Implement tools/healthcheck/check.py (Python 3 standard library preferred) with --offline, --base-url, --report, and --root.
Modes must not contradict each other:
- --offline = no network at all: static fixture/content/URL parsing only, and it must open no sockets.
- Local HTTP mode = requests only to an explicitly loopback --base-url (127.0.0.1 / localhost / ::1); refuse any other host.
- External live checks = separately opt-in (e.g. --external), bounded, and never implied by the default. The default must not be https://christmasmoviearchive.com.
Reuse the classification pattern from earlier shared QA work where feasible instead of building a duplicate.
Checks:
1. Internal deep links via read-only GET/HEAD (a 200 with the same SPA bytes is NOT proof that a client route works; where route behavior matters, check the actual rendered state in a browser, including for card ids): /, /?view=debate, /?view=debate&card=<id> for each data.json debateCards[].id, /?view=uncut, /?view=uncut&col=1, /?view=shelves, /?view=countdown, /?tab=all&beyond=any, /?tab=all&max=30&family=10&santa=1, /elf-bowling/. Also confirm every debateCards[].id exists as an items[].id.
2. Doubled query params: scan index.html and elf-bowling/index.html for URL builders that append "?" to location.href, location.search or document.URL, and for any literal ?view=...?view=. Confirm the GoatCounter path function still contains p.split('?')[0]. Do not rely on a single regex fixture: cover template literals, encode/append quirks, and do not falsely flag safe code.
3. Data integrity, reported as drift warnings (drift is distinct from structural failure). Parse data.json strictly, rejecting duplicate keys; check nulls and that canonical references really resolve: total == 2891, len(debateCards) == 20, v38BeyondDistinct == 519, count of items with animType == 526, count of items with collectorEdition == 35, count of items with presClass "edited" == 332.
4. If share/ exists, check each share/**/index.html for og:title, og:description, og:image, twitter:card, twitter:image and rel="canonical", and that its redirect target is a known deep link.
5. External citations from sourceRefsV37, sourceRefsV38, uncutSourcesV37, collectorSource and watchUrl (including nested objects), de-duplicated by normalized URL while retaining many-to-one provenance: HEAD with GET fallback, timeouts, polite rate limiting, bounded redirects and a cache. Classify OK (2xx), REDIRECTED (3xx after verifying the terminal destination), BROKEN (404/410 only after an actual valid endpoint check), BLOCKED/UNKNOWN (401/403/429/5xx/timeout, bot blocks, transient or invalid responses), SKIPPED in --offline mode. Never make mass dead-link assertions. SSRF guard: skip URLs with credentials or query tokens, non-http(s) schemes, and private/loopback/link-local targets, including after DNS resolution or redirects.
6. Repo hygiene: CNAME equals "christmasmoviearchive.com"; GoatCounter snippet present in index.html and elf-bowling/index.html; warn on unexpected untracked files (e.g. desktop_top25.png).
Output: health-report.md with summary counts and tables.
Exit non-zero only on real failures: broken internal link or wrong route, doubled-param builder, missing or changed CNAME, missing GoatCounter snippet, structural data failure. External BLOCKED/UNKNOWN must never fail the run. --offline must work with no network and open no sockets.
Report path safety: protect --report against symlinks/hardlinks and aliases of inputs; do not overwrite an existing report unless explicitly allowed.
Do not add .github/workflows/ or enable CI without separate explicit permission.
Add tools/healthcheck/README.md and a fixture proving doubled-param detection.

When done, list the files you created and paste the offline run summary.
````

## Acceptance criteria
1. Exits non-zero only on real failures (broken internal link or wrong route, doubled-param builder, missing CNAME/GoatCounter, structural data failure). A 200 response alone is not proof of a working route.
2. External BLOCKED/UNKNOWN never fails the run.
3. `--offline` works with no network and opens no sockets. Local HTTP mode talks only to an explicitly loopback `--base-url`; external checks are separately opt-in.
4. A fixture containing `location.href + "?view=uncut"` is detected.
5. Current `main` passes the doubled-param check (baseline: no builder concatenates onto `location.href`).
6. The diff is limited to `tools/healthcheck/`. No `.github/**` workflow and no CI unless Jeffery separately and explicitly approves it.
7. **Zero paid overages.** **No auto-merge.**

## Local verification commands (reviewer, repo root)
```bash
git diff --name-only main...HEAD                      # only tools/healthcheck/** (+ approved workflow)
git diff main...HEAD -- CNAME index.html data.json elf-bowling/   # must be empty
python3 -m http.server 8000 --bind 127.0.0.1 &
# offline = no sockets (prove it, e.g. run under a socket guard or with networking disabled)
python3 tools/healthcheck/check.py --offline --report /tmp/health-report-offline.md; echo "exit=$?"
# local HTTP mode, loopback only
python3 tools/healthcheck/check.py --base-url http://127.0.0.1:8000 --report /tmp/health-report.md; echo "exit=$?"
# local HTTP mode must refuse a non-loopback base URL
python3 tools/healthcheck/check.py --base-url https://example.com --report /tmp/health-report-refuse.md; echo "exit=$? (expect refusal, no external request)"
head -40 /tmp/health-report.md
git status --short                                    # checker must not create files in the repo
# detection proof on a temp copy
rm -rf /tmp/hc_fixture && cp -r . /tmp/hc_fixture && cd /tmp/hc_fixture
printf '\n<script>const bad = location.href + "?view=uncut";<\/script>\n' >> index.html
python3 tools/healthcheck/check.py --offline --root /tmp/hc_fixture --report /tmp/hc_fixture.md; echo "exit=$? (expect non-zero)"
```


## Dot PR #73 required edits (applied locally Wed Dec 23, 2026)
Source: `/workspace/christmas_movies/incoming/bridge/pr-73/2026-12-23_CHRISTMAS_WAVE_C_PLAN_002_REPLY.md`. These are part of the acceptance criteria before any dispatch.

8. **Modes:** no-network offline (static fixture/content/URL parsing, no sockets) is distinct from local HTTP-only mode on an explicitly loopback address. The earlier `--offline` + local http server + default live base contradicted each other; fixed above. A localhost request must never be followed onto an external origin. Online external checks are separately opt-in under a bounded approved scope.
9. **Reuse:** reuse the prior classification pattern from shared QA where feasible; don't duplicate another build.
10. **External sources:** parse nested source objects; de-dupe normalized URLs while retaining many-to-one provenance.
11. **SSRF guard:** avoid credentials/query tokens, local/private/link-local schemes, and DNS/redirect SSRF; no private targets; rate-limit; bounded redirects/timeouts; retry classification.
12. **Classification:** 404/410 only after an actual valid endpoint check; GET fallback on HEAD method errors; verify the 3xx terminal destination; bot blocks, transient and invalid responses kept distinct; no mass dead-link assertion.
13. **No 200-only proof:** 200 with the same SPA bytes is not proof of a client route. Test actual browser visible state for all routes/card ids, Saved/Watched compatibility with a synthetic old backup, query pollution, and real analytics request behavior (no real account data). Internal checks fail when the route is wrong even with 200.
14. **Doubled-param scan:** a regex fixture alone misses template literals and encode/append quirks and falsely flags safe code.
15. **Data:** report drift separately from structural failure; parse JSON strictly including duplicate keys, nulls, and real canonical references.
16. **Report path:** protect the report path against aliases; no-clobber.
17. **External blocked/unknown never fatal.**
18. **No CI** without separate explicit permission.
