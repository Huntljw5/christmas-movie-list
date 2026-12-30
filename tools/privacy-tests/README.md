# GoatCounter privacy regression tests

Run from the repository root:

```sh
python3 -B tools/privacy-tests/test_static_privacy.py
npm install --prefix /tmp/cml-privacy-deps --no-save puppeteer-core@26.3.0
NODE_PATH=/tmp/cml-privacy-deps/node_modules CHROME_PATH=/usr/bin/google-chrome \
  node tools/privacy-tests/browser_privacy.mjs
```

The static test uses only the Python standard library and Git, without network
access. It checks every HTML file in the working tree (tracked or untracked and not ignored), exact configuration source, and the
domain. If Node is available it also executes the actual path callbacks against
representative search strings; without Node it checks the exact source only.

Chrome runs with its sandbox enabled; set `CHROME_NO_SANDBOX=1` only on a runner that
cannot sandbox, and run such a case in an isolated environment. The browser test needs Node, puppeteer-core, system Chrome/Chromium, and access
to `https://gc.zgo.at/count.js` for one initial download. It records the script
SHA-256 and browser version in `results/browser_results.json`. Chrome connects
to a local server using synthetic hostnames. The harness intercepts the loader
and every GoatCounter request and blocks unrelated network requests: no count
is sent to GoatCounter. Each result includes expected and observed behavior;
failures, including navigation parity failures, produce a nonzero exit status.
Only synthetic markers are used. The output contains captured URLs and headers;
do not use real personal data when extending these tests.

If the hosted loader is inaccessible, an explicitly selected local copy can be
used via `COUNT_JS_PATH=/absolute/path/to/count.js`. For example, the upstream
source at GoatCounter commit `c031008a8d28c85b36708824f23b28957e7ed262`
(`public/count.js`, SHA-256
`792b7abd26c1fb6ae62906833e09a301251e2641816e69e4f95aba518f3fe3f0`)
was used for the checked-in results. That upstream copy is not verified to be
identical to the currently deployed `gc.zgo.at` script.

```sh
curl -fsSL https://raw.githubusercontent.com/arp242/goatcounter/c031008a8d28c85b36708824f23b28957e7ed262/public/count.js -o /tmp/cml-count-pinned.js
NODE_PATH=/tmp/cml-privacy-deps/node_modules CHROME_PATH=/usr/bin/google-chrome \
  COUNT_JS_PATH=/tmp/cml-count-pinned.js node tools/privacy-tests/browser_privacy.mjs
```

These are local synthetic regression checks, not a production audit. They do
not verify server-side HTTP headers or analytics processing, and the locally
captured HTTP Referer is distinct from GoatCounter's `r` payload field.
Option A deliberately undercounts mixed URLs such as
`?view=countdown&track=family`. A URL ending in a bare `?` carries no query value and is exposed to
JavaScript as an empty `location.search`, so `/?` and `/elf-bowling/?` are
counted as the canonical page (checked on both transports). The external site generator is outside this repository; these
checks can detect a regenerated old snippet once committed, but cannot update
or validate the generator itself.

## Checks added after the Copilot review of `a47baa8`

- Zero-count cases wait until the loader reports its decision (a count, or the
  console message that the path callback returned null), so a loader that never
  ran cannot pass.
- Count requests must go to `https://christmasmoviearchive.goatcounter.com/count`,
  and no loader or count request may carry a query or fragment in its HTTP Referer.
- Referrer probes confirm the synthetic marker reached `document.referrer`.
- The synthetic event button exists before the loader initializes, and a positive
  control with `no_events` removed confirms the click would be counted otherwise.
- The static check treats any script loading `gc.zgo.at/count.js` as a loader,
  checks the `data-goatcounter` endpoint, and requires the approved config to be
  the whole body of an executable inline script.
