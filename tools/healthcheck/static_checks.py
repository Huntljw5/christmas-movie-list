"""Read-only, offline checks for the Christmas Movie Archive."""

import argparse
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import parse_qsl, urljoin, urlsplit


EXPECTED_COUNTS = {
    "total": 2891,
    "debateCards": 20,
    "v38BeyondDistinct": 519,
    "animType": 526,
    "collectorEdition": 35,
    "presClass=edited": 332,
}
NULLABLE_ITEM_NUMBERS = {
    "yearNum", "runtime", "imdb", "letterboxd", "blended", "age",
    "rtCritic", "rtAudience",
}
SHARE_TAGS = {
    "og:title", "og:description", "og:image", "twitter:card", "twitter:image",
}
SITE_ORIGIN = "https://christmasmoviearchive.com/"


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError(f"invalid JSON constant {value}")


def _check_data(data, rows):
    errors = []

    def error(path, text):
        errors.append(f"{path}: {text}")

    def nonempty_string(value, path):
        if not isinstance(value, str) or not value.strip():
            error(path, "expected non-empty string")
            return False
        return True

    if not isinstance(data, dict):
        rows.append(("FAIL", "data", "data.json root must be an object"))
        return

    # Null has meaning for missing numerical ratings; it is not a valid reference.
    def check_nulls(value, path, item_field=None):
        if value is None:
            if item_field not in NULLABLE_ITEM_NUMBERS:
                error(path, "unexpected null")
        elif isinstance(value, dict):
            for key, child in value.items():
                check_nulls(child, f"{path}.{key}")
        elif isinstance(value, list):
            for index, child in enumerate(value):
                check_nulls(child, f"{path}[{index}]")

    for key, value in data.items():
        if key != "items":
            check_nulls(value, key)

    for key in ("total", "v38BeyondDistinct"):
        if type(data.get(key)) is not int or data[key] < 0:
            error(key, "expected non-negative integer")
    items = data.get("items")
    if not isinstance(items, list):
        error("items", "expected array")
        items = []
    cards = data.get("debateCards")
    if not isinstance(cards, list):
        error("debateCards", "expected array")
        cards = []

    ids = set()
    for index, item in enumerate(items):
        path = f"items[{index}]"
        if not isinstance(item, dict):
            error(path, "expected object")
            continue
        for key, value in item.items():
            check_nulls(value, f"{path}.{key}", key if key in NULLABLE_ITEM_NUMBERS else None)
        ident = item.get("id")
        if nonempty_string(ident, f"{path}.id"):
            if ident in ids:
                error(f"{path}.id", f"duplicate id {ident!r}")
            ids.add(ident)
        for key in ("animType", "collectorEdition", "presClass"):
            if key in item and not isinstance(item[key], str):
                error(f"{path}.{key}", "expected string")
        for key in NULLABLE_ITEM_NUMBERS:
            value = item.get(key)
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))):
                error(f"{path}.{key}", "expected number or null")

    def reference(value, path):
        if nonempty_string(value, path) and value not in ids:
            error(path, f"unknown item id {value!r}")

    for index, card in enumerate(cards):
        path = f"debateCards[{index}]"
        if not isinstance(card, dict):
            error(path, "expected object")
        else:
            reference(card.get("id"), f"{path}.id")

    for index, item in enumerate(items):
        if not isinstance(item, dict) or "moreLike" not in item:
            continue
        refs = item["moreLike"]
        if not isinstance(refs, list):
            error(f"items[{index}].moreLike", "expected array")
            continue
        for n, ref in enumerate(refs):
            reference(ref, f"items[{index}].moreLike[{n}]")

    for group, children, ref_fields in (
        ("countdown", "days", ("id", "opener")),
        ("editorialShelves", "picks", ("id",)),
    ):
        if group not in data:
            continue
        entries = data[group]
        if not isinstance(entries, list):
            error(group, "expected array")
            continue
        for i, entry in enumerate(entries):
            path = f"{group}[{i}]"
            if not isinstance(entry, dict):
                error(path, "expected object")
                continue
            nested = entry.get(children)
            if not isinstance(nested, list):
                error(f"{path}.{children}", "expected array")
                continue
            for j, child in enumerate(nested):
                child_path = f"{path}.{children}[{j}]"
                if not isinstance(child, dict):
                    error(child_path, "expected object")
                    continue
                for field in ref_fields:
                    if field == "id" or field in child:
                        reference(child.get(field), f"{child_path}.{field}")

    if "idAliases" in data:
        aliases = data["idAliases"]
        if not isinstance(aliases, dict):
            error("idAliases", "expected object")
        else:
            for key, value in aliases.items():
                nonempty_string(key, "idAliases key")
                reference(value, f"idAliases[{key!r}]")

    if errors:
        rows.extend(("FAIL", "data", detail) for detail in errors)
    else:
        rows.append(("PASS", "data", "Structure and canonical references are valid"))

    actual = {
        "total": data.get("total"),
        "debateCards": len(cards) if isinstance(data.get("debateCards"), list) else None,
        "v38BeyondDistinct": data.get("v38BeyondDistinct"),
        "animType": sum(bool(i.get("animType")) for i in items if isinstance(i, dict)),
        "collectorEdition": sum(bool(i.get("collectorEdition")) for i in items if isinstance(i, dict)),
        "presClass=edited": sum(i.get("presClass") == "edited" for i in items if isinstance(i, dict)),
    }
    for key, expected in EXPECTED_COUNTS.items():
        value = actual[key]
        rows.append(("PASS" if value == expected else "WARN", "drift",
                     f"{key}: {value!r} (baseline {expected})"))


class _ShareParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags = set()
        self.redirects = []
        self.scripts = []
        self.in_script = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta":
            name = (attrs.get("property") or attrs.get("name") or "").lower()
            if (attrs.get("content") or "").strip():
                self.tags.add(name)
            if (attrs.get("http-equiv") or "").lower() == "refresh":
                match = re.search(r"(?:^|;)\s*url\s*=\s*(.+)", attrs.get("content") or "", re.I)
                if match:
                    self.redirects.append(match.group(1).strip(" \t'\""))
        if tag == "link" and "canonical" in (attrs.get("rel") or "").lower().split() and (attrs.get("href") or "").strip():
            self.tags.add("canonical")
        if tag == "script":
            self.in_script = True

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_script = False

    def handle_data(self, text):
        if self.in_script:
            self.scripts.append(text)


def _known_target(target, ids, base=SITE_ORIGIN):
    try:
        url = urlsplit(urljoin(base, target))
        if url.scheme not in ("http", "https") or url.hostname != "christmasmoviearchive.com" or url.username or url.password or url.port not in (None, 80, 443) or url.fragment:
            return False
        pairs = parse_qsl(url.query, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        return False
    if len(dict(pairs)) != len(pairs):
        return False
    query = dict(pairs)
    if url.path == "/elf-bowling/":
        return not query
    if url.path != "/":
        return False
    if not query:
        return True
    if query in ({"view": "debate"}, {"view": "uncut"}, {"view": "uncut", "col": "1"},
                 {"view": "uncut", "all": "1"}, {"view": "shelves"}, {"view": "countdown"},
                 {"tab": "all", "beyond": "any"},
                 {"tab": "all", "max": "30", "family": "10", "santa": "1"}):
        return True
    return set(query) == {"view", "card"} and query["view"] == "debate" and query["card"] in ids


def _check_share(root, data, rows):
    share = root / "share"
    if not share.exists():
        rows.append(("SKIPPED", "share", "share/ does not exist"))
        return
    if not share.is_dir():
        rows.append(("WARN", "share", "share/ is not a directory"))
        return
    try:
        files = sorted(share.rglob("index.html"))
    except OSError as exc:
        rows.append(("WARN", "share", f"Cannot enumerate share/: {exc}"))
        return
    if not files:
        rows.append(("WARN", "share", "No share stubs found"))
    ids = {i["id"] for i in data.get("debateCards", []) if isinstance(i, dict) and isinstance(i.get("id"), str)} if isinstance(data, dict) and isinstance(data.get("debateCards"), list) else set()
    for path in files:
        label = str(path.relative_to(root))
        try:
            parser = _ShareParser()
            parser.feed(path.read_text(encoding="utf-8"))
            parser.close()
        except (OSError, UnicodeError, ValueError) as exc:
            rows.append(("WARN", "share", f"{label}: cannot read HTML: {exc}"))
            continue
        missing = sorted((SHARE_TAGS | {"canonical"}) - parser.tags)
        rows.append(("WARN" if missing else "PASS", "share",
                     f"{label}: " + (f"missing metadata: {', '.join(missing)}" if missing else "metadata present")))
        for script in parser.scripts:
            parser.redirects.extend(re.findall(
                r"""(?:window\.)?(?:location(?:\.href)?\s*=\s*|location\.(?:replace|assign)\s*\(\s*)['"]([^'"]+)['"]""",
                script, re.I))
        if not parser.redirects:
            rows.append(("WARN", "share", f"{label}: redirect missing or not statically recognizable"))
        elif all(_known_target(target, ids, urljoin(SITE_ORIGIN, label)) for target in parser.redirects):
            rows.append(("PASS", "share", f"{label}: redirect targets known deep links"))
        else:
            rows.append(("WARN", "share", f"{label}: redirect target is not a known deep link"))


def run_static(root):
    """Return (parsed data or None, [(status, category, detail), ...]); never use network."""
    root = Path(root)
    rows = []
    data = None
    try:
        with (root / "data.json").open(encoding="utf-8") as file:
            data = json.load(file, object_pairs_hook=_unique_object, parse_constant=_invalid_constant)
    except (OSError, UnicodeError, ValueError, RecursionError) as exc:
        rows.append(("FAIL", "data", f"Cannot parse data.json: {exc}"))
    else:
        try:
            _check_data(data, rows)
        except RecursionError:
            rows.append(("FAIL", "data", "Data nesting exceeds validation limit"))

    try:
        cname = (root / "CNAME").read_bytes()
        valid = cname == b"christmasmoviearchive.com"
        rows.append(("PASS" if valid else "FAIL", "CNAME",
                     "CNAME matches exactly" if valid else "CNAME must be christmasmoviearchive.com without newline"))
    except OSError as exc:
        rows.append(("FAIL", "CNAME", f"Cannot read CNAME: {exc}"))

    for name in ("index.html", "elf-bowling/index.html"):
        try:
            text = (root / name).read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            rows.append(("FAIL", "GoatCounter", f"{name}: cannot read: {exc}"))
            continue
        rows.extend(_goatcounter_rows(name, text))

    _check_share(root, data, rows)
    try:
        result = subprocess.run(
            ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(root),
             "status", "--porcelain=v1", "-z", "--untracked-files=all"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
        )
        if result.returncode:
            rows.append(("SKIPPED", "untracked", "Git status unavailable"))
        else:
            untracked = [entry[3:].decode("utf-8", "replace") for entry in result.stdout.split(b"\0")
                         if entry.startswith(b"?? ") and not entry[3:].startswith(b"tools/healthcheck/")]
            if untracked:
                rows.extend(("WARN", "untracked", name) for name in untracked)
            else:
                rows.append(("PASS", "untracked", "No unexpected untracked files"))
    except OSError as exc:
        rows.append(("SKIPPED", "untracked", f"Git status unavailable: {exc}"))
    return data, rows



JS_TYPES = {"", "module", "text/javascript", "application/javascript", "text/ecmascript",
            "application/ecmascript"}
GOATCOUNTER_ENDPOINT = "https://christmasmoviearchive.goatcounter.com/count"
# Privacy Option A (draft PR #1, c92ff2b): fail closed at count time. Only the bare page
# or an exact allowlisted ?view= route is counted; the referrer is suppressed.
OPTION_A_CONFIG = {
    "index.html": 'window.goatcounter = { no_events: true, referrer: "", path() { const s = location.search; if (s === "") return "/"; if (["?view=countdown","?view=debate","?view=shelves","?view=uncut"].includes(s)) return "/" + s; return null; } };',
    "elf-bowling/index.html": 'window.goatcounter = { no_events: true, referrer: "", path() { return location.search === "" ? "/elf-bowling/" : null; } };',
}
LEGACY_PATH = re.compile(
    r"\b(?:window\.)?goatcounter\s*=\s*\{[^}]*\bpath\s*:\s*function\s*\(\s*p\s*\)\s*\{([^}]*)\}", re.S)
LEGACY_STRIP = re.compile(r"""p\s*\.\s*split\s*\(\s*['"]\?['"]\s*\)\s*\[\s*0\s*\]""")


def _strip_js_comments(source):
    """Remove // and /* */ comments, leaving string and template literal contents intact."""
    out, i, n, quote = [], 0, len(source), None
    while i < n:
        c = source[i]
        if quote:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(source[i + 1])
                i += 2
                continue
            if c == quote:
                quote = None
            i += 1
            continue
        if c in "'\"`":
            quote = c
            out.append(c)
            i += 1
            continue
        if source.startswith("//", i):
            j = source.find("\n", i)
            i = n if j < 0 else j
            continue
        if source.startswith("/*", i):
            j = source.find("*/", i + 2)
            i = n if j < 0 else j + 2
            out.append(" ")
            continue
        out.append(c)
        i += 1
    return "".join(out)


class _InlineScripts(HTMLParser):
    """Collect executable inline script bodies and GoatCounter loaders."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.bodies = []
        self.loader = False
        self._current = None

    def handle_starttag(self, tag, attrs):
        if tag != "script":
            return
        attrs = dict(attrs)
        src = attrs.get("src")
        if (attrs.get("data-goatcounter") == GOATCOUNTER_ENDPOINT
                and src in ("//gc.zgo.at/count.js", "https://gc.zgo.at/count.js")):
            self.loader = True
        if src is None and (attrs.get("type") or "").strip().lower() in JS_TYPES:
            self._current = []

    def handle_endtag(self, tag):
        if tag == "script" and self._current is not None:
            self.bodies.append("".join(self._current))
            self._current = None

    def handle_data(self, data):
        if self._current is not None:
            self._current.append(data)


def _normalize_js(source):
    return re.sub(r"\s+", " ", source).strip()


def _goatcounter_rows(name, text):
    """Check the loader and the active GoatCounter config of one page.

    Accepts only privacy Option A (exact reviewed config as the whole body of an
    executable inline script). The older leaky main-branch config whose path function
    strips the query is reported as FAIL (NON-OPTION-A).
    Only executable inline scripts are inspected, with JavaScript comments removed, so a
    commented-out or non-script copy of a config cannot make a page pass.
    """
    parser = _InlineScripts()
    parser.feed(text)
    parser.close()
    bodies = [_strip_js_comments(body) for body in parser.bodies]
    rows = [("PASS" if parser.loader else "FAIL", "GoatCounter",
             f"{name}: " + ("snippet present" if parser.loader else "snippet missing or changed"))]
    expected = _normalize_js(OPTION_A_CONFIG[name])
    if any(_normalize_js(body) == expected for body in bodies):
        rows.append(("PASS", "GoatCounter", f"{name}: privacy Option A config (fail closed at count time)"))
        return rows
    legacy = False
    for body in bodies:
        match = LEGACY_PATH.search(body)
        if match and LEGACY_STRIP.search(match.group(1)):
            legacy = True
    if legacy:
        rows.append(("FAIL", "GoatCounter",
                     f"{name}: legacy main-branch query-stripping config is not privacy Option A (NON-OPTION-A)"))
    elif any("goatcounter" in body for body in bodies):
        rows.append(("FAIL", "GoatCounter",
                     f"{name}: active config is neither privacy Option A nor a query-stripping legacy path"))
    else:
        rows.append(("FAIL", "GoatCounter", f"{name}: no active GoatCounter config"))
    return rows

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args(argv)
    _, rows = run_static(args.root)
    for status, category, detail in rows:
        print(f"{status}\t{category}\t{detail}")
    return int(any(status == "FAIL" for status, _, _ in rows))


if __name__ == "__main__":
    raise SystemExit(main())
