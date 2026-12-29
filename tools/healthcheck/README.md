# Read-only health checker

Run from the repository root with Python 3:

```sh
python3 tools/healthcheck/check.py --offline --report /tmp/health-report-offline.md
python3 -m http.server 8000 --bind 127.0.0.1
# In another terminal:
python3 tools/healthcheck/check.py --base-url http://127.0.0.1:8000 --report /tmp/health-report-local.md
```

The default is static-only, with no network. `--offline` makes that choice
explicit and cannot be combined with network options. `--base-url` must be an
explicit HTTP(S) loopback origin; it never enables external citation checks.
`--external` separately opts in to bounded external checks. It may be combined
with `--base-url`, but not `--offline`. External results are informational, not
proof that a source is permanently dead. URLs with credentials, potentially
sensitive query parameters, or non-public destinations are not requested.

Use `--root` to inspect another checkout. Reports default to
`/tmp/health-report.md` (or the system temporary directory); the report must be
outside both the inspected root and this checkout. Existing files are not
overwritten unless `--overwrite` is specified; links and non-regular files are
never overwritten. The checker does not modify site files.

The report distinguishes failures from drift warnings, skipped checks and
external classifications. An HTTP success alone does not verify a client-side
route. Rendered routes, synthetic backup compatibility and analytics behavior
are currently **not verified**: the checker has no browser implementation
confined to the loopback origin. The static URL-builder scan is a conservative
heuristic, not a JavaScript interpreter.

The current main-branch GoatCounter check looks for the
`p.split('?')[0]` query-stripping expression. Privacy Option A (draft PR #1)
replaces that `path()` function, so the checker may warn about the changed
expression even if the replacement is intentional. Review the new behavior
before updating the check; this warning is not a failure.
