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

    def test_legacy_query_stripping_fails_as_non_option_a(self):
        legacy = ("window.goatcounter = { path: function(p) { var base = p.split('?')[0];"
                  " return base; } };")
        rows = gc("index.html", page(legacy))
        self.assertEqual(rows[1][0], "FAIL")
        self.assertIn("NON-OPTION-A", rows[1][2])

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
        # This branch's pages carry the pre-Option-A analytics config, which the strict
        # GoatCounter check reports as FAIL, so the exit code is 1; the report is still written.
        self.assertEqual(self.run_check(report), 1)
        text = report.read_text()
        self.assertIn("Health report", text)
        fails = [line for line in text.splitlines() if line.startswith("| FAIL |")]
        self.assertTrue(fails and all("NON-OPTION-A" in line for line in fails), fails)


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



class StrictPrivacyTests(unittest.TestCase):
    """Fix round 2: legacy analytics config fails; skipped external links are reported as not verified."""

    def test_real_main_branch_legacy_configs_fail(self):
        for name in ("index.html", "elf-bowling/index.html"):
            with self.subTest(name=name):
                text = (ROOT / name).read_text(encoding="utf-8")
                self.assertIn("p.split('?')[0]", text)
                rows = gc(name, text)
                self.assertEqual(rows[1][0], "FAIL", rows)
                self.assertIn("NON-OPTION-A", rows[1][2])

    def test_legacy_config_fails_even_with_commented_option_a_copy(self):
        legacy = ("window.goatcounter = { path: function(p) { var base = p.split('?')[0];"
                  " return base; } };")
        option_a = static_checks.OPTION_A_CONFIG["index.html"]
        for text in (page(legacy + "\n/* " + option_a + " */"),
                     "<html><head><!-- <script>" + option_a + "</script> --><script>" + legacy + "</script>" + LOADER + "</head></html>"):
            with self.subTest(text=text[:50]):
                self.assertEqual(gc("index.html", text)[1][0], "FAIL")

    def test_commented_legacy_copy_does_not_fail_option_a_page(self):
        option_a = static_checks.OPTION_A_CONFIG["index.html"]
        legacy = "window.goatcounter = { path: function(p) { return p.split('?')[0]; } };"
        rows = gc("index.html", page(option_a + "\n/* " + legacy + " */"))
        self.assertEqual(rows[1][0], "PASS", rows)

    def test_skipped_external_checks_are_reported_not_verified(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "report.md"
            proc = subprocess.run([sys.executable, "-B", str(HERE / "check.py"), "--offline",
                                   "--report", str(report)], capture_output=True, text=True)
            data = json.loads((ROOT / "data.json").read_text(encoding="utf-8"))
            skipped = len(external.check_external(data))
            self.assertGreater(skipped, 0)
            self.assertIn(f"NOTE: {skipped} external citation checks SKIPPED — not verified.", proc.stdout)
            self.assertIn(f"{skipped} external citation checks were SKIPPED and are NOT verified", report.read_text())


class BrowserAnalyticsSeverityTests(unittest.TestCase):
    """Fix round 2: a page that should not send analytics but does is FAIL, not WARN."""

    # Fix round 3 moved this decision into analytics_eval.cjs, so these check behavior.
    def evaluate(self, route, expect, counts):
        return ExactAnalyticsTests.evaluate(self, route, expect, counts)

    def test_unexpected_count_is_fail(self):
        count = {"url": "https://christmasmoviearchive.goatcounter.com/count?p=%2F%3Fview%3Ddebate", "method": "POST",
                 "postData": "", "headers": {"referer": ""}}
        self.assertEqual(self.evaluate("/?view=debate&card=x", False, [count])["status"], "FAIL")

    def test_marker_or_query_leak_is_still_fail(self):
        count = {"url": "https://christmasmoviearchive.goatcounter.com/count?p=%2F%3Fview%3DSYNTHMARK123", "method": "GET",
                 "postData": "", "headers": {"referer": ""}}
        self.assertEqual(self.evaluate("/?view=SYNTHMARK123", False, [count])["status"], "FAIL")
        self.assertEqual(self.evaluate("/?view=SYNTHMARK123", True, [count])["status"], "FAIL")




class DirectExecutionTests(unittest.TestCase):
    """Fix round 3: running this file directly must run every test discovery runs."""

    def count(self, output):
        import re
        match = re.search(r"^Ran (\d+) tests?", output, re.M)
        self.assertIsNotNone(match, output)
        return int(match.group(1))

    def run_tests(self, *args):
        proc = subprocess.run([sys.executable, "-B", *args], cwd=HERE, capture_output=True, text=True,
                              env={**os.environ, "HEALTHCHECK_TEST_CHILD": "1"})
        return proc.returncode, proc.stdout + proc.stderr

    def test_direct_execution_runs_every_test(self):
        if os.environ.get("HEALTHCHECK_TEST_CHILD"):
            self.skipTest("nested run")
        direct_code, direct = self.run_tests(str(HERE / "test_fix_round.py"))
        disc_code, discovered = self.run_tests("-m", "unittest", "discover", "-s", str(HERE), "-p", "test_fix_round.py")
        self.assertEqual((direct_code, disc_code), (0, 0), direct + discovered)
        self.assertEqual(self.count(direct), self.count(discovered))


class ReportOverwriteProtectionTests(unittest.TestCase):
    """Fix round 3: the report must never overwrite or alias an inspected file."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.root = self.tmp / "root"
        self.root.mkdir()
        for rel in ("index.html", "CNAME", "data.json"):
            shutil.copy(ROOT / rel, self.root / rel)
        shutil.copytree(ROOT / "elf-bowling", self.root / "elf-bowling")
        self.outside = self.tmp / "outside"
        self.outside.mkdir()
        (self.outside / "index.html").write_text("OUTSIDE ELF PAGE")
        self.count_js = self.tmp / "count.js"
        shutil.copy("/workspace/mvhc143_privacy_option_a/count.js", self.count_js) if Path(
            "/workspace/mvhc143_privacy_option_a/count.js").exists() else self.count_js.write_text("// pinned copy unavailable")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_check(self, report, *extra):
        return subprocess.run([sys.executable, "-B", str(HERE / "check.py"), "--offline",
                               "--root", str(self.root), "--report", str(report), *extra],
                              capture_output=True, text=True)

    def assert_refused(self, proc, target, original):
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertRegex(proc.stderr, "unsafe report path|Cannot write report")
        self.assertEqual(Path(target).read_text(), original)

    def test_folder_symlink_target_is_protected(self):
        shutil.rmtree(self.root / "elf-bowling")
        os.symlink(self.outside, self.root / "elf-bowling")
        for extra in ((), ("--overwrite",)):
            with self.subTest(extra=extra):
                proc = self.run_check(self.outside / "index.html", *extra)
                self.assert_refused(proc, self.outside / "index.html", "OUTSIDE ELF PAGE")

    def test_hard_link_to_inspected_file_is_protected(self):
        alias = self.tmp / "alias.md"
        os.link(self.root / "data.json", alias)
        before = (self.root / "data.json").read_text()
        self.assert_refused(self.run_check(alias, "--overwrite"), alias, before)

    def test_path_inside_inspected_root_is_refused(self):
        before = (self.root / "index.html").read_text()
        self.assert_refused(self.run_check(self.root / "index.html", "--overwrite"), self.root / "index.html", before)
        proc = self.run_check(self.root / "new-report.md")
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertFalse((self.root / "new-report.md").exists())

    def test_symlinked_directory_leading_into_root_is_refused(self):
        link = self.tmp / "root-link"
        os.symlink(self.root, link)
        before = (self.root / "index.html").read_text()
        self.assert_refused(self.run_check(link / "index.html", "--overwrite"), self.root / "index.html", before)

    def test_external_count_js_is_protected(self):
        before = self.count_js.read_text()
        self.assert_refused(self.run_check(self.count_js, "--overwrite", "--count-js", str(self.count_js)),
                            self.count_js, before)
        hard = self.tmp / "count-hard.js"
        os.link(self.count_js, hard)
        self.assert_refused(self.run_check(hard, "--overwrite", "--count-js", str(self.count_js)),
                            self.count_js, before)
        sym = self.tmp / "count-sym.js"
        os.symlink(self.count_js, sym)
        proc = self.run_check(sym, "--overwrite", "--count-js", str(self.count_js))
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertEqual(self.count_js.read_text(), before)

    def test_folder_symlink_cycle_terminates_and_fresh_report_is_written(self):
        os.symlink(self.root, self.root / "loop")
        report = self.tmp / "fresh.md"
        proc = self.run_check(report)
        self.assertIn(proc.returncode, (0, 1), proc.stderr)
        self.assertIn("Health report", report.read_text())


NODE_EVAL = r'''
const a = require(process.argv[1]);
const input = JSON.parse(require("fs").readFileSync(0, "utf8"));
process.stdout.write(JSON.stringify(a.evaluateAnalytics(input.route, input.expectCount, input.route,
  input.counts, input.loaderReqs || [], "SYNTHMARK123")));
'''


class ExactAnalyticsTests(unittest.TestCase):
    """Fix round 3: exact counted path, payload (query and POST body) inspection."""

    BASE = "https://christmasmoviearchive.goatcounter.com/count"

    def evaluate(self, route, expect, counts, loaders=None):
        proc = subprocess.run(["node", "-e", NODE_EVAL, str(HERE / "analytics_eval.cjs")],
                              input=json.dumps({"route": route, "expectCount": expect, "counts": counts,
                                                "loaderReqs": loaders or []}),
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def get(self, query):
        return {"url": self.BASE + "?" + query, "method": "GET", "postData": "", "headers": {"referer": ""}}

    def post(self, body, query=""):
        return {"url": self.BASE + ("?" + query if query else ""), "method": "POST", "postData": body,
                "headers": {"referer": ""}}

    def test_exact_expected_paths_pass_for_get_and_post(self):
        self.assertEqual(self.evaluate("/", True, [self.get("p=%2F")])["status"], "PASS")
        self.assertEqual(self.evaluate("/", True, [self.post("p=%2F")])["status"], "PASS")
        self.assertEqual(self.evaluate("/?view=debate", True,
                                      [self.post("p=%2F%3Fview%3Ddebate&q=%3Fview%3Ddebate")])["status"], "PASS")
        self.assertEqual(self.evaluate("/elf-bowling/", True, [self.get("p=%2Felf-bowling%2F")])["status"], "PASS")

    def test_wrong_counted_path_without_marker_fails(self):
        for count in (self.get("p=%2Fwrong"), self.post("p=%2Fwrong"), self.get("p=%2F")):
            route = "/?view=debate" if count["url"].endswith("p=%2F") else "/"
            with self.subTest(count=count, route=route):
                result = self.evaluate(route, True, [count])
                self.assertEqual(result["status"], "FAIL", result)
                self.assertIn("is not the expected", result["note"])

    def test_post_body_leak_is_detected(self):
        leak = self.post("p=%2F&q=%3Futm_source%3DSYNTHMARK123")
        result = self.evaluate("/", True, [leak])
        self.assertEqual(result["status"], "FAIL", result)
        beacon = self.post(json.dumps({"p": "/", "r": "https://example.test/?utm_source=SYNTHMARK123"}))
        self.assertEqual(self.evaluate("/", True, [beacon])["status"], "FAIL")
        unexpected = self.post("p=%2F%3Futm_source%3DSYNTHMARK123")
        self.assertEqual(self.evaluate("/?utm_source=SYNTHMARK123", False, [unexpected])["status"], "FAIL")

    def test_payload_q_and_r_must_match_contract(self):
        self.assertEqual(self.evaluate("/", True, [self.post("p=%2F&q=%3Fother%3D1")])["status"], "FAIL")
        self.assertEqual(self.evaluate("/", True, [self.post("p=%2F&r=https%3A%2F%2Fexample.test%2F")])["status"], "FAIL")

    def test_pages_that_must_not_count_fail_on_any_request(self):
        self.assertEqual(self.evaluate("/?view=debate&card=x", False, [])["status"], "PASS")
        self.assertEqual(self.evaluate("/?view=debate&card=x", False, [self.get("p=%2F%3Fview%3Ddebate")])["status"], "FAIL")
        self.assertEqual(self.evaluate("/?view=debate&card=x", False, [self.post("p=%2F%3Fview%3Ddebate")])["status"], "FAIL")

    def test_duplicate_counts_fail_and_missing_count_warns(self):
        self.assertEqual(self.evaluate("/", True, [self.get("p=%2F"), self.post("p=%2F")])["status"], "FAIL")
        self.assertEqual(self.evaluate("/", True, [])["status"], "WARN")

    def test_browser_script_uses_exact_evaluator_and_captures_post_bodies(self):
        src = (HERE / "browser_checks.cjs").read_text(encoding="utf-8")
        self.assertIn("evaluateAnalytics(route, expectCount, route", src)
        self.assertIn("req.postData()", src)
        self.assertIn("method: req.method()", src)


if __name__ == "__main__":
    unittest.main()
