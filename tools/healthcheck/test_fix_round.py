import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import check
import external
import static_checks

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LOADER = ('<script data-goatcounter="https://christmasmoviearchive.goatcounter.com/count"\n'
          '        async src="//gc.zgo.at/count.js"></script>')


def page(config):
    return "<html><head><script>\n" + config + "\n</script>\n" + LOADER + "</head><body></body></html>"


def gc(name, text):
    return static_checks._goatcounter_rows(name, text)


class GoatCounterOptionATests(unittest.TestCase):
    def test_option_a_configs_pass(self):
        for name, config in static_checks.OPTION_A_CONFIG.items():
            with self.subTest(name=name):
                rows = gc(name, page(config))
                self.assertTrue(all(r[0] == "PASS" for r in rows), rows)
                self.assertIn("Option A", rows[1][2])

    def test_option_a_for_other_page_fails(self):
        rows = gc("elf-bowling/index.html", page(static_checks.OPTION_A_CONFIG["index.html"]))
        self.assertEqual(rows[1][0], "FAIL")

    def test_legacy_query_stripping_still_passes(self):
        legacy = ("window.goatcounter = { path: function(p) { var base = p.split('?')[0];"
                  " return base; } };")
        rows = gc("index.html", page(legacy))
        self.assertEqual(rows[1][0], "PASS")

    def test_commented_out_configs_do_not_pass(self):
        option_a = static_checks.OPTION_A_CONFIG["index.html"]
        bad = "window.goatcounter = { path() { return location.search; } };"
        cases = [
            "<html><head><!-- <script>" + option_a + "</script> --><script>" + bad + "</script>" + LOADER + "</head></html>",
            page(bad + "\n// " + option_a),
            page(bad + "\n/* " + option_a + " */"),
            page("/* p.split('?')[0] */ window.goatcounter = { path: function(p) { return p; } };"),
            "<html><head><script type=\"application/json\">" + option_a + "</script><script>" + bad + "</script>" + LOADER + "</head></html>",
        ]
        for text in cases:
            with self.subTest(text=text[:60]):
                self.assertEqual(gc("index.html", text)[1][0], "FAIL")

    def test_extra_code_beside_option_a_fails(self):
        config = static_checks.OPTION_A_CONFIG["index.html"]
        rows = gc("index.html", page(config + " window.goatcounter.path = function(p) { return p; };"))
        self.assertEqual(rows[1][0], "FAIL")

    def test_comment_stripping_keeps_strings(self):
        src = 'var a = "http://x"; // c\nvar b = \'/*\'; /* z */ var c = 1;'
        out = static_checks._strip_js_comments(src)
        self.assertIn('"http://x"', out)
        self.assertIn("'/*'", out)
        self.assertNotIn("// c", out)
        self.assertNotIn("/* z */", out)


class ReportAliasTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.root = self.tmp / "root"
        self.root.mkdir()
        for rel in ("index.html", "CNAME", "data.json"):
            shutil.copy(ROOT / rel, self.root / rel)
        shutil.copytree(ROOT / "elf-bowling", self.root / "elf-bowling")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_check(self, report, *extra):
        return subprocess.run([sys.executable, "-B", str(HERE / "check.py"), "--offline",
                               "--root", str(self.root), "--report", str(report), *extra],
                              capture_output=True, text=True).returncode

    def test_input_symlink_alias_is_refused_with_overwrite(self):
        outside = self.tmp / "outside.md"
        outside.write_text("ORIGINAL")
        (self.root / "data.json").unlink()
        (self.root / "data.json").symlink_to(outside)
        self.assertEqual(self.run_check(outside, "--overwrite"), 2)
        self.assertEqual(outside.read_text(), "ORIGINAL")

    def test_input_hardlink_alias_is_refused(self):
        outside = self.tmp / "hard.md"
        outside.write_text("HARD")
        (self.root / "data.json").unlink()
        os.link(outside, self.root / "data.json")
        self.assertEqual(self.run_check(outside, "--overwrite"), 2)
        self.assertEqual(outside.read_text(), "HARD")

    def test_dangling_input_symlink_target_is_refused(self):
        target = self.tmp / "later.md"
        (self.root / "data.json").unlink()
        (self.root / "data.json").symlink_to(target)
        self.assertEqual(self.run_check(target), 2)
        self.assertFalse(target.exists())

    def test_report_symlink_is_refused(self):
        victim = self.tmp / "victim.md"
        victim.write_text("VICTIM")
        link = self.tmp / "report.md"
        link.symlink_to(victim)
        self.assertEqual(self.run_check(link, "--overwrite"), 2)
        self.assertTrue(link.is_symlink())
        self.assertEqual(victim.read_text(), "VICTIM")

    def test_ordinary_report_still_written(self):
        report = self.tmp / "ok.md"
        self.assertEqual(self.run_check(report), 0)
        self.assertIn("Health report", report.read_text())


class UrlRetentionTests(unittest.TestCase):
    MARKS = ["SYNTHPATHTOKEN", "OPAQUESECRETVALUE", "TWICEENC", "REFSECRET"]

    def test_reports_do_not_retain_paths_or_query_values(self):
        data = {"watchUrl": [
            "https://example.com/reset/SYNTHPATHTOKEN",
            "https://example.com/a?id=OPAQUESECRETVALUE",
            "https://example.com/a?v=%2554WICEENC",
            "https://example.com/a?ref=REFSECRET",
            "https://www.youtube.com/watch?v=ms5Ga6kNvHM",
        ]}
        with mock.patch.object(socket, "getaddrinfo", side_effect=AssertionError("DNS")):
            results = external.check_external(data)
        text = repr(results)
        for mark in self.MARKS + ["ms5Ga6kNvHM", "/reset/", "watch?"]:
            self.assertNotIn(mark, text)
        self.assertIn("/items" if "/items" in text else "/watchUrl/0", text)

    def test_query_values_fail_closed_by_shape(self):
        self.assertIsNone(external._normalize("https://example.com/a?id=OPAQUESECRETVALUE")[0])
        self.assertIsNone(external._normalize("https://example.com/a?ref=abc")[0])
        self.assertIsNone(external._normalize("https://example.com/a?v=%253Cscript%253E")[0])
        self.assertIsNone(external._normalize("https://example.com/a?id=%25252541BCDEFGHIJ")[0])
        self.assertIsNotNone(external._normalize("https://example.com/a?v=dQw4w9WgXcQ")[0])
        self.assertIsNotNone(external._normalize("https://www.blu-ray.com/news/?id=25516")[0])

    def test_real_data_classification_counts_unchanged(self):
        data = json.loads((ROOT / "data.json").read_text(encoding="utf-8"))
        results = external.check_external(data)
        self.assertEqual(len(results), 3361)
        self.assertTrue(all("[path#" in r[1] for r in results))


class SummaryTests(unittest.TestCase):
    def test_blocked_and_unknown_counted_separately(self):
        summary, _ = check.render([("BLOCKED", "x", "y"), ("UNKNOWN", "x", "y")])
        self.assertIn("BLOCKED: 1", summary)
        self.assertIn("UNKNOWN: 1", summary)
        self.assertNotIn("BLOCKED/UNKNOWN", summary)


class BrowserFlagTests(unittest.TestCase):
    def test_missing_browser_dependencies_fail_instead_of_skip(self):
        import browser
        with mock.patch.object(browser.shutil, "which", return_value=None):
            rows, note = browser.run_browser(ROOT)
        self.assertEqual(rows[0][0], "FAIL")
        self.assertEqual(note, "unavailable")


if __name__ == "__main__":
    unittest.main()
