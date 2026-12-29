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

## Fix round (Dec 29, 2026)

### Browser checks

```sh
npm install --prefix /tmp/cml-privacy-deps --no-save puppeteer-core@26.3.0
python3 -B tools/healthcheck/check.py --offline --browser --count-js /path/to/pinned/count.js \
  --report /tmp/health-report-browser.md
```

`--browser` serves `--root` on loopback under the synthetic host `cml.test` and runs
headless Chrome inside bubblewrap with a read-only filesystem and a private network
namespace (loopback only). Chrome's own sandbox stays enabled. It checks the rendered
state of every listed route, all 20 debate card ids (exact highlighted card), an
unknown card id, `/elf-bowling/`, doubled-query URLs, synthetic Saved/Watched storage
across a reload, and GoatCounter count/loader requests with synthetic markers.
GoatCounter requests are intercepted; `--count-js` must be the pinned upstream copy
(SHA-256 `792b7abd...3fe3f0`). Without it the analytics checks are SKIPPED. If
bubblewrap, Node, puppeteer-core or Chrome is missing, the browser checks FAIL rather
than being skipped. Set `HEALTHCHECK_NODE_PATH` if puppeteer-core is installed elsewhere.

### GoatCounter

The GoatCounter check passes only the privacy Option A config from draft PR #1 (exact
reviewed config as the whole body of an executable inline script, per page). The older
leaky main-branch query-stripping config is a FAIL, labelled NON-OPTION-A. Only executable inline scripts are read,
with JavaScript comments removed.

### Report path

The report is also refused when it is an alias of an inspected input, including when
an input is a symbolic link or hard link to the report path.

### External citations

Reports show `scheme://host/[path#fingerprint]` and query key names without values.
Query values are accepted only when they match the known shape for an approved key,
after repeated percent-decoding.
