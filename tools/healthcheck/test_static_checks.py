import contextlib
import copy
import io
import json
from pathlib import Path
import socket
import subprocess
import unittest
from unittest import mock

import static_checks as checks


HTML = """<script>window.goatcounter = { path: function(p) {
    return p.split('?')[0]; } };</script>
<script src="//gc.zgo.at/count.js"
 data-goatcounter="https://christmasmoviearchive.goatcounter.com/count"></script>"""
LOADER_TAG = ('<script data-goatcounter="https://christmasmoviearchive.goatcounter.com/count"\n'
              '        async src="//gc.zgo.at/count.js"></script>')
# Privacy Option A configs (draft PR #1); the strict check passes only these.
OPTION_A_MAIN = "<script>" + checks.OPTION_A_CONFIG["index.html"] + "</script>\n" + LOADER_TAG
OPTION_A_BOWLING = "<script>" + checks.OPTION_A_CONFIG["elf-bowling/index.html"] + "</script>\n" + LOADER_TAG
STUB = """<meta property="og:title" content="Title">
<meta property="og:description" content="Description">
<meta property="og:image" content="https://example.com/image.png">
<meta name="twitter:card" content="summary">
<meta name="twitter:image" content="/image.png">
<link href="/" rel="canonical">
<meta http-equiv="refresh" content="0; URL=/?view=debate&amp;card=a">"""
DATA = {
    "total": 1, "v38BeyondDistinct": 519,
    "items": [{"id": "a", "runtime": None, "moreLike": ["a"]}],
    "debateCards": [{"id": "a"}],
    "countdown": [{"days": [{"id": "a", "opener": "a"}]}],
    "editorialShelves": [{"picks": [{"id": "a"}]}],
    "idAliases": {"old": "a"},
}


@contextlib.contextmanager
def virtual_site(data=None, *, raw=None, cname=b"christmasmoviearchive.com",
                 main=OPTION_A_MAIN, bowling=OPTION_A_BOWLING, share=None, status=b""):
    root = Path("/virtual")
    files = {
        root / "data.json": json.dumps(DATA if data is None else data) if raw is None else raw,
        root / "CNAME": cname,
        root / "index.html": main,
        root / "elf-bowling/index.html": bowling,
    }
    if share is not None:
        files[root / "share/test/index.html"] = share

    def open_file(path, *args, **kwargs):
        if path not in files:
            raise FileNotFoundError(str(path))
        return io.StringIO(files[path])

    def read_text(path, *args, **kwargs):
        if path not in files:
            raise FileNotFoundError(str(path))
        return files[path]

    def read_bytes(path):
        if path not in files:
            raise FileNotFoundError(str(path))
        return files[path]

    def exists(path):
        return path == root / "share" and share is not None

    def rglob(path, pattern):
        return iter([root / "share/test/index.html"])

    result = subprocess.CompletedProcess([], 0, stdout=status, stderr=b"")
    with mock.patch.object(Path, "open", open_file), \
         mock.patch.object(Path, "read_text", read_text), \
         mock.patch.object(Path, "read_bytes", read_bytes), \
         mock.patch.object(Path, "exists", exists), \
         mock.patch.object(Path, "is_dir", return_value=True), \
         mock.patch.object(Path, "rglob", rglob), \
         mock.patch.object(checks.subprocess, "run", return_value=result), \
         mock.patch.object(socket, "socket", side_effect=AssertionError("network used")):
        yield root


class StaticChecksTest(unittest.TestCase):
    def run_site(self, **kwargs):
        with virtual_site(**kwargs) as root:
            return checks.run_static(root)

    def assert_row(self, rows, status, category, text):
        self.assertTrue(any(s == status and c == category and text in d
                            for s, c, d in rows), rows)

    def test_valid_data_and_drift_are_distinct(self):
        data, rows = self.run_site()
        self.assertEqual(data, DATA)
        self.assert_row(rows, "PASS", "data", "valid")
        self.assert_row(rows, "WARN", "drift", "total")
        self.assert_row(rows, "PASS", "CNAME", "exactly")
        self.assert_row(rows, "SKIPPED", "share", "does not exist")
        self.assertFalse(any(s == "FAIL" for s, _, _ in rows))

    def test_strict_json_and_bad_roots(self):
        for raw in ('{"x":1,"x":2}', '{"items":[{"x":1,"x":2}]}',
                    '{"total":NaN}', '{"total":', 'null', '[]'):
            with self.subTest(raw=raw):
                _, rows = self.run_site(raw=raw)
                self.assert_row(rows, "FAIL", "data", "")

    def test_invalid_shapes_nulls_references_and_duplicate_ids(self):
        variants = [
            ("items", None, "items"),
            ("debateCards", [None], "debateCards[0]"),
            ("total", True, "total"),
            ("idAliases", {"x": "missing"}, "idAliases"),
            ("countdown", [{"days": [{"id": "missing"}]}], "countdown"),
            ("editorialShelves", [{"picks": [{"id": None}]}], "editorialShelves"),
        ]
        for key, value, text in variants:
            with self.subTest(key=key):
                data = copy.deepcopy(DATA)
                data[key] = value
                _, rows = self.run_site(data=data)
                self.assert_row(rows, "FAIL", "data", text)
        for item, text in [
            ({"id": None}, "id"),
            ({"id": "a", "moreLike": ["missing"]}, "moreLike"),
            ({"id": "a", "moreLike": "a"}, "moreLike"),
            ({"id": "a", "runtime": "90"}, "runtime"),
            ({"id": "a", "collectorEdition": None}, "collectorEdition"),
            ({"id": "a", "extra": {"nested": None}}, "nested"),
        ]:
            with self.subTest(item=item):
                data = copy.deepcopy(DATA)
                data["items"] = [item]
                _, rows = self.run_site(data=data)
                self.assert_row(rows, "FAIL", "data", text)
        data = copy.deepcopy(DATA)
        data["items"].append({"id": "a"})
        _, rows = self.run_site(data=data)
        self.assert_row(rows, "FAIL", "data", "duplicate id")

    def test_drift_values_alone_do_not_fail(self):
        data = copy.deepcopy(DATA)
        data["total"] = 3000
        data["v38BeyondDistinct"] = 1
        _, rows = self.run_site(data=data)
        self.assert_row(rows, "WARN", "drift", "total")
        self.assert_row(rows, "WARN", "drift", "v38BeyondDistinct")
        self.assertFalse(any(s == "FAIL" for s, _, _ in rows))

    def test_cname_and_analytics_failures(self):
        _, rows = self.run_site(cname=b"christmasmoviearchive.com\n", main="<html></html>",
                                bowling=HTML.replace("p.split('?')[0]", "p"))
        self.assert_row(rows, "FAIL", "CNAME", "newline")
        self.assert_row(rows, "FAIL", "GoatCounter", "index.html: snippet")
        self.assert_row(rows, "FAIL", "GoatCounter", "elf-bowling/index.html: active config is neither")
        _, rows = self.run_site(main="<!-- " + HTML + " -->")
        self.assert_row(rows, "FAIL", "GoatCounter", "snippet")

    def test_share_metadata_redirects_and_unknown_target(self):
        _, rows = self.run_site(share=STUB)
        self.assert_row(rows, "PASS", "share", "metadata present")
        self.assert_row(rows, "PASS", "share", "known deep links")
        for target in ("https://evil.example/?view=debate&card=a", "/?view=debate&card=missing",
                       "/?view=uncut?view=uncut", "/?view=uncut&view=uncut"):
            with self.subTest(target=target):
                _, rows = self.run_site(share=f'<script>location.replace("{target}")</script>')
                self.assert_row(rows, "WARN", "share", "missing metadata")
                self.assert_row(rows, "WARN", "share", "not a known")
                self.assertFalse(any(s == "FAIL" for s, _, _ in rows))
        _, rows = self.run_site(share="<meta property=og:title content><script></script>")
        self.assert_row(rows, "WARN", "share", "missing metadata")
        self.assert_row(rows, "WARN", "share", "redirect missing")
        _, rows = self.run_site(share='<meta http-equiv><script>location.href="?view=uncut"</script>')
        self.assert_row(rows, "WARN", "share", "not a known")

    def test_untracked_files_and_git_unavailable(self):
        _, rows = self.run_site(status=b"?? tools/healthcheck/new.py\0?? desktop_top25.png\0")
        self.assert_row(rows, "WARN", "untracked", "desktop_top25.png")
        self.assertFalse(any("new.py" in d for _, _, d in rows))
        with virtual_site() as root, mock.patch.object(checks.subprocess, "run", side_effect=FileNotFoundError()):
            _, rows = checks.run_static(root)
        self.assert_row(rows, "SKIPPED", "untracked", "unavailable")

    def test_missing_data_is_safe_for_share(self):
        _, rows = self.run_site(raw="{", share=STUB)
        self.assert_row(rows, "FAIL", "data", "Cannot parse")
        self.assert_row(rows, "WARN", "share", "not a known")

    def test_current_repository_offline(self):
        # This branch is based on main, whose analytics config predates privacy Option A.
        # The strict GoatCounter check must FAIL exactly those legacy configs and nothing else.
        root = Path(__file__).resolve().parents[2]
        with mock.patch.object(socket, "socket", side_effect=AssertionError("network used")):
            data, rows = checks.run_static(root)
        self.assertIsInstance(data, dict)
        failures = [row for row in rows if row[0] == "FAIL"]
        self.assertTrue(all(c == "GoatCounter" and "NON-OPTION-A" in d for _, c, d in failures), failures)
        self.assertEqual(sorted(d.split(":")[0] for _, _, d in failures),
                         ["elf-bowling/index.html", "index.html"])


if __name__ == "__main__":
    unittest.main()
