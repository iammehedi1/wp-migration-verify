# Changelog

## 0.2.0 - 2026-12-16

- `scan-dump`: checks a mysqldump or phpMyAdmin dump (plain or gzip) before import for broken serialized values, old-host references and double-encoded UTF-8.
- `crawl`: compares sampled sitemap URLs on old and new sites (status, redirect target, title, canonical, robots) with curl-style `--resolve` and `--connect-to`, so it works before DNS changes.
- `check-value`: checks one serialized value from stdin.
- `compare` grows from 4 to 15 checks: serialized values, old-host references in 5 encodings, uploads by sha256, WooCommerce HPOS sync and subscriptions, users and roles, WP-Cron, plugins and theme, tables and charsets, row counts, critical settings, site URLs.
- Manifest schema 2 and a new exporter (`exporter/export-manifest.php`, PHPStan level 6). Schema 1 files still load.
- HTML report redesigned as one self-contained file; `--format text|json|html`.
- CI migration lab: two WordPress containers, clean, naive `sed` and drift migrations; the workflow asserts every finding.
- The project page runs the package in the browser on Pyodide.

## 0.1.0 - 2026-12-09

- First release: `compare` with media, content counts, old-domain URLs and WooCommerce order counts.
