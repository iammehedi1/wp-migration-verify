# Release notes

## 0.2.1 (2026-12-17)

Fixes from the pre-release audit and their regression tests are listed under 0.2.1 in `CHANGELOG.md`. CI, the migration lab and the Pages deploy passed on commit 209dbf1, which contains all of them.

## 0.2.0 (2026-12-16)

Adds `scan-dump`, `crawl` and `check-value`, grows `compare` from 4 to 15 checks (manifest schema 2), redesigns the HTML report and the project page, and adds a CI migration lab between two WordPress containers. Full list in `CHANGELOG.md`.

**Tested commit:** `01b33e6` (merge of `lab/migration` into `main`). The follow-up commit adds these notes and small page CSS fixes (line length, caption case, wordmark touch target); CI and Pages ran on it too.

### Checks run locally (macOS, Python 3.15)

- `.venv/bin/ruff check .`, `.venv/bin/mypy --strict src`: clean.
- `.venv/bin/pytest -q`: 118 passed (serialized checker, URL encodings, dump parser, scan, compare, crawl against local servers on 127.0.0.1:10300-10399, CLI, browser entry points, site build, committed lab reports regenerate identically).
- `shellcheck lab/*.sh`, `actionlint`, `php -l exporter/export-manifest.php`, PHPStan level 6 (`tools/phpstan`): clean.
- `python scripts/build_site.py .tmp/site --pyodide <core tarball>` served on 127.0.0.1:10310; Playwright (Chromium) ran all three in-browser tools, checked 1440x900 and 390x844 (no horizontal scroll) and tabbed through the header.
- Not run locally: the migration lab (no Docker here).

### Checks run only in CI (GitHub Actions, ubuntu-latest)

- CI: ruff, mypy, shellcheck, `php -l`, PHPStan, pytest on Python 3.10 and 3.13, site build. https://github.com/iammehedi1/wp-migration-verify/actions/runs/49845537681 (success)
- Migration lab (`lab/run.sh`): WordPress 7.2, WooCommerce 11.3.2, PHP 8.3, MariaDB 11.4 in two containers; clean, naive `sed` and drift migrations; asserts every finding. https://github.com/iammehedi1/wp-migration-verify/actions/runs/49845537776 (success). Evidence on the page comes from run 49789509555 on the branch.

### Publication

- Pages deployed by https://github.com/iammehedi1/wp-migration-verify/actions/runs/49845538490 (success).

### Verification of the published page

- `curl -sSI` on the page, stylesheets, fonts, reports, evidence JSON, sample dump, package files and Pyodide files: all 200.
- Playwright on https://iammehedi1.github.io/wp-migration-verify/: check-value, scan-dump (sample) and compare (lab manifests) each returned exit 1 as expected; no console errors; 390x844 has no horizontal scroll; skip link and nav reachable by Tab with a visible outline.
- `impeccable detect` on the live page: line-length and all-caps caption findings fixed in the follow-up commit; the zone numbers beside detail headings are kept on purpose (they are the link targets from the check schedule).

## 0.1.0 (2026-12-09)

First public release: read-only manifest comparer, manifest schema v1, three fictional fixtures, WP-CLI exporter, Pages preview.

**Tested commit:** `61ed6f5f7fa4c96bd224dadfea75d7183f7542ca` (code). The commit that adds these notes changes only this file; CI ran on it too.

### Checks run locally (macOS, Python 3.15)

- `.venv/bin/pytest -q`: 18 passed (matching pair, intentional mismatch, five malformed-input cases, directory input, usage error, WooCommerce one-sided, same-host URL skip and `--old-domain`, deterministic text and JSON output, inputs byte-identical after runs, 0444 inputs, report embeds input hashes, Pages build links).
- `wp-migration-verify compare` on all three fixtures: exits 0 (match), 1 (drift), 2 (malformed).
- `python scripts/build_site.py` then a local preview on 127.0.0.1:10300, screenshotted at 1440x900 and 390x844.
- `php -l exporter/export-manifest.php`: no syntax errors. The exporter was not run locally (no Docker or WordPress here).

### Checks run only in CI (GitHub Actions, ubuntu-latest)

- `pytest -v` on Python 3.10 and 3.13, plus the preview build (asserts exit codes 0/1/2).
- `scripts/ci-exporter.sh`: WordPress latest + WooCommerce on MariaDB 11. Exporting twice gives exit 0; after `wp search-replace` to a new host, exit 0 with all four checks passing; after deleting an upload, adding a post with an old-host link and deleting an order, exit 1 with `2026/11/menu.jpg` missing and all four checks failing.
- CI run: https://github.com/iammehedi1/wp-migration-verify/actions/runs/48334889297 (success)
- Pages run: https://github.com/iammehedi1/wp-migration-verify/actions/runs/48334889238 (success)

### Publication result

- Repo: https://github.com/iammehedi1/wp-migration-verify (public, created by `gh` as `iammehedi1`).
- Pages: https://iammehedi1.github.io/wp-migration-verify/ (deployed from Actions; page footer shows commit `61ed6f5f7fa4`).

### Verification result (published URL, Playwright Chromium)

- `curl -sSfI` on the page: HTTP 200.
- At 1440x900 and 390x844: page 200, no horizontal scroll, IBM Plex Sans and Mono loaded, no console errors, no 4xx/5xx responses.
- All 11 local assets and downloads return 200 (stylesheet, font, three JSON reports, four fixtures, schema, font license).
- Download link `downloads/report-drift.json` returns `application/json` with `result=differences`, `exit_code=1`.
- Exit-code legend shows 0 Verified match, 1 Differences found, 2 Input failure; its three example links resolve to anchors on the page.
- Keyboard: first Tab lands on the skip link, Enter moves focus to `main`; all 25 tab stops have a visible 3px focus ring; nav and download links are at least 44px tall.

### Blockers

None.
