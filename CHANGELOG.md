# Changelog

## 0.2.1 - 2026-12-17

- Serialized checker: reject malformed enum values (`E:` must be `Class:Case`) and match PHP's `unserialize()` depth limit at 4096 levels, including empty arrays and custom-serialized objects.
- `scan-dump`: parse one-line and continued `CREATE TABLE` definitions correctly (including multiple columns per continuation line, skipping quoted strings/comments and ignoring constraint clauses such as `CONSTRAINT`/`CHECK`/`KEY`), report truncated dumps and partial INSERT headers or values as failed parsing without flagging valid multi-line INSERT headers, treat corrupt or truncated gzip as an input failure, ignore blank `--old-domain` values, and trim `check-value` input like PHP.
- Manifest validation: require an integer schema version, reject explicit `url_scan: null`, validate optional v2 sections and field types across both schema versions (including `url_refs.key`), and turn malformed manifests into exit 2 instead of crashes.
- `compare`: do not treat references to the new target host as old-host references when the target host is a subdomain of the old host.
- `crawl`: the old-host HTML check uses the shared host matcher, so it still counts old subdomains (`cdn.old.example`) and percent-encoded references (`https%3A%2F%2Fold.example`) while ignoring the new host when it is a subdomain of the old one (`www.old.example`). Integer literals over Python's digit limit in a manifest are now an exit 2 input error instead of a traceback.
- `crawl`: reject invalid base URLs, malformed `--sitemap` URLs (including bad schemes and ports), route ports outside 1-65535 (including huge and non-ASCII values) as input failures; reject explicit port 0; report malformed URLs and invalid canonical URLs in HTML as page errors without crashing or adding duplicate canonical findings; skip detailed comparisons when either fetch has an error; handle non-UTF-8 `--paths` files and UTF-8 BOMs; surface old-site fetch errors as warnings; always sample the home page; match old hosts on boundaries so a new subdomain such as `www.old.example` is not a false old-host warning.
- Exporter: ignore blank `old-host=` arguments (covered by a direct options test); add a PHP/Python differential test for the URL patterns.
- Docs and site: correct the lab table count (53 tables) and the lab workflow reference.
- Tests: the property test for exact length deltas skips strings containing a double quote; with a quote right after the grown prefix the corruption is still caught, but the reported offsets cannot give the delta, so Hypothesis could fail the test at random.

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
