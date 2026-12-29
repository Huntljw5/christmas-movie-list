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


if __name__ == "__main__":
    unittest.main()
