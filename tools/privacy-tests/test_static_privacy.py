#!/usr/bin/env python3
"""Offline regression checks for the site's GoatCounter configuration."""

import json
import re
import shutil
import subprocess
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parents[2]
EXPECTED = {
    "index.html": 'window.goatcounter = { no_events: true, referrer: "", path() { const s = location.search; if (s === "") return "/"; if (["?view=countdown","?view=debate","?view=shelves","?view=uncut"].includes(s)) return "/" + s; return null; } };',
    "elf-bowling/index.html": 'window.goatcounter = { no_events: true, referrer: "", path() { return location.search === "" ? "/elf-bowling/" : null; } };',
}
CONFIG = re.compile(r"window\s*\.\s*goatcounter\s*=\s*\{.*?\}\s*;", re.DOTALL)
ASSIGNMENT = re.compile(r"window\s*\.\s*goatcounter\s*=(?!=)")
# Any other mention of the GoatCounter global (bracket access, property overrides such as
# window.goatcounter.path = ..., manual count/visit calls written as goatcounter['count'](...))
# could bypass the reviewed config, so each counted page must mention it exactly three times:
# once in the config assignment, once in the loader data-goatcounter attribute, and once in the
# endpoint host christmasmoviearchive.goatcounter.com.
GOATCOUNTER_MENTION = re.compile(r"goatcounter", re.IGNORECASE)
# Legacy GoatCounter path logic from main 50f9b69. Checked only on pages that load or
# configure GoatCounter, because unrelated pages (for example the C3 health-checker fixture
# tools/healthcheck/fixtures/url-builders.html) legitimately use location.href.split('?')[0].
LEGACY_PATH_LOGIC = re.compile(
    r"\.split\s*\(\s*['\"]\?['\"]\s*\)\s*\[\s*0\s*\]"
    r"|new\s+URLSearchParams\s*\([^)]*\)\s*\.\s*get\s*\(\s*['\"]view['\"]",
    re.IGNORECASE,
)

FORBIDDEN = re.compile(
    r"goatcounter\s*\.\s*(?:count|visit)\s*\(|data-goatcounter-settings"
    r"|google-analytics|googletagmanager|(?<![\w-])gtag\s*\(|plausible\.(?:io|js)"
    r"|(?:cdn|api)\.segment\.(?:com|io)|analytics\.js|matomo|facebook\.com/tr"
    r"|connect\.facebook\.net|(?<![\w])fbq\s*\(",
    re.IGNORECASE,
)


class Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.loaders = []
        self.policies = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "data-goatcounter" in attrs:
            self.loaders.append((tag, attrs, self.getpos()[0]))
        if tag == "meta" and attrs.get("http-equiv", "").lower() == "referrer-policy":
            self.policies.append(attrs.get("content", ""))
        if tag == "meta" and attrs.get("name", "").lower() == "referrer":
            self.policies.append(attrs.get("content", ""))


def tracked_html():
    output = subprocess.check_output(
        # Include untracked, non-ignored pages so a newly added page is checked before commit.
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "*.html"],
        cwd=ROOT,
    )
    return sorted({p.decode() for p in output.split(b"\0") if p})


class StaticPrivacy(unittest.TestCase):
    def test_tracked_pages(self):
        pages = tracked_html()
        self.assertTrue(set(EXPECTED).issubset(pages))
        for name in pages:
            with self.subTest(page=name):
                text = (ROOT / name).read_text(encoding="utf-8")
                tags = Tags()
                tags.feed(text)
                self.assertIsNone(FORBIDDEN.search(text), f"{name}: forbidden analytics or legacy path logic")
                if tags.loaders or name in EXPECTED:
                    self.assertEqual(
                        len(GOATCOUNTER_MENTION.findall(text)), 3,
                        f"{name}: unexpected extra reference to goatcounter (override, bracket access or manual call)",
                    )
                self.assertFalse(any("unsafe-url" in p.lower() for p in tags.policies))
                if tags.loaders or CONFIG.search(text) or name in EXPECTED:
                    self.assertIsNone(LEGACY_PATH_LOGIC.search(text), f"{name}: legacy GoatCounter path logic")
                configs = list(CONFIG.finditer(text))
                assignments = list(ASSIGNMENT.finditer(text))
                if tags.loaders or assignments or name in EXPECTED:
                    self.assertEqual(len(tags.loaders), 1)
                    self.assertEqual(len(assignments), 1)
                    self.assertEqual(len(configs), 1)
                    tag, attrs, loader_line = tags.loaders[0]
                    self.assertEqual(tag, "script")
                    src = urlparse(attrs.get("src", ""))
                    self.assertIn(src.scheme, ("", "https"))
                    self.assertEqual((src.netloc, src.path, src.query, src.fragment),
                                     ("gc.zgo.at", "/count.js", "", ""))
                    self.assertLess(text.count("\n", 0, configs[0].start()) + 1, loader_line)
                    self.assertIn(name, EXPECTED, "new counted page needs an explicit privacy policy")
                    # Source equality also excludes untested branches and fallback behavior.
                    self.assertEqual(configs[0].group(), EXPECTED[name])

    def test_path_callback_in_node(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node unavailable; exact configuration source is checked instead")
        searches = ["", "?view=countdown", "?view=debate", "?view=shelves", "?view=uncut",
                    "?view=countdown&track=family", "?q=SYNTHMARK123", "?tab=all&q=elf",
                    "?foo=bar", "?view=unknown", "?view=countdown&view=debate",
                    "?view=COUNTDOWN", "?view=countdown&", "?%76iew=countdown",
                    "?view=%63ountdown", "?view="]
        for name in EXPECTED:
            with self.subTest(page=name):
                config = CONFIG.search((ROOT / name).read_text(encoding="utf-8")).group()
                program = """
const vm = require('node:vm');
const [config, searches] = JSON.parse(process.argv[1]);
console.log(JSON.stringify(searches.map(search => {
  const c = {window: {}, location: {search}};
  vm.runInNewContext(config, c, {timeout: 1000});
  return c.window.goatcounter.path();
})));
"""
                actual = json.loads(subprocess.check_output(
                    [node, "-e", program, json.dumps([config, searches])], text=True
                ))
                allowed = {s: "/" + s for s in searches[1:5]} if name == "index.html" else {}
                allowed[""] = "/" if name == "index.html" else "/elf-bowling/"
                self.assertEqual(actual, [allowed.get(s) for s in searches])

    def test_cname(self):
        self.assertEqual((ROOT / "CNAME").read_text(encoding="utf-8"), "christmasmoviearchive.com")


if __name__ == "__main__":
    unittest.main(verbosity=2)
