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


def report_directory(path, root):
    """Open the report's parent without traversing symbolic links."""
    path = Path(os.path.abspath(path))
    checker_root = Path(__file__).resolve().parents[2]
    if any(path == protected or protected in path.parents
           for protected in (root, checker_root)):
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


def write_report(path, root, text, overwrite=False):
    fd, name = report_directory(path, root)
    temporary = None
    try:
        if not name or name in (".", ".."):
            raise ValueError("invalid report filename")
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
    summary = ", ".join(f"{key}: {counts[key]}" for key in
                        ("PASS", "FAIL", "WARN", "SKIPPED", "OK", "REDIRECTED",
                         "BROKEN", "BLOCKED/UNKNOWN"))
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
    args = parser.parse_args(argv)
    if args.offline and (args.base_url or args.external):
        parser.error("--offline cannot be combined with --base-url or --external")
    if args.base_url:
        try:
            validate_base_url(args.base_url)
        except ValueError as exc:
            parser.error(str(exc))
    root = args.root.resolve()
    try:
        report_fd, _ = report_directory(args.report, root)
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
    if args.base_url:
        rows.extend(check_routes(args.base_url, data))
    else:
        rows.append(("SKIPPED", "Internal routes", "No explicit loopback --base-url; rendered routes not verified"))
    for status, url, detail in check_external(data, enabled=args.external):
        rows.append((status, "External citation", f"{url} — {detail}"))
    summary, report = render(rows)
    try:
        write_report(args.report, root, report, args.overwrite)
    except (OSError, ValueError) as exc:
        print(f"Cannot write report: {exc}", file=sys.stderr)
        return 2
    print(summary)
    print(f"Report: {args.report}")
    return 1 if any(row[0] == "FAIL" for row in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
