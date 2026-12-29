# Offline social cards

The generator reads the repository's `data.json` without modifying it. It draws
text directly with Pillow (not HTML), so source strings are never interpreted
as markup. Cards contain no posters, remote fonts, or network requests. No
permission to reuse a poster is inferred from its presence in the data.

## Install

The reproducible renderer is the Pillow 13.0.0 CPython 3.12 Linux x86-64
manylinux wheel whose SHA-256 is locked in `requirements.txt`; its bundled
FreeType is 2.14.3 and its zlib is zlib-ng in compatibility mode, which Pillow
reports as zlib 1.3.1 (some builds report `1.3.1.zlib-ng`). Use a compatible Linux x86-64 machine:

```sh
python3.12 -m venv /tmp/social-cards-venv
/tmp/social-cards-venv/bin/python -m pip install --only-binary=:all: --require-hashes -r tools/social-cards/requirements.txt
```

Installation needs access to a package source or a previously downloaded copy
of that exact wheel. **Generation itself is offline.** The renderer checks
Pillow, FreeType, zlib, and the bundled font hashes before rendering; other
platforms or builds are not part of the reproducibility guarantee. Layout
uses Pillow's BASIC text engine, a fixed 1:1 pixel scale, and no locale-dependent
formatting. The bundled DejaVu Serif regular and bold files are covered by
`fonts/LICENSE.txt`. PNGs contain no timestamps. Identical inputs in the
specified environment produce byte-identical PNGs.

## Generate

Run from the repository root; the output directory can be outside the repo.
Existing output files are never overwritten without `--overwrite`. A batch is written as a unit: every destination is checked first, so if any
output already exists (without `--overwrite`) or is a symbolic link, hard link or
input file, nothing is written. Each file is fully staged in a private temporary
file in the output directory and then committed, so a failed write never leaves a
truncated file. If a commit fails partway, files written by that batch are rolled
back (previous contents are restored when `--overwrite` replaced them) and the
error says so. Use separate, fresh directories for the `post` and `og` profiles.

```sh
GEN=/tmp/social-cards-venv/bin/python
$GEN tools/social-cards/generate.py --debate m:die-hard:1988 --out /tmp/cards
$GEN tools/social-cards/generate.py --matchup m:die-hard:1988 m:gremlins:1984 --out /tmp/cards
$GEN tools/social-cards/generate.py --uncut s:frosty-the-snowman:1969 --out /tmp/cards
$GEN tools/social-cards/generate.py --all-debates --out /tmp/all-debates
$GEN tools/social-cards/generate.py --uncut-top 3 --out /tmp/top-uncut
$GEN tools/social-cards/generate.py --debate m:die-hard:1988 --profile og --out /tmp/og
```

The default `post` profile is 1200×675; `og` uses the same layout calculated
for 1200×630, not a crop. Use separate directories for the two profiles, since
their filenames are identical. Selection for `--uncut-top N` consists of
records with non-null id, title, year, runtime, versionStatus, versionNote,
bestUncut and presClass, ordered by ascending source id (Unicode code-point
order); collectorEdition is optional. Asking for more than available fails.
Absent optional fields are omitted, but explicit nulls in selected fields
are rejected.

Text is never truncated or reduced below the fixed layout sizes. Invalid,
missing, excessively long, unsupported-glyph, or unfit content fails with the
source card ID. Multiple consecutive spaces and leading/trailing whitespace
are rejected instead of silently rewritten. Some long uncut records may not
fit; the generator does not silently skip them. IDs and output names are
restricted to safe forms, and output collisions, symbolic links, hardlinks
and input aliases are rejected. The output path's directory components must
not be symlinks. Output files include a `provenance` PNG text chunk containing
the source collection, profile, source IDs, years, and the exact selected
fields. For example:

```sh
$GEN -c 'from PIL import Image; import json; print(json.dumps(json.loads(Image.open("/tmp/cards/debate-die-hard.png").text["provenance"]), indent=2))'
```

## Tests and samples

```sh
PYTHONDONTWRITEBYTECODE=1 $GEN -m unittest discover -s tools/social-cards -p 'test_*.py' -v
```

The committed samples are text-only:

- `samples/matchup-die-hard-vs-gremlins.png`: side-by-side post profile.
- `samples/uncut-frosty-the-snowman-1969.png`: long uncut post profile.
- `samples/debate-die-hard-og.png`: single debate in the OG profile (renamed
  for review; the normal generator filename is `debate-die-hard.png`).

Review the images directly in the PR. The original visual reference mentioned
in the assignment is not in this repository; matching it remains an
independent visual-review decision.
