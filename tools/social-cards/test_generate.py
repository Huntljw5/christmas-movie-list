import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import socket
import tempfile
import unittest
from unittest import mock

from PIL import Image


HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("social_cards", HERE / "generate.py")
cards = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cards)


class GeneratorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cards.verify_renderer()
        cls.data = json.loads(cards.DATA.read_text(encoding="utf-8"))
        cls.debates = cls.data["debateCards"]
        cls.items = cls.data["items"]

    def test_all_debates_and_profiles_are_deterministic(self):
        self.assertEqual(len({r["id"] for r in self.debates}), 20)
        for row in self.debates:
            record = cards.validate(row, "debate")
            for profile, height in (("post", 675), ("og", 630)):
                png = cards.render("debate", [record], profile)
                self.assertEqual(png, cards.render("debate", [record], profile))
                with Image.open(io.BytesIO(png)) as image:
                    self.assertEqual(image.size, (1200, height))
                    meta = json.loads(image.text["provenance"])
                    self.assertEqual(meta["records"], [record])
                    self.assertEqual(meta["collection"], "debateCards")

    def test_matchup_uncut_and_no_network(self):
        ids = ["s:frosty-the-snowman:1969", "m:the-muppet-christmas-carol:1992",
               "s:how-the-grinch-stole-christmas:1966", "m:cash-on-demand:1961"]
        with mock.patch.object(socket, "socket", side_effect=AssertionError("network used")):
            for profile in ("post", "og"):
                pair = [cards.validate(r, "debate") for r in self.debates[:2]]
                cards.render("matchup", pair, profile)
                for id_ in ids:
                    record = cards.validate(next(r for r in self.items if r.get("id") == id_), "uncut")
                    png = cards.render("uncut", [record], profile)
                    with Image.open(io.BytesIO(png)) as image:
                        self.assertEqual(json.loads(image.text["provenance"])["records"], [record])
        post = Image.open(io.BytesIO(cards.render("matchup", pair, "post")))
        og = Image.open(io.BytesIO(cards.render("matchup", pair, "og")))
        self.assertNotEqual(post.crop((0, 0, 1200, 630)).tobytes(), og.tobytes())

    def test_fit_and_input_rejection(self):
        record = cards.validate(self.debates[0], "debate")
        for value in (None, "x" * 1001, "bad\ntext", " trailing "):
            with self.subTest(value=value), self.assertRaises(cards.CardError):
                cards.validate({**record, "caseFor": value}, "debate")
        for id_ in ("../data.json", "m:a/../../b:1988", "m:a\\b:1988", "m:..:1988"):
            with self.subTest(id=id_), self.assertRaises(cards.CardError):
                cards.validate_id(id_)
        with self.assertRaisesRegex(cards.CardError, record["id"]):
            cards.render("debate", [{**record, "caseFor": "Long text " * 90}], "post")
        with self.assertRaisesRegex(cards.CardError, "glyph"):
            cards.render("debate", [{**record, "caseFor": "Text \U0010ffff"}], "post")

    def test_output_safety(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            source = path / "input"
            source.write_bytes(b"untouched")
            out = path / "out"
            out.mkdir()
            fd = cards.open_output_dir(out)
            inode = source.stat()
            protected = {(inode.st_dev, inode.st_ino)}
            try:
                cards.write_file(fd, "new.png", b"first", False, protected)
                with self.assertRaises(cards.CardError):
                    cards.write_file(fd, "new.png", b"second", False, protected)
                cards.write_file(fd, "new.png", b"second", True, protected)
                os.link(source, out / "hard.png")
                os.symlink(source, out / "sym.png")
                for name in ("hard.png", "sym.png"):
                    with self.subTest(name=name), self.assertRaises((cards.CardError, OSError)):
                        cards.write_file(fd, name, b"bad", True, protected)
                self.assertEqual(source.read_bytes(), b"untouched")
            finally:
                os.close(fd)
            os.symlink(out, path / "linked-dir")
            with self.assertRaises(OSError):
                cards.open_output_dir(path / "linked-dir")

    def test_collision_and_order(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "data.json"
            one = dict(self.debates[0])
            two = {**one, "id": "m:die-hard:1999", "year": "1999"}
            source.write_text(json.dumps({"debateCards": [one, two], "items": []}))
            with mock.patch.object(cards, "DATA", source), self.assertRaisesRegex(cards.CardError, "collision"):
                cards.main(["--all-debates", "--out", str(Path(temp) / "out")])
            with contextlib.redirect_stdout(io.StringIO()) as output:
                cards.main(["--uncut-top", "2", "--out", str(Path(temp) / "top")])
            eligible = sorted(r["id"] for r in self.items if all(r.get(k) is not None for k in cards.UNCUT_FIELDS if k != "collectorEdition"))
            expected = [cards.filename("uncut", [{"id": id_}]) for id_ in eligible[:2]]
            self.assertEqual(output.getvalue().splitlines(), expected)


class RendererPinTests(unittest.TestCase):
    def test_pinned_wheel_zlib_versions_are_accepted(self):
        from PIL import features
        cards.verify_renderer()
        self.assertIn(features.version("zlib"), cards.PINNED_ZLIB_VERSIONS)
        for reported in ("1.3.1", "1.3.1.zlib-ng"):
            with self.subTest(reported=reported), mock.patch.object(
                    cards.features, "version", side_effect=lambda lib, r=reported: r if lib == "zlib" else "2.14.3"):
                cards.verify_renderer()

    def test_other_zlib_versions_are_rejected(self):
        for reported in ("1.3", "1.3.2", "1.2.11", "2.3.3", None):
            with self.subTest(reported=reported), mock.patch.object(
                    cards.features, "version", side_effect=lambda lib, r=reported: r if lib == "zlib" else "2.14.3"):
                with self.assertRaisesRegex(cards.CardError, "renderer mismatch"):
                    cards.verify_renderer()


class BatchWriteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cards.verify_renderer()

    def run_cli(self, out, *extra):
        argv = ["--all-debates", "--out", str(out), *extra]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            cards.main(argv)

    def leftovers(self, out):
        return sorted(p.name for p in Path(out).iterdir() if p.name.startswith(".social-card-"))

    def test_late_existing_file_blocks_whole_batch(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "out"
            self.run_cli(out)
            names = sorted(p.name for p in out.iterdir())
            self.assertEqual(len(names), 20)
            last = out / names[-1]
            for p in out.iterdir():
                if p != last:
                    p.unlink()
            last.write_bytes(b"keep me")
            with self.assertRaisesRegex(cards.CardError, "exists"):
                self.run_cli(out)
            self.assertEqual(sorted(p.name for p in out.iterdir()), [names[-1]])
            self.assertEqual(last.read_bytes(), b"keep me")

    def test_late_symlink_blocks_whole_batch(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "out"
            self.run_cli(out)
            names = sorted(p.name for p in out.iterdir())
            victim = Path(temp) / "victim"
            victim.write_bytes(b"victim")
            for p in out.iterdir():
                p.unlink()
            os.symlink(victim, out / names[-1])
            for extra in ((), ("--overwrite",)):
                with self.subTest(extra=extra), self.assertRaises(cards.CardError):
                    self.run_cli(out, *extra)
                self.assertEqual(sorted(p.name for p in out.iterdir()), [names[-1]])
                self.assertTrue((out / names[-1]).is_symlink())
                self.assertEqual(victim.read_bytes(), b"victim")

    def test_injected_staging_failure_writes_nothing(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "out"
            real_stage = cards._stage
            calls = []

            def flaky(dir_fd, content):
                calls.append(1)
                if len(calls) == 7:
                    raise OSError("injected write failure")
                return real_stage(dir_fd, content)

            with mock.patch.object(cards, "_stage", side_effect=flaky), self.assertRaises(OSError):
                self.run_cli(out)
            self.assertEqual(list(out.iterdir()) if out.exists() else [], [])

    def test_injected_commit_failure_rolls_back_new_files(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "out"
            real_link = os.link
            calls = []

            def flaky(src, dst, *a, **kw):
                calls.append(dst)
                if len(calls) == 5:
                    raise OSError("injected commit failure")
                return real_link(src, dst, *a, **kw)

            with mock.patch.object(cards.os, "link", side_effect=flaky), self.assertRaisesRegex(cards.CardError, "rolled back"):
                self.run_cli(out)
            self.assertEqual(sorted(p.name for p in out.iterdir()), [])

    def test_failed_overwrite_keeps_previous_files(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "out"
            self.run_cli(out)
            before = {p.name: p.read_bytes() for p in out.iterdir()}
            for p in out.iterdir():
                p.write_bytes(b"previous " + p.name.encode())
            previous = {p.name: p.read_bytes() for p in out.iterdir()}
            real_link = os.link
            calls = []

            def flaky(src, dst, *a, **kw):
                calls.append(dst)
                if len(calls) == 4:
                    raise OSError("injected overwrite failure")
                return real_link(src, dst, *a, **kw)

            with mock.patch.object(cards.os, "link", side_effect=flaky), self.assertRaisesRegex(cards.CardError, "rolled back"):
                self.run_cli(out, "--overwrite")
            self.assertEqual({p.name: p.read_bytes() for p in out.iterdir()}, previous)
            self.assertEqual(self.leftovers(out), [])
            self.run_cli(out, "--overwrite")
            self.assertEqual({p.name: p.read_bytes() for p in out.iterdir()}, before)
            self.assertEqual(self.leftovers(out), [])

    def test_hardlink_to_input_is_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "out"
            self.run_cli(out)
            names = sorted(p.name for p in out.iterdir())
            data_copy = Path(temp) / "data.json"
            data_copy.write_bytes(cards.DATA.read_bytes())
            (out / names[-1]).unlink()
            os.link(data_copy, out / names[-1])
            before = {p.name: p.read_bytes() for p in out.iterdir()}
            data_before = data_copy.read_bytes()
            with mock.patch.object(cards, "DATA", data_copy), self.assertRaisesRegex(cards.CardError, "linked or input"):
                self.run_cli(out, "--overwrite")
            self.assertEqual(data_copy.read_bytes(), data_before)
            self.assertEqual({p.name: p.read_bytes() for p in out.iterdir()}, before)
            self.assertEqual(self.leftovers(out), [])



class RollbackLedgerTests(unittest.TestCase):
    """Fault injection for the rollback ledger (fix round 2)."""

    @classmethod
    def setUpClass(cls):
        cards.verify_renderer()

    def run_cli(self, out, *extra):
        argv = ["--all-debates", "--out", str(out), *extra]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            cards.main(argv)

    def leftovers(self, out):
        return sorted(p.name for p in Path(out).iterdir() if p.name.startswith(".social-card-"))

    def failing_unlink(self, predicate, message):
        real_unlink = os.unlink

        def flaky(name, *a, **kw):
            if predicate(name):
                raise PermissionError(message)
            return real_unlink(name, *a, **kw)
        return flaky

    def test_temp_cleanup_failure_after_new_write_rolls_back_that_card(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "out"
            calls = []

            def is_staged_temp(name):
                if isinstance(name, str) and name.startswith(".social-card-") and name.endswith(".tmp"):
                    calls.append(name)
                    return len(calls) == 3
                return False

            with mock.patch.object(cards.os, "unlink", side_effect=self.failing_unlink(is_staged_temp, "injected cleanup failure")), \
                    self.assertRaisesRegex(cards.CardError, "rolled back"):
                self.run_cli(out)
            self.assertGreaterEqual(len(calls), 3)
            self.assertEqual(sorted(p.name for p in out.iterdir()), [])

    def test_temp_cleanup_failure_after_overwrite_restores_backup(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "out"
            self.run_cli(out)
            for p in out.iterdir():
                p.write_bytes(b"previous " + p.name.encode())
            previous = {p.name: p.read_bytes() for p in out.iterdir()}
            calls = []

            def is_staged_temp(name):
                if isinstance(name, str) and name.startswith(".social-card-") and name.endswith(".tmp"):
                    calls.append(name)
                    return len(calls) == 2
                return False

            with mock.patch.object(cards.os, "unlink", side_effect=self.failing_unlink(is_staged_temp, "injected cleanup failure")), \
                    self.assertRaisesRegex(cards.CardError, "rolled back"):
                self.run_cli(out, "--overwrite")
            self.assertEqual({p.name: p.read_bytes() for p in out.iterdir()}, previous)
            self.assertEqual(self.leftovers(out), [])

    def test_backup_rename_failure_keeps_previous_files(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "out"
            self.run_cli(out)
            for p in out.iterdir():
                p.write_bytes(b"previous " + p.name.encode())
            previous = {p.name: p.read_bytes() for p in out.iterdir()}
            real_rename = os.rename
            calls = []

            def flaky(src, dst, *a, **kw):
                if isinstance(dst, str) and dst.endswith(".bak"):
                    calls.append(src)
                    if len(calls) == 4:
                        raise OSError("injected backup rename failure")
                return real_rename(src, dst, *a, **kw)

            with mock.patch.object(cards.os, "rename", side_effect=flaky), \
                    self.assertRaisesRegex(cards.CardError, "rolled back"):
                self.run_cli(out, "--overwrite")
            self.assertEqual(len(calls), 4)
            self.assertEqual({p.name: p.read_bytes() for p in out.iterdir()}, previous)
            self.assertEqual(self.leftovers(out), [])

    def test_later_failure_after_overwrite_restores_every_backup(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "out"
            self.run_cli(out)
            for p in out.iterdir():
                p.write_bytes(b"previous " + p.name.encode())
            previous = {p.name: p.read_bytes() for p in out.iterdir()}
            real_link = os.link
            calls = []

            def flaky(src, dst, *a, **kw):
                calls.append(dst)
                if len(calls) == 6:
                    raise OSError("injected later link failure")
                return real_link(src, dst, *a, **kw)

            with mock.patch.object(cards.os, "link", side_effect=flaky), \
                    self.assertRaisesRegex(cards.CardError, "rolled back"):
                self.run_cli(out, "--overwrite")
            self.assertEqual({p.name: p.read_bytes() for p in out.iterdir()}, previous)
            self.assertEqual(self.leftovers(out), [])

    def test_unremovable_temp_after_failure_is_reported(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "out"
            real_link = os.link
            links = []

            def flaky_link(src, dst, *a, **kw):
                links.append(dst)
                if len(links) == 3:
                    raise OSError("injected commit failure")
                return real_link(src, dst, *a, **kw)

            flaky_unlink = self.failing_unlink(
                lambda name: isinstance(name, str) and name.endswith(".tmp"), "injected temp removal failure")
            with mock.patch.object(cards.os, "link", side_effect=flaky_link), \
                    mock.patch.object(cards.os, "unlink", side_effect=flaky_unlink), \
                    self.assertRaisesRegex(cards.CardError, "could not be removed"):
                self.run_cli(out)
            self.assertEqual([p.name for p in out.iterdir() if not p.name.startswith(".social-card-")], [])

    def test_backup_cleanup_failure_after_commit_is_reported_not_rolled_back(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "out"
            self.run_cli(out)
            expected = {p.name: p.read_bytes() for p in out.iterdir()}
            flaky_unlink = self.failing_unlink(
                lambda name: isinstance(name, str) and name.endswith(".bak"), "injected backup cleanup failure")
            with mock.patch.object(cards.os, "unlink", side_effect=flaky_unlink), \
                    self.assertRaisesRegex(cards.CardError, "batch was written, but cleanup failed"):
                self.run_cli(out, "--overwrite")
            written = {p.name: p.read_bytes() for p in out.iterdir() if not p.name.startswith(".social-card-")}
            self.assertEqual(written, expected)




class DirectExecutionTests(unittest.TestCase):
    """Fix round 3: running this file directly must run every test discovery runs."""

    def count(self, output):
        import re
        match = re.search(r"^Ran (\d+) tests?", output, re.M)
        self.assertIsNotNone(match, output)
        return int(match.group(1))

    def run_tests(self, *args):
        import subprocess
        import sys
        proc = subprocess.run([sys.executable, "-B", *args], cwd=HERE, capture_output=True, text=True,
                              env={**os.environ, "SOCIAL_CARDS_TEST_CHILD": "1"})
        return proc.returncode, proc.stdout + proc.stderr

    def test_direct_execution_runs_every_test(self):
        if os.environ.get("SOCIAL_CARDS_TEST_CHILD"):
            self.skipTest("nested run")
        direct_code, direct = self.run_tests(str(HERE / "test_generate.py"))
        disc_code, discovered = self.run_tests("-m", "unittest", "discover", "-s", str(HERE), "-p", "test_generate.py")
        self.assertEqual((direct_code, disc_code), (0, 0), direct + discovered)
        self.assertEqual(self.count(direct), self.count(discovered))


if __name__ == "__main__":
    unittest.main()
