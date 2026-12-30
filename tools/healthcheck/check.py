#!/usr/bin/env python3
"""Read-only health checks for the Christmas Movie Archive."""

import argparse
from collections import Counter
import os
from pathlib import Path
import stat
import sys
import tempfile

sys.dont_write_bytecode = True

from external import check_external
from routes import check_routes, validate_base_url
from static_checks import run_static
from url_builders import find_doubled_queries
from browser import run_browser


def _is_within(child, parent):
    try:
        return os.path.commonpath([child, parent]) == parent
    except ValueError:
        return False


def report_directory(path, root):
    """Open the report's parent without traversing symbolic links."""
    path = Path(os.path.abspath(path))
    checker_root = Path(__file__).resolve().parents[2]
    # Compare both the literal absolute path and the fully resolved path, so a
    # report reached through a symlinked directory still counts as inside a root.
    candidates = {str(path), os.path.realpath(path)}
    for protected in (os.path.realpath(root), os.path.realpath(checker_root)):
        if any(_is_within(c, protected) for c in candidates):
            raise ValueError("the report must be outside the repository root")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for component in path.parent.parts[1:]:
            next_fd = os.open(component, flags, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        return fd, path.name
    except BaseException:
        os.close(fd)
        raise

def _protected_inputs(root):
    """Return (real paths, identities) of every file the checker may inspect under root.

    Input-side symbolic links are resolved, including symbolic links to folders,
    so a report path that an inspected file points to, is a hard link to, or that
    sits behind a folder symlink is recognized as an alias of that input. Folder
    identities already visited are not walked again, so symlink cycles terminate.
    """
    paths, inodes = set(), set()
    visited = set()
    stack = [Path(root)]
    while stack:
        current = stack.pop()
        try:
            dst = os.stat(current)
        except OSError:
            continue
        if (dst.st_dev, dst.st_ino) in visited:
            continue
        visited.add((dst.st_dev, dst.st_ino))
        try:
            entries = list(os.scandir(current))
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=True):
                    stack.append(Path(entry.path))
                    continue
                real = os.path.realpath(entry.path)
                paths.add(real)
                paths.add(os.path.abspath(entry.path))
                for target in (entry.path, real):
                    try:
                        st = os.stat(target)
                    except OSError:
                        continue
                    inodes.add((st.st_dev, st.st_ino))
                if entry.is_symlink():
                    # A dangling link still names the path it would alias.
                    paths.add(os.path.abspath(os.path.join(os.path.dirname(entry.path),
                                                           os.readlink(entry.path))))
            except OSError:
                continue
    return paths, inodes


def _add_extra_input(paths, inodes, extra):
    if not extra:
        return
    extra = os.path.abspath(extra)
    paths.add(extra)
    paths.add(os.path.realpath(extra))
    try:
        st = os.stat(extra)
        inodes.add((st.st_dev, st.st_ino))
    except OSError:
        pass


def _reject_input_alias(dir_fd, name, root, extra_inputs=()):
    parent = os.path.realpath(f"/proc/self/fd/{dir_fd}")
    destination = os.path.join(parent, name)
    paths, inodes = _protected_inputs(root)
    paths2, inodes2 = _protected_inputs(Path(__file__).resolve().parents[2])
    paths |= paths2
    inodes |= inodes2
    for extra in extra_inputs:
        _add_extra_input(paths, inodes, extra)
    if os.path.realpath(destination) in paths or destination in paths:
        raise ValueError("report path is an alias of an inspected input file")
    try:
        st = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    if (st.st_dev, st.st_ino) in inodes:
        raise ValueError("report path is a hard link to an inspected input file")


def write_report(path, root, text, overwrite=False, extra_inputs=()):
    fd, name = report_directory(path, root)
    temporary = None
    try:
        if not name or name in (".", ".."):
            raise ValueError("invalid report filename")
        _reject_input_alias(fd, name, root, extra_inputs)
        if not overwrite:
            output_fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                                os.O_NOFOLLOW, 0o600, dir_fd=fd)
            with os.fdopen(output_fd, "w", encoding="utf-8") as output:
                output.write(text)
        else:
            try:
                existing = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                existing = None
            if existing and (not stat.S_ISREG(existing.st_mode) or existing.st_nlink != 1):
                raise ValueError("refusing to overwrite a link or non-regular file")
            for _ in range(100):
                temporary = ".health-report-" + os.urandom(16).hex()
                try:
                    output_fd = os.open(temporary, os.O_WRONLY | os.O_CREAT |
                                        os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
                    break
                except FileExistsError:
                    continue
            else:
                raise OSError("could not create temporary report")
            with os.fdopen(output_fd, "w", encoding="utf-8") as output:
                output.write(text)
            os.replace(temporary, name, src_dir_fd=fd, dst_dir_fd=fd)
            temporary = None
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary, dir_fd=fd)
            except FileNotFoundError:
                pass
        os.close(fd)


def escape(value):
    return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")


def render(rows):
    counts = Counter(row[0] for row in rows)
    known = ("PASS", "FAIL", "WARN", "SKIPPED", "OK", "REDIRECTED",
             "BROKEN", "BLOCKED", "UNKNOWN")
    parts = [f"{key}: {counts[key]}" for key in known]
    parts.extend(f"{key}: {counts[key]}" for key in sorted(counts) if key not in known)
    summary = ", ".join(parts)
    lines = ["# Health report", "", "## Summary", "", summary, "",
             "## Results", "", "| Status | Check | Details |", "| --- | --- | --- |"]
    lines.extend("| " + " | ".join(escape(field) for field in row) + " |" for row in rows)
    return summary, "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--report", type=Path, default=Path(tempfile.gettempdir()) / "health-report.md")
    parser.add_argument("--overwrite", action="store_true", help="replace an existing regular report")
    parser.add_argument("--offline", action="store_true", help="disable all networking")
    parser.add_argument("--base-url", help="explicit loopback HTTP(S) server")
    parser.add_argument("--external", action="store_true", help="opt in to bounded external citation checks")
    parser.add_argument("--browser", action="store_true",
                        help="run rendered route, card, backup and analytics checks in a confined headless browser")
    parser.add_argument("--count-js", help="verified local GoatCounter count.js for the browser analytics checks")
    args = parser.parse_args(argv)
    if args.offline and (args.base_url or args.external):
        parser.error("--offline cannot be combined with --base-url or --external")
    if args.base_url:
        try:
            validate_base_url(args.base_url)
        except ValueError as exc:
            parser.error(str(exc))
    root = args.root.resolve()
    extra_inputs = [args.count_js] if args.count_js else []
    try:
        report_fd, report_name = report_directory(args.report, root)
        try:
            _reject_input_alias(report_fd, report_name, root, extra_inputs)
        finally:
            os.close(report_fd)
    except (OSError, ValueError) as exc:
        parser.error(f"unsafe report path: {exc}")

    data, rows = run_static(root)
    for relative in ("index.html", "elf-bowling/index.html"):
        try:
            text = (root / relative).read_text(encoding="utf-8")
            findings = find_doubled_queries(text)
            if findings:
                rows.extend(("FAIL", "Doubled query", f"{relative}: {finding}") for finding in findings)
            else:
                rows.append(("PASS", "Doubled query", f"{relative}: no unsafe builders found"))
        except (OSError, UnicodeError) as exc:
            rows.append(("FAIL", "Doubled query", f"{relative}: {exc}"))
    if args.browser:
        browser_rows, _ = run_browser(root, args.count_js)
        rows.extend(browser_rows)
    if args.base_url:
        rows.extend(check_routes(args.base_url, data))
    elif not args.browser:
        rows.append(("SKIPPED", "Internal routes", "No explicit loopback --base-url and no --browser; rendered routes not verified"))
    for status, url, detail in check_external(data, enabled=args.external):
        rows.append((status, "External citation", f"{url} — {detail}"))
    skipped_external = sum(1 for row in rows if row[0] == "SKIPPED" and row[1] == "External citation")
    if skipped_external:
        rows.append(("SKIPPED", "External citation", f"{skipped_external} external citation checks were SKIPPED and are NOT verified; "
                     "skipped links have not been checked for reachability or validity"))
    summary, report = render(rows)
    try:
        write_report(args.report, root, report, args.overwrite, extra_inputs)
    except (OSError, ValueError) as exc:
        print(f"Cannot write report: {exc}", file=sys.stderr)
        return 2
    print(summary)
    if skipped_external:
        print(f"NOTE: {skipped_external} external citation checks SKIPPED — not verified.")
    print(f"Report: {args.report}")
    return 1 if any(row[0] == "FAIL" for row in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
