# C1: Per-View Open Graph / X Card Static Share Stubs (Copilot assignment, Wave C)

Purpose: link-preview crawlers don't run JavaScript, so `/?view=debate`, `/?view=uncut`, `/?tab=all&beyond=any` and the Family Night link all unfurl as the same generic "The Ultimate Christmas Movie List" card. Static stubs on real paths give each view its own title, description and image on GitHub Pages, then send visitors to the matching deep link.

## Assignment header
| Field | Value |
| --- | --- |
| Repo | `Huntljw5/christmas-movie-list` (live at https://christmasmoviearchive.com) |
| Base branch | `main` |
| Base commit | `50f9b69b94f2acd79557fcc8085a0e651fc21349` ("GoatCounter: strip existing query from path so ?view= isn't duplicated") |
| Working branch | `wave-c/c1-share-stubs` |
| Dependency | Parallel with C2, C3, C4 on Dec 26 (independent paths). No upstream dependency. |
| Status | **STAGED ONLY.** The Dec 26 code hold is in force. Nothing gets branched, committed, opened as a PR, or sent to Copilot until Jeffery approves on or after Dec 26, 2026. |
| Operating memo | `JEFF-SHARED-GITHUB-ENGINEERING-GUIDANCE-2026-12-22` |

## Workflow (memo steps, in order)
1. Jeffery approves this task on or after Dec 26.
2. Re-verify the base right before branching: `git fetch origin && git rev-parse origin/main`. If it isn't `50f9b69b94f2acd79557fcc8085a0e651fc21349`, record the new SHA in the PR and re-check the file allowlist.
3. Create branch `wave-c/c1-share-stubs` from that commit.
4. Commit a small assignment file (this document's acceptance criteria) to the branch, e.g. `share/ASSIGNMENT.md`.
5. Open a **draft** PR into `main`.
6. Post a PR conversation comment starting with `@copilot` (the block below).
7. Confirm Copilot acknowledged and actually started.
8. Copilot implements and commits.
9. An independent reviewer inspects the diff, runs the verification commands, and challenges Copilot's claims.
10. Record the results. Jeffery decides on the merge. **No auto-merge.**

## File ownership
**Allowlist (create only):**
- `share/debate/index.html`
- `share/debate/<slug>/index.html` for each of the 20 `debateCards[]`. **Canonical ID-based slugs:** slug = the id without its `m:` prefix and trailing `:YYYY` (e.g. `m:die-hard:1988` → `share/debate/die-hard/`, `m:on-her-majesty-s-secret-service:1969` → `share/debate/on-her-majesty-s-secret-service/`), **and if two ids would produce the same slug, append the year suffix** (e.g. `share/debate/<slug>-<YYYY>/`) so every slug is unique and deterministic. At `50f9b69` there are no collisions among the 20 ids; the rule still applies to future catalog changes.
- `share/debate/die-hard-vs-gremlins/index.html` (optional matchup page; it is **general debate navigation** to `/?view=debate`, not a stored comparison feature)
- `share/uncut/index.html`, `share/family/index.html`, `share/beyond/index.html`
- `tools/share-stubs/build_stubs.py` (optional generator that rebuilds the stubs from `data.json`)
- `share/ASSIGNMENT.md` (the small assignment file committed in workflow step 4)

**Do Not Touch:** `index.html`, `data.json`, `CNAME`, `elf-bowling/**`, `.nojekyll`, `README.md`, all `og-card*.png` / favicon / apple-touch-icon images, the GoatCounter snippets, and the other C-tasks' paths: `tools/social-cards/**` (C2), `tools/healthcheck/**` and `.github/**` (C3), `robots.txt`, `sitemap.xml`, `guides/**`, `tools/seo/**` (C4), `assets/social/**`, `docs/**` (C5). C1 may *reference* `/assets/social/...` image URLs but must not create them.

## Stub targets
| Stub | Redirect target | Canonical |
| --- | --- | --- |
| `/share/debate/` | `/?view=debate` | `https://christmasmoviearchive.com/?view=debate` |
| `/share/debate/<slug>/` | `/?view=debate&card=<debateCards[].id>` | same as target |
| `/share/debate/die-hard-vs-gremlins/` | `/?view=debate` | `https://christmasmoviearchive.com/?view=debate` |
| `/share/uncut/` | `/?view=uncut` | `https://christmasmoviearchive.com/?view=uncut` |
| `/share/family/` | `/?tab=all&max=30&family=10&santa=1` | same as target |
| `/share/beyond/` | `/?tab=all&beyond=any` | same as target |

## Copy-paste @copilot instruction
````text
@copilot Implement C1 on this existing draft PR and branch (wave-c/c1-share-stubs). Create static share stub pages so each site view gets its own Open Graph / X card preview.

Scope: create files only under share/ (plus optional tools/share-stubs/build_stubs.py). Do NOT modify index.html, data.json, CNAME, elf-bowling/, .nojekyll, README.md, any og-card*.png, robots.txt, sitemap.xml, guides/, assets/, tools/social-cards/, tools/healthcheck/ or docs/. Do not run any site generator.

Create:
- share/debate/index.html -> redirects to /?view=debate
- share/debate/<slug>/index.html for every entry in data.json debateCards[] (20 total). Canonical ID-based slugs: slug = the debateCards[].id with the "m:" prefix and trailing ":YYYY" removed, e.g. m:die-hard:1988 -> share/debate/die-hard/. If two ids would produce the same slug, append the year suffix (-YYYY) so slugs stay unique. Redirect to /?view=debate&card=<that exact id>, with the id URL-encoded.
- share/debate/die-hard-vs-gremlins/index.html -> redirects to /?view=debate (general debate navigation, not a stored comparison).
- share/uncut/index.html -> /?view=uncut
- share/family/index.html -> /?tab=all&max=30&family=10&santa=1
- share/beyond/index.html -> /?tab=all&beyond=any

Each stub must contain:
- <meta charset> and viewport; a unique <title> and <meta name="description">.
- og:type=website, og:site_name=Christmas Movie Archive, og:title, og:description, og:url (the stub's own absolute https://christmasmoviearchive.com/share/... URL), og:image, og:image:width, og:image:height, og:image:alt.
- twitter:card=summary_large_image, twitter:title, twitter:description, twitter:image.
- <link rel="canonical" href="<the redirect target as an absolute URL>">. No robots noindex.
- og:image: use https://christmasmoviearchive.com/og-card-v38.png, the already-committed 1200x630 fallback, with correct og:image:width=1200, og:image:height=630 and og:image:alt, because assets/social/ does not exist until C5 merges. Never reference a future or missing image just because its path is documented; approved C5 1200x630 OG assets would be swapped in later under a separate approval. Add an HTML comment marking where the C5 image URL goes later.
- Fixed same-origin redirect target: always the site root path "/" on this origin. Never build the target from inbound input, and never follow an absolute or protocol-relative URL from the query.
- Query handling: the target's own keys (view, card, tab, max, family, santa, col, all, beyond) are authoritative. From inbound params, forward ONLY the allowlisted tracking keys utm_source, utm_medium and utm_campaign, each with a bounded value (e.g. max 64 chars, [A-Za-z0-9._-] only). Drop everything else: params that could change filters, the item, or saved/watched state, personal data, duplicate tracking values, encoded duplicates (e.g. %75tm_source), unexpected params and fragments. Append kept params with "&" if the target already contains "?", otherwise "?". Never produce two "?" or a repeated view=.
- Escaping: HTML-escape every value placed in attributes or text, and URL-encode the card id in query strings. No raw identifiers or untrusted data interpolated unescaped.
- Use location.replace() for the JS redirect. For no-JS visitors show a visible "Continue to ..." link to the target; avoid a meta-refresh race that drops approved tracking params or traps users (if a meta refresh is kept, it must not lose approved tracking params and must leave the visible link usable).
- Analytics: do not add a new or redundant tracking hit without a separate policy decision; a stub view plus the destination view could double-count. The existing path function accepts untrusted arbitrary view values, so do not change it in C1; just report what you observe.

Copy rules: use only facts from data.json. Examples: debateCards[] entries for Die Hard (meterPct 91, verdict "Nakatomi Christmas Party MVP") and Gremlins (meterPct 94, verdict "Do Not Feed After Midnight Mass"); items[] m:the-muppet-christmas-carol:1992 bestUncut for the Uncut stub; total 2891; v38BeyondDistinct 519. The site is free and ad-free. Do not invent numbers, runtimes or streaming claims. Model the head on elf-bowling/index.html, which already has canonical and og:site_name.

When done, list every file you created and confirm git diff --name-only against main contains only share/ (and tools/share-stubs/ if used).
````

## Acceptance criteria
1. Every stub is served with HTTP 200 by a local static server and has exactly one of each required tag (title, description, og:title, og:description, og:url, og:image, twitter:card, twitter:title, twitter:image, canonical).
2. Every `og:image` URL points at the already-committed 1200×630 fallback `/og-card-v38.png`, with `og:image:width` 1200, `og:image:height` 630 and a meaningful `og:image:alt`. No stub references a future or missing C5 image.
3. There are 20 per-card debate stubs with unique canonical ID-based slugs (year suffix on any collision). Each `card=` value, **URL-decoded**, equals exactly one real `debateCards[].id`; every one of the 20 ids is mapped exactly once. A `%3A` in the URL is fine only if it decodes to the exact id; there is no blanket `%3A` exemption.
4. Redirects land on the exact fixed same-origin target. `/share/uncut/?utm_source=x` lands on `/?view=uncut&utm_source=x`. Only allowlisted tracking keys (`utm_source`, `utm_medium`, `utm_campaign`) with bounded values are forwarded; target keys stay authoritative. Duplicate tracking values, encoded duplicates, unexpected params (e.g. `?item=`, `?saved=`, `?tab=` overrides), fragments, and malicious absolute URLs are dropped. No redirect ever produces two `?` or a repeated `view=`.
5. Browser checks prove the target view **and selected item** actually rendered (client state, not just the page title): JS redirect lands on the exact path and params; the no-JS visible "Continue to ..." link works; desktop and mobile widths and back-button behavior are checked. A headless Chrome title alone does not prove client state.
6. Analytics: no redundant tracking hit is added without a separate policy. Synthetic captured requests show one intended pageview per visit and normalized route categories, with no personal identifiers or UTM noise.
7. The diff contains only files under `share/` (and optional `tools/share-stubs/`).
8. **Zero paid overages:** included Copilot Pro+ capacity only. No purchases or plan changes. **No auto-merge.**

## Local verification commands (reviewer, repo root)
Use the **Replacement verification** block at the end of this file (HTML-parser tag checks, URL-decoded id mapping, parsed-URL redirect assertions, rendered-state browser checks). The earlier `grep -c` counts, the tautological `s.count('?')>=0` check and the title-only Chrome check were removed per Dot's PR #73 review.

## Dot PR #73 required edits (applied locally Wed Dec 23, 2026)
Source: `/workspace/christmas_movies/incoming/bridge/pr-73/2026-12-23_CHRISTMAS_WAVE_C_PLAN_002_REPLY.md`. These are part of the acceptance criteria before any dispatch.

9. **Slugs:** canonical ID-based unique slugs, year suffix on collisions. Mapping verified for all 20 ids and **24 required paths** (4 view stubs + 20 card stubs); **25 only if the matchup stub is explicitly included**.
10. **Matchup stub:** general debate navigation, not a stored comparison feature.
11. **Escaping:** HTML-escape attributes and text; URL-encode ids; tests decode to the exact id (no blanket `%3A` exemption). Exactly one canonical, one title, one description, and the required OG and Twitter tags. No raw identifiers or untrusted data interpolated.
12. **Redirect target:** fixed same-origin root; tracking-key allowlist (`utm_source`, `utm_medium`, `utm_campaign`) with bounded values; target keys authoritative; drop duplicate tracking values, encoded duplicates, unexpected params/fragments and malicious absolute URLs.
13. **Fallback:** explicit no-JS visible link; avoid a meta-refresh race that drops approved tracking or traps users. Test JS exact path/params, rendered target view and selected item, desktop/mobile/back behavior.
14. **Analytics:** stub + destination can double-count; no redundant hit without separate policy; confirm one intended pageview and normalized route categories via synthetic captured requests.
15. **Validation method:** the tautological `s.count('?')>=0` check is removed and replaced by parsed-URL assertions. `grep` counts are not exact validation; use an HTML parser. Chrome title alone doesn't prove client state.
16. **Canonical vs og:url:** the canonical points at the redirect target while `og:url` is the stub's own URL; that difference is intentional.
17. **SEO:** redirect-only stubs are not substantive SEO landing pages; no sitemap listing of duplicate canonical stub paths by default.
18. **OG fallback:** already-committed 1200×630 `/og-card-v38.png` with correct alt/dimensions until approved C5 OG assets exist.

### Replacement verification (reviewer, repo root) — supersedes the old `grep -c` / `s.count('?')` / title-only checks
```bash
git diff --name-only main...HEAD                      # only share/** (plus tools/share-stubs/** if used)
git diff main...HEAD -- CNAME index.html data.json elf-bowling/ README.md   # must be empty
python3 -m http.server 8000 --bind 127.0.0.1 &
python3 - <<'PY'
import json, glob, os
from html.parser import HTMLParser
from urllib.parse import urlsplit, parse_qs, unquote
d = json.load(open('data.json')); ids = {c['id'] for c in d['debateCards']}
class P(HTMLParser):
    def __init__(s):
        super().__init__(); s.tags = []; s.text = []
    def handle_starttag(s, tag, attrs): s.tags.append((tag, dict(attrs)))
    def handle_startendtag(s, tag, attrs): s.tags.append((tag, dict(attrs)))
    def handle_data(s, data): s.text.append(data)
files = sorted(glob.glob('share/**/index.html', recursive=True))
print('stub files:', len(files), '(expect 24, or 25 if matchup included)')
mapped = []
for f in files:
    p = P(); p.feed(open(f, encoding='utf-8').read())
    meta = [a for t, a in p.tags if t == 'meta']; links = [a for t, a in p.tags if t == 'link']
    n = lambda pred: sum(1 for a in (meta + links) if pred(a))
    counts = {
      'title': sum(1 for t, a in p.tags if t == 'title'),
      'description': n(lambda a: a.get('name') == 'description'),
      'canonical': n(lambda a: a.get('rel') == 'canonical'),
      'og:title': n(lambda a: a.get('property') == 'og:title'),
      'og:description': n(lambda a: a.get('property') == 'og:description'),
      'og:url': n(lambda a: a.get('property') == 'og:url'),
      'og:image': n(lambda a: a.get('property') == 'og:image'),
      'og:image:width': n(lambda a: a.get('property') == 'og:image:width'),
      'og:image:height': n(lambda a: a.get('property') == 'og:image:height'),
      'og:image:alt': n(lambda a: a.get('property') == 'og:image:alt'),
      'twitter:card': n(lambda a: a.get('name') == 'twitter:card'),
      'twitter:title': n(lambda a: a.get('name') == 'twitter:title'),
      'twitter:image': n(lambda a: a.get('name') == 'twitter:image'),
    }
    bad = {k: v for k, v in counts.items() if v != 1}
    img = [a.get('content') for a in meta if a.get('property') == 'og:image']
    w = [a.get('content') for a in meta if a.get('property') == 'og:image:width']
    h = [a.get('content') for a in meta if a.get('property') == 'og:image:height']
    ok_img = img == ['https://christmasmoviearchive.com/og-card-v38.png'] and w == ['1200'] and h == ['630']
    for a in meta + links:
        for v in a.values():
            if v and 'card=' in v:
                q = parse_qs(urlsplit(v).query, keep_blank_values=True)
                mapped += [unquote(x) for x in q.get('card', [])]
    hrefs = [a.get('href') for t, a in p.tags if t == 'a']
    print(f, 'BAD_TAGS=' + str(bad) if bad else 'tags_ok', 'fallback_og_ok' if ok_img else 'OG_CHECK ' + str((img, w, h)), 'visible_links=', len(hrefs))
print('card ids mapped:', len(mapped), 'unique:', len(set(mapped)), 'unknown:', sorted(set(mapped) - ids), 'unmapped ids:', sorted(ids - set(mapped)))
slugs = [os.path.basename(os.path.dirname(f)) for f in files if f.startswith('share/debate/') and f.count('/') == 3]
print('debate slug count:', len(slugs), 'duplicate slugs:', sorted({s for s in slugs if slugs.count(s) > 1}))
PY
# Redirect behavior: drive each case in a real browser (Playwright or headless Chrome via DevTools) and assert the
# PARSED final URL (path + query), not a substring count, plus the rendered view and selected card in the DOM:
#   /share/uncut/?utm_source=x                      -> /?view=uncut&utm_source=x
#   /share/uncut/?utm_source=x&utm_source=y          -> duplicate tracking value dropped
#   /share/uncut/?%75tm_source=x                     -> encoded duplicate dropped
#   /share/debate/die-hard/?item=m:gremlins:1984    -> unexpected param dropped; card stays m:die-hard:1988
#   /share/uncut/?next=https://example.com/          -> absolute URL dropped; stays same-origin
#   /share/family/?tab=all#frag                      -> fragment not carried
#   each /share/debate/<slug>/                       -> /?view=debate&card=<exact id>, and that card is rendered
# Also: with JavaScript disabled, the visible "Continue to ..." link reaches the target; check desktop and mobile
# widths and the back button. Capture analytics requests synthetically and confirm one intended pageview per visit.
```
