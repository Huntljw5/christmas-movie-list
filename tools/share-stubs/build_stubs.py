#!/usr/bin/env python3
import html
import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import quote


ROOT = Path(__file__).resolve().parents[2]
SITE = "https://christmasmoviearchive.com"
IMAGE = f"{SITE}/og-card-v38.png"


def escape(value):
    return html.escape(str(value), quote=True)


def target_url(query):
    return f"{SITE}/{query}"


def make_page(path, title, description, target):
    stub_url = f"{SITE}/{path}/"
    canonical = target_url(target)
    target_json = json.dumps("/" + target, ensure_ascii=True).replace("<", "\\u003c")
    title, description = escape(title), escape(description)
    label = escape(title)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<meta name="description" content="{description}">
<link rel="canonical" href="{escape(canonical)}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Christmas Movie Archive">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{description}">
<meta property="og:url" content="{escape(stub_url)}">
<!-- Replace the fallback image URL with the approved C5 image URL after C5 merges. -->
<meta property="og:image" content="{IMAGE}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="Christmas Movie Archive — {title}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{title}">
<meta name="twitter:description" content="{description}">
<meta name="twitter:image" content="{IMAGE}">
</head>
<body>
<main>
<h1>{title}</h1>
<p>{description}</p>
<a id="continue" href="{escape('/' + target)}">Continue to {label}</a>
</main>
<script>
(function () {{
  "use strict";
  var target = {target_json};
  var allowed = ["utm_source", "utm_medium", "utm_campaign"];
  var seen = Object.create(null);
  var invalid = Object.create(null);
  var values = Object.create(null);

  location.search.slice(1).split("&").forEach(function (part) {{
    if (!part) return;
    var equals = part.indexOf("=");
    var rawKey = equals < 0 ? part : part.slice(0, equals);
    var rawValue = equals < 0 ? "" : part.slice(equals + 1);
    var key;
    try {{
      key = decodeURIComponent(rawKey.replace(/\\+/g, " "));
    }} catch (error) {{
      return;
    }}
    if (allowed.indexOf(key) < 0) return;
    if (rawKey !== key || seen[key]) invalid[key] = true;
    seen[key] = true;
    if (rawValue.length > 64 || !/^[A-Za-z0-9._-]+$/.test(rawValue)) invalid[key] = true;
    values[key] = rawValue;
  }});

  var tracking = [];
  allowed.forEach(function (key) {{
    if (seen[key] && !invalid[key]) tracking.push(key + "=" + values[key]);
  }});
  var destination = target;
  if (tracking.length) destination += (target.indexOf("?") < 0 ? "?" : "&") + tracking.join("&");
  document.getElementById("continue").href = destination;
  location.replace(destination);
}})();
</script>
</body>
</html>
"""


def main():
    data = json.loads((ROOT / "data.json").read_text(encoding="utf-8"))
    pages = [
        (
            "share/debate",
            "Christmas Movie Debate — Christmas Movie Archive",
            "Compare the debate cards for Die Hard and Gremlins: "
            f"{data['debateCards'][0]['verdict']} and {data['debateCards'][1]['verdict']}.",
            "?view=debate",
        ),
        (
            "share/debate/die-hard-vs-gremlins",
            "Die Hard vs. Gremlins — Christmas Movie Debate",
            "Visit the debate view, featuring Die Hard and Gremlins among its movie cards.",
            "?view=debate",
        ),
        (
            "share/uncut",
            "Uncut Christmas Movies — Christmas Movie Archive",
            "Uncut-view note for The Muppet Christmas Carol (1992): "
            + next(
                item["bestUncut"]
                for item in data["items"]
                if item["id"] == "m:the-muppet-christmas-carol:1992"
            ),
            "?view=uncut",
        ),
        (
            "share/family",
            "Family Night — Christmas Movie Archive",
            "Browse the archive with its Family Night viewing filters.",
            "?tab=all&max=30&family=10&santa=1",
        ),
        (
            "share/beyond",
            "Beyond Christmas — Christmas Movie Archive",
            f"Explore {data['v38BeyondDistinct']} distinct titles in the archive's Beyond category.",
            "?tab=all&beyond=any",
        ),
    ]

    debate_pages = []
    seen_ids = set()
    for card in data["debateCards"]:
        if card["id"] in seen_ids:
            raise ValueError(f"Duplicate debate card id: {card['id']}")
        seen_ids.add(card["id"])
        match = re.fullmatch(r"m:([a-z0-9-]+):(\d{4})", card["id"])
        if not match:
            raise ValueError(f"Unexpected debate card id: {card['id']}")
        slug, year = match.groups()
        debate_pages.append((card, slug, year))

    while True:
        slug_counts = Counter(slug for _, slug, _ in debate_pages)
        if all(count == 1 for count in slug_counts.values()):
            break
        debate_pages = [
            (card, f"{slug}-{year}" if slug_counts[slug] > 1 else slug, year)
            for card, slug, year in debate_pages
        ]

    for card, slug, year in debate_pages:
        description = (
            f"{card['title']} ({card['year']}): {card['verdict']} "
            f"({card['meterPct']}% Christmas meter)."
        )
        pages.append(
            (
                f"share/debate/{slug}",
                f"{card['title']} ({card['year']}) — Christmas Movie Debate",
                description,
                "?view=debate&card=" + quote(card["id"], safe=""),
            )
        )

    for path, title, description, target in pages:
        output = ROOT / path / "index.html"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            make_page(path, title, description, target), encoding="utf-8"
        )
    print(f"Wrote {len(pages)} share stubs.")


if __name__ == "__main__":
    main()
