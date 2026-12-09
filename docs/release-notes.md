# Release notes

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
