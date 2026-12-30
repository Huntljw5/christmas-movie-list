#!/usr/bin/env python3
"""Render offline social cards from the archive's local data."""

import argparse
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import secrets
import stat
import sys

from PIL import Image, ImageDraw, ImageFont, PngImagePlugin, features
import PIL


HERE = Path(__file__).resolve().parent
DATA = HERE.parent.parent / "data.json"
FONT_FILES = {
    "regular": ("DejaVuSerif.ttf", "8f2c103bfa3fd5de71f1b92b18f21906b5a26871fb7e19a9a4c9af539c3cc7ab"),
    "bold": ("DejaVuSerif-Bold.ttf", "847b33e13925f19ff87e4d934d6b3cf7cac35ce16424f6f670e40c2f377cf2df"),
}
DEBATE_FIELDS = ("id", "title", "year", "imdbId", "caseFor", "caseAgainst", "meterPct", "verdict")
UNCUT_FIELDS = ("id", "title", "year", "runtime", "versionStatus", "versionNote", "bestUncut", "collectorEdition", "presClass")
ID_RE = re.compile(r"[a-z]:(?:[a-z0-9]+(?:-[a-z0-9]+)*:)+[0-9]{4}\Z")
COLORS = {"ink": "#252b25", "muted": "#49574c", "green": "#e4f2e7", "pink": "#fbe8e8", "cream": "#f8f2e5", "gold": "#a37828"}


class CardError(Exception):
    pass


# The pinned Pillow 13.0.0 manylinux wheel bundles zlib-ng in zlib-compatibility mode.
# Pillow reports that library as "1.3.1" (features.version("zlib")); some builds append
# the ".zlib-ng" suffix. Both spellings identify the same pinned library. Any other
# zlib version, including the previously documented "1.3", is rejected.
PINNED_ZLIB_VERSIONS = frozenset({"1.3.1", "1.3.1.zlib-ng"})


def verify_renderer():
    actual = (PIL.__version__, features.version("freetype2"), features.version("zlib"))
    if actual[:2] != ("13.0.0", "2.14.3") or actual[2] not in PINNED_ZLIB_VERSIONS:
        raise CardError(
            "renderer mismatch: expected Pillow 13.0.0, FreeType 2.14.3 and zlib 1.3.1 "
            f"(zlib-ng compatibility) from the pinned wheel; found Pillow {actual[0]}, "
            f"FreeType {actual[1]}, zlib {actual[2]}"
        )
    for name, digest in FONT_FILES.values():
        if hashlib.sha256((HERE / "fonts" / name).read_bytes()).hexdigest() != digest:
            raise CardError(f"font checksum mismatch: {name}")


def validate_id(value):
    if not isinstance(value, str) or not ID_RE.fullmatch(value) or len(value) > 160:
        raise CardError(f"invalid id: {value!r}")
    return value


def validate(record, kind):
    fields = DEBATE_FIELDS if kind == "debate" else UNCUT_FIELDS
    card_id = validate_id(record.get("id"))
    result = {}
    for field in fields:
        if field == "collectorEdition" and field not in record:
            continue
        value = record.get(field)
        if value is None or isinstance(value, bool):
            raise CardError(f"{card_id}: missing or null {field}")
        if field in ("runtime", "meterPct"):
            if not isinstance(value, (int, float)) or not 0 <= value <= (100 if field == "meterPct" else 10000):
                raise CardError(f"{card_id}: invalid {field}")
        elif not isinstance(value, str) or not value.strip() or value != value.strip() or "  " in value or len(value) > 1000 or any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise CardError(f"{card_id}: invalid or over-long {field}")
        result[field] = value
    if result["year"] != card_id.rsplit(":", 1)[1]:
        raise CardError(f"{card_id}: year does not match id")
    return result


def filename(kind, records):
    ids = [validate_id(record["id"]).split(":") for record in records]
    if kind == "matchup":
        name = f"matchup-{'-'.join(ids[0][1:-1])}-vs-{'-'.join(ids[1][1:-1])}.png"
    elif kind == "debate":
        name = f"debate-{'-'.join(ids[0][1:-1])}.png"
    else:
        name = f"uncut-{'-'.join(ids[0][1:])}.png"
    if len(name.encode()) > 240 or "/" in name or "\\" in name or ".." in name:
        raise CardError(f"invalid output filename: {name!r}")
    return name


def font(size, bold=False):
    name = FONT_FILES["bold" if bold else "regular"][0]
    return ImageFont.truetype(str(HERE / "fonts" / name), size, layout_engine=ImageFont.Layout.BASIC)


def text(draw, value, x, y, width, max_height, size, bold=False, fill=None):
    f = font(size, bold)
    missing = bytes(f.getmask("\U0010ffff"))
    if any(not c.isspace() and bytes(f.getmask(c)) == missing for c in set(value)):
        raise CardError(f"text contains a glyph missing from the pinned font: {value!r}")
    lines = []
    current = ""
    for word in value.split(" "):
        trial = current + (" " if current else "") + word
        if draw.textlength(trial, font=f) <= width:
            current = trial
        else:
            if not current or draw.textlength(word, font=f) > width:
                raise CardError("text contains a word too wide to fit")
            lines.append(current)
            current = word
    lines.append(current)
    line_height = size + 7
    if len(lines) * line_height > max_height:
        raise CardError(f"text does not fit at the minimum readable font size: {value!r}")
    for line in lines:
        draw.text((x, y), line, font=f, fill=fill or COLORS["ink"], anchor="lt", stroke_width=0)
        y += line_height
    return y


def panel(draw, label, value, x, y, width, height, background, size=20):
    draw.rounded_rectangle((x, y, x + width, y + height), radius=12, fill=background)
    text(draw, label, x + 14, y + 12, width - 28, 22, 15, True, COLORS["muted"])
    text(draw, value, x + 14, y + 35, width - 28, height - 40, size)


def debate_card(draw, record, x, y, width, height):
    draw.rounded_rectangle((x, y, x + width, y + height), radius=22, fill="white")
    inner = width - 52
    y0 = y + 22
    y1 = text(draw, record["title"] + " (" + record["year"] + ")", x + 26, y0, inner, 84, 27, True)
    y1 = max(y1 + 6, y + 65)
    text(draw, "Christmas Meter", x + 26, y1, inner, 26, 19, True)
    meter_y = y1 + 33
    draw.rounded_rectangle((x + 26, meter_y, x + width - 26, meter_y + 12), radius=6, fill="#e1e4dc")
    filled = int(inner * record["meterPct"] / 100)
    if filled:
        radius = min(6, filled / 2)
        for i in range(filled):
            edge = min(i + 0.5, filled - i - 0.5)
            inset = math.ceil(radius - math.sqrt(max(0, radius ** 2 - max(0, radius - edge) ** 2)))
            ratio = i / max(1, inner - 1)
            color = tuple(round(a + (b - a) * ratio) for a, b in zip((169, 67, 66), (71, 124, 79)))
            draw.line((x + 26 + i, meter_y + inset, x + 26 + i, meter_y + 12 - inset), fill=color)
    text(draw, f'{record["meterPct"]}% Christmas', x + 26, meter_y + 21, inner, 26, 18, True)
    panels_y = meter_y + 52
    verdict_height = 77
    available = y + height - verdict_height - panels_y - 15
    if width > 800:
        panel(draw, "CASE FOR", record["caseFor"], x + 26, panels_y, (inner - 14) // 2, available, COLORS["green"], 21)
        panel(draw, "CASE AGAINST", record["caseAgainst"], x + 26 + (inner + 14) // 2, panels_y, (inner - 14) // 2, available, COLORS["pink"], 21)
    else:
        half = (available - 12) // 2
        panel(draw, "CASE FOR", record["caseFor"], x + 26, panels_y, inner, half, COLORS["green"], 19)
        panel(draw, "CASE AGAINST", record["caseAgainst"], x + 26, panels_y + half + 12, inner, half, COLORS["pink"], 19)
    vy = y + height - verdict_height
    draw.rounded_rectangle((x + 26, vy, x + width - 26, y + height - 18), radius=14, outline=COLORS["gold"], width=2)
    text(draw, "Guide Verdict: " + record["verdict"], x + 40, vy + 7, inner - 28, 52, 19, True)


def uncut_card(draw, record, x, y, width, height):
    draw.rounded_rectangle((x, y, x + width, y + height), radius=22, fill="white")
    inner = width - 52
    text(draw, record["title"] + " (" + record["year"] + ")", x + 26, y + 22, inner, 75, 28, True)
    text(draw, "UNCUT GUIDE", x + 26, y + 104, inner, 23, 16, True, COLORS["muted"])
    text(draw, f'Runtime: {record["runtime"]}  |  {record["presClass"]}', x + 26, y + 133, inner, 28, 19)
    text(draw, record["versionStatus"], x + 26, y + 168, inner, 55, 21, True)
    panels_y = y + 231
    panel_h = y + height - panels_y - 24
    gap = 14
    col = (inner - gap) // 2
    panel(draw, "VERSION NOTE", record["versionNote"], x + 26, panels_y, col, panel_h, COLORS["pink"], 19)
    draw.rounded_rectangle((x + 26 + col + gap, panels_y, x + 26 + col * 2 + gap, panels_y + panel_h), radius=12, fill=COLORS["green"])
    px = x + 26 + col + gap + 14
    py = panels_y + 12
    text(draw, "BEST UNCUT", px, py, col - 28, 22, 15, True, COLORS["muted"])
    py = text(draw, record["bestUncut"], px, py + 27, col - 28, panel_h - 50, 19) + 15
    if "collectorEdition" in record:
        text(draw, "COLLECTOR EDITION", px, py, col - 28, 22, 15, True, COLORS["muted"])
        text(draw, record["collectorEdition"], px, py + 27, col - 28, panels_y + panel_h - py - 39, 19)


def render(kind, records, profile):
    height = 630 if profile == "og" else 675
    image = Image.new("RGB", (1200, height), COLORS["cream"])
    draw = ImageDraw.Draw(image)
    try:
        if kind == "matchup":
            for idx, record in enumerate(records):
                debate_card(draw, record, 25 + idx * 585, 22, 565, height - 44)
        elif kind == "debate":
            debate_card(draw, records[0], 38, 22, 1124, height - 44)
        else:
            uncut_card(draw, records[0], 38, 22, 1124, height - 44)
    except CardError as exc:
        raise CardError(f'{", ".join(r["id"] for r in records)}: {exc}') from exc
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("provenance", json.dumps({"source": "data.json", "collection": "items" if kind == "uncut" else "debateCards", "records": records, "profile": profile}, ensure_ascii=True, sort_keys=True, separators=(",", ":")))
    result = io.BytesIO()
    image.save(result, format="PNG", pnginfo=metadata, compress_level=9)
    return result.getvalue()


def open_output_dir(path):
    path = os.path.abspath(path)
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for component in Path(path).parts[1:]:
            try:
                os.mkdir(component, 0o755, dir_fd=fd)
            except FileExistsError:
                pass
            child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def _lstat(dir_fd, name):
    try:
        return os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None


def _check_target(dir_fd, name, overwrite, input_inodes):
    """Refuse unsafe or clobbering destinations. Returns the existing stat or None."""
    st = _lstat(dir_fd, name)
    if st is None:
        return None
    if stat.S_ISLNK(st.st_mode):
        raise CardError(f"{name}: refusing to write through a symbolic link")
    if not stat.S_ISREG(st.st_mode):
        raise CardError(f"{name}: refusing non-regular output file")
    if st.st_nlink != 1 or (st.st_dev, st.st_ino) in input_inodes:
        raise CardError(f"{name}: refusing linked or input file")
    if not overwrite:
        raise CardError(f"{name}: output exists (use --overwrite)")
    return st


def _stage(dir_fd, content):
    for _ in range(100):
        temp = ".social-card-" + secrets.token_hex(12) + ".tmp"
        try:
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=dir_fd)
        except FileExistsError:
            continue
        try:
            with os.fdopen(fd, "wb", closefd=False) as out:
                out.write(content)
                out.flush()
                os.fsync(fd)
        except BaseException:
            os.close(fd)
            os.unlink(temp, dir_fd=dir_fd)
            raise
        os.close(fd)
        return temp
    raise CardError("could not create a temporary output file")


def _remove_temp(dir_fd, name, problems, what):
    """Remove a temporary or backup file; record the leftover instead of hiding it."""
    if name is None:
        return True
    try:
        os.unlink(name, dir_fd=dir_fd)
    except FileNotFoundError:
        pass
    except OSError as exc:
        problems.append(f"{what} {name} could not be removed ({exc})")
        return False
    return True


def write_batch(dir_fd, outputs, overwrite, input_inodes):
    """Write a whole batch safely.

    1. Preflight every destination before touching anything, so a refusal late in
       the batch leaves no earlier file written.
    2. Stage every file completely in a private temporary file in the same
       directory; a failed write never truncates an existing output.
    3. Commit by linking the staged file into place. Without --overwrite the link
       fails if the name appeared meanwhile, so nothing is clobbered. With
       --overwrite an existing file is first moved aside to a backup name.
    Every destination is registered in the rollback ledger before it is touched,
    and the ledger records each step (backup moved aside, new file linked) as it
    happens, so a failure right after a link or rename still rolls that file back.
    If the batch fails, new files are removed and backups are restored; a backup
    is kept, and named in the error, if it cannot be restored. Temporary and
    backup files are removed, or the error reports which ones remain. Directory
    entries are never followed through symbolic links. This assumes a single
    writer; it is not a concurrency or power-loss guarantee.
    """
    outputs = list(outputs)
    names = [name for name, _ in outputs]
    if len(names) != len(set(names)):
        raise CardError("output filename collision")
    for name in names:
        if not name or "/" in name or name in (".", "..") or name.startswith(".social-card-"):
            raise CardError(f"invalid output filename: {name!r}")
    existing = {name: _check_target(dir_fd, name, overwrite, input_inodes) for name in names}

    staged = {}
    try:
        for name, content in outputs:
            staged[name] = _stage(dir_fd, content)
    except BaseException as exc:
        problems = []
        for temp in staged.values():
            _remove_temp(dir_fd, temp, problems, "temporary file")
        if problems and isinstance(exc, Exception):
            raise CardError(f"staging failed ({exc}); " + "; ".join(problems)) from exc
        raise

    ledger = []  # entries registered before each destination is touched
    try:
        for name, _ in outputs:
            entry = {"name": name, "temp": staged[name], "backup": None,
                     "moved_aside": False, "placed": False}
            ledger.append(entry)
            temp = entry["temp"]
            if existing[name] is None:
                try:
                    os.link(temp, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd, follow_symlinks=False)
                except FileExistsError:
                    raise CardError(f"{name}: output appeared during the write; nothing was overwritten")
                entry["placed"] = True
            else:
                # Re-check just before replacing, in case the entry changed after preflight.
                now = _check_target(dir_fd, name, True, input_inodes)
                if now is None or (now.st_dev, now.st_ino) != (existing[name].st_dev, existing[name].st_ino):
                    raise CardError(f"{name}: output changed during the write; refusing to replace it")
                entry["backup"] = ".social-card-" + secrets.token_hex(12) + ".bak"
                os.rename(name, entry["backup"], src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
                entry["moved_aside"] = True
                os.link(temp, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd, follow_symlinks=False)
                entry["placed"] = True
            os.unlink(temp, dir_fd=dir_fd)
            entry["temp"] = None
            staged[name] = None
    except BaseException as exc:
        problems = []
        for entry in reversed(ledger):
            name, backup = entry["name"], entry["backup"]
            blocked = False
            if entry["placed"]:
                try:
                    os.unlink(name, dir_fd=dir_fd)
                except FileNotFoundError:
                    pass
                except OSError as rollback_exc:
                    problems.append(f"{name}: rollback could not remove the new file ({rollback_exc})")
                    blocked = True
            if entry["moved_aside"]:
                if blocked or _lstat(dir_fd, name) is not None:
                    problems.append(f"{name}: previous file kept as backup {backup}")
                    continue
                try:
                    os.rename(backup, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
                    entry["moved_aside"] = False
                except OSError as rollback_exc:
                    problems.append(f"{name}: rollback could not restore backup {backup} ({rollback_exc})")
        leftovers = []
        for entry in ledger:
            _remove_temp(dir_fd, entry["temp"], leftovers, "temporary file")
            entry["temp"] = None
        reached = {e["name"] for e in ledger}
        for name, temp in staged.items():
            if temp is not None and name not in reached:
                _remove_temp(dir_fd, temp, leftovers, "temporary file")
        problems.extend(leftovers)
        if problems:
            raise CardError(f"batch write failed ({exc}); rollback incomplete: " + "; ".join(problems)) from exc
        if isinstance(exc, Exception):
            raise CardError(f"batch write failed ({exc}); earlier outputs from this batch were rolled back") from exc
        raise
    problems = []
    for entry in ledger:
        if entry["backup"] is not None:
            _remove_temp(dir_fd, entry["backup"], problems, f"{entry['name']}: backup")
    try:
        os.fsync(dir_fd)
    except OSError:
        pass
    if problems:
        raise CardError("batch was written, but cleanup failed: " + "; ".join(problems))


def write_file(dir_fd, name, content, overwrite, input_inodes):
    """Write one file with the same safety rules as write_batch."""
    write_batch(dir_fd, [(name, content)], overwrite, input_inodes)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--debate", metavar="ID")
    group.add_argument("--matchup", nargs=2, metavar=("ID_A", "ID_B"))
    group.add_argument("--uncut", metavar="ID")
    group.add_argument("--all-debates", action="store_true")
    group.add_argument("--uncut-top", type=int, metavar="N")
    parser.add_argument("--out", required=True, metavar="DIR")
    parser.add_argument("--profile", choices=("post", "og"), default="post")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    verify_renderer()
    with DATA.open(encoding="utf-8") as file:
        source = json.load(file)
    debates, items = source["debateCards"], source["items"]

    def find(collection, id_, kind):
        validate_id(id_)
        matches = [r for r in collection if r.get("id") == id_]
        if len(matches) != 1:
            raise CardError(f"{id_}: expected exactly one matching record")
        return validate(matches[0], kind)

    if args.debate:
        jobs = [("debate", [find(debates, args.debate, "debate")])]
    elif args.matchup:
        if args.matchup[0] == args.matchup[1]:
            raise CardError("matchup ids must be distinct")
        jobs = [("matchup", [find(debates, id_, "debate") for id_ in args.matchup])]
    elif args.uncut:
        jobs = [("uncut", [find(items, args.uncut, "uncut")])]
    elif args.all_debates:
        jobs = [("debate", [find(debates, r.get("id"), "debate")]) for r in debates]
    else:
        if args.uncut_top is None or args.uncut_top < 1:
            raise CardError("--uncut-top must be positive")
        eligible = [r for r in items if all(r.get(k) is not None for k in UNCUT_FIELDS if k != "collectorEdition")]
        eligible.sort(key=lambda r: r["id"])
        if args.uncut_top > len(eligible):
            raise CardError(f"only {len(eligible)} eligible uncut records")
        jobs = [("uncut", [find(items, r["id"], "uncut")]) for r in eligible[:args.uncut_top]]
    names = [filename(kind, records) for kind, records in jobs]
    if len(names) != len(set(names)):
        raise CardError("output filename collision")
    outputs = [(name, render(kind, records, args.profile)) for name, (kind, records) in zip(names, jobs)]
    inputs = [DATA, Path(__file__), *(HERE / "fonts" / name for name, _ in FONT_FILES.values())]
    input_inodes = {(p.stat().st_dev, p.stat().st_ino) for p in inputs}
    out = open_output_dir(args.out)
    try:
        write_batch(out, outputs, args.overwrite, input_inodes)
    finally:
        os.close(out)
    for name, _ in outputs:
        print(name)


if __name__ == "__main__":
    try:
        main()
    except (CardError, OSError, ValueError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
