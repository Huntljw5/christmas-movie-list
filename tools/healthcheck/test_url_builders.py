import unittest
from pathlib import Path

from url_builders import find_doubled_queries


HERE = Path(__file__).resolve().parent


class DoubledQueryTests(unittest.TestCase):
    def assert_detected(self, source):
        self.assertTrue(find_doubled_queries(source), source)

    def assert_safe(self, source):
        self.assertEqual(find_doubled_queries(source), [], source)

    def test_fixture(self):
        source = (HERE / "fixtures" / "url-builders.html").read_text()
        findings = find_doubled_queries(source)
        self.assertEqual(len(findings), 2)
        self.assertTrue(any("line 8:" in finding for finding in findings))

    def test_direct_and_indirect_builders(self):
        examples = [
            'location.href + "?view=uncut"',
            "window.location.search + '?view=uncut'",
            'document["URL"] + "?x=1"',
            'const loc = window.location; const a = loc.href; const b = a; b + "?v=1"',
            'let url = document.URL; url += "?v=1"',
            'const q = "?view=uncut"; location.href.concat(q)',
            'location.href + (ok ? "?view=1" : "&view=1")',
            'location.href + (location.href.includes("?") ? "?bad" : "&bad")',
            '`${location.href}?view=uncut`',
            '`${location.search}${"?view=uncut"}`',
            'location.href + encodeURIComponent("?view=uncut")',
            r'location.href + "\x3fview=uncut"',
            'location.href + "%253Fview=uncut"',
            'location.href.toString() + "?view=uncut"',
            '<a onclick="location.href += \'?view=uncut\'">link</a>',
            '<a href="javascript:location.href += \'?view=uncut\'">link</a>',
        ]
        for example in examples:
            with self.subTest(example=example):
                self.assert_detected(example)

    def test_repeated_view_literals(self):
        for example in [
            '"https://example.test/?view=uncut?view=uncut"',
            '"?view=uncut" + "?view=uncut"',
            '<a href="/?view=uncut?view=uncut">link</a><script></script>',
            '"%3Fview=uncut%3Fview=uncut"',
        ]:
            with self.subTest(example=example):
                self.assert_detected(example)

    def test_safe_patterns(self):
        examples = [
            'location.href.split("?")[0] + "?view=uncut"',
            'location.pathname + "?view=uncut"',
            'location.origin + location.pathname + "?view=uncut"',
            'new URLSearchParams(location.search).set("view", "uncut")',
            'location.href.includes("?")',
            'location.href + (location.href.includes("?") ? "&view=x" : "?view=x")',
            'const sep = location.href.includes("?") ? "&" : "?"; location.href + sep',
            'const x = "location.href + ?view=uncut";',
            '// location.href + "?view=uncut"\nconst x = 1;',
            '/* location.href + "?view=uncut" */',
            'const pattern = /location.href\\?view=/;',
            'let url = location.href; url = "/"; url += "?view=uncut";',
            '<script type="application/json">{"s":"location.href + \'?view=x\'"}</script>',
            '<script type="application/ld+json">{"s":"?view=x?view=y"}</script>',
        ]
        for example in examples:
            with self.subTest(example=example):
                self.assert_safe(example)

    def test_large_embedded_json_is_not_javascript(self):
        source = ('<script type="application/json">{"items":"' +
                  "location.href + '?view=x' " * 200_000 + '"}</script>'
                  '<script>location.href + "?view=uncut"</script>')
        findings = find_doubled_queries(source)
        self.assertEqual(len(findings), 1)

    def test_repository_html_baseline(self):
        root = HERE.parents[1]
        for path in (root / "index.html", root / "elf-bowling" / "index.html"):
            with self.subTest(path=path):
                self.assert_safe(path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
