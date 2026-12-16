# wp-migration-verify

Read-only checks that prove a WordPress migration lost nothing, run before and after DNS moves.

[![CI](https://github.com/iammehedi1/wp-migration-verify/actions/workflows/ci.yml/badge.svg)](https://github.com/iammehedi1/wp-migration-verify/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/iammehedi1/wp-migration-verify)](https://github.com/iammehedi1/wp-migration-verify/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

![The project page: a broken serialized string drawn as declared 65 bytes against measured 69 bytes, above the lab run details](docs/screenshots/pages-desktop.png)

Walkthrough, lab evidence and an in-browser version: https://iammehedi1.github.io/wp-migration-verify/

## Why

A text search-replace on a SQL dump changes string lengths inside PHP serialized values. WordPress then reads those options as `false` and often overwrites them with defaults, so the damage is silent: pages still return 200 with the right title. Checking a migration means comparing data, not just pages. This tool compares both, and never changes either site.

## Quick start

Python 3.10+, standard library only.

```sh
pipx install git+https://github.com/iammehedi1/wp-migration-verify@v0.2.1
```

Export a manifest on each site with WP-CLI (read-only), then compare:

```sh
wp eval-file exporter/export-manifest.php old-host=old.example.com > source.json
wp eval-file exporter/export-manifest.php old-host=old.example.com > target.json
wp-migration-verify compare source.json target.json --format html > report.html
```

Check a dump before importing it, and crawl old against new before DNS changes:

```sh
wp-migration-verify scan-dump dump.sql.gz --old-domain old.example.com
wp-migration-verify crawl https://old.example.com https://new.example.com --resolve new.example.com:443:192.0.2.10
echo 's:3:"abcd";' | wp-migration-verify check-value
```

Exit codes: `0` verified match, `1` differences, `2` input failure (nothing verified). `--strict` makes warnings fail.

## Example output

From the CI lab, after a naive `sed` migration (trimmed; full file in `evidence/migration-lab/compare-naive.txt`):

```text
wp-migration-verify compare: DIFFERENCES FOUND (exit 1)
[PASS] Content counts: all 6 content types match (59 items)
[FAIL] Serialized PHP values: 3 values broken by the migration (_wpmv_map_settings, theme_mods_ipsum, wpmv_demo_settings); WordPress reads each as false
       options.option_value theme_mods_ipsum #359: string declares 74 bytes but the closing quote is not there; the text runs 78 bytes (+4)
[PASS] Uploads: all 57 source files present (361,310 bytes); sizes match, 57 checksums compared
[PASS] WooCommerce order storage (HPOS): both sides use HPOS with sync; order tables consistent
14 passed, 0 warnings, 1 failed, 0 skipped
```

## How it works

```mermaid
flowchart LR
  A[old site] -->|wp eval-file exporter| M1[source.json]
  B[new site] -->|wp eval-file exporter| M2[target.json]
  D[SQL dump] --> S[scan-dump]
  M1 --> C[compare]
  M2 --> C
  A -->|GET| W[crawl]
  B -->|GET via --resolve| W
  C --> R[report: text / JSON / HTML]
  S --> R
  W --> R
```

Decisions:

- The serialized checker is a port of PHP's `unserialize()` grammar, tested against real PHP on 6,000 generated cases, so "broken" means PHP would reject it, with the byte offset.
- Old-host references are found in 5 encodings: plain, JSON-escaped (`https:\/\/`), URL-encoded, protocol-relative and bare host. Page builders store the escaped forms.
- Manifests are plain JSON with a schema (`schema_version` 2; version 1 files still load). The exporter reads only; the CLI never connects to a database.
- The crawl samples sitemap URLs with a fixed seed, follows no redirects, and sends GET only. `--resolve`/`--connect-to` keep Host, SNI and certificate checks on the real name.
- An empty or broken manifest is an input failure (exit 2), never a match.

## Checks

| Command | Checks |
|---|---|
| `compare` | site URLs, critical settings, tables/engines/charsets, row counts, content counts, serialized values, double-encoded UTF-8, old-domain references, uploads (size + sha256), WooCommerce orders, HPOS sync, subscriptions, users and roles, WP-Cron, plugins and theme |
| `scan-dump` | serialized values, old-domain references, double-encoded UTF-8, dump parsing (gzip, truncation) |
| `crawl` | status, redirect targets, titles, canonicals, robots noindex, old host in new HTML |

The page lists what each check compares and when it fails or warns.

## Tested on

| Layer | What runs | Where |
|---|---|---|
| Python | 3.10, 3.13: unit, property (Hypothesis) and differential tests | CI |
| Exporter | PHP 8.3, PHPStan level 6, `php -l` | CI |
| Migration lab | WordPress 7.2, WooCommerce 11.3.2, PHP 8.3, MariaDB 11.4, two containers, three migrations | CI (`.github/workflows/lab.yml`) |
| Browser | the same package on Pyodide 314.0.8 | Pages |

Lab data is fictional. Subscriptions in the lab are simulated rows in the WooCommerce orders table; the Subscriptions plugin was not installed. Not tested: multisite, MySQL 5.7, offloaded uploads.

## Compared with other tools

- `wp search-replace` (WP-CLI), Better Search Replace, interconnect/it Search-Replace-DB: these do the replace correctly; they do not verify the result against the source. Use them to migrate, this to check.
- Migration plugins (WP Migrate and similar): move data and report their own progress; they do not compare uploads by checksum, HPOS sync, cron or plugin state between two independent exports.
- A link checker or SEO crawler: sees pages only. In the lab, the naive migration passed the crawl while 3 options were unreadable.

## Limits and safety

- Read-only: the exporter only reads; the CLI reads files; the crawl sends GET requests.
- Uploads hashing can be sampled (`hash-sample=N`) on large sites; sizes are always compared.
- Row counts on busy sites change between exports; logs, sessions, caches and queues only warn.
- Single-site only; multisite networks are not handled.

## Related tools

- [wp-incident-lab](https://github.com/iammehedi1/wp-incident-lab)
- [dns-cutover-workbench](https://github.com/iammehedi1/dns-cutover-workbench)
- [wp-hosting-doctor](https://github.com/iammehedi1/wp-hosting-doctor)
- [woo-cache-check](https://github.com/iammehedi1/woo-cache-check)
- [request-path-inspector](https://github.com/iammehedi1/request-path-inspector)
- [nginx-wp-lint](https://github.com/iammehedi1/nginx-wp-lint)

More: https://mehediwp.com/

## License

MIT. Fonts in `src/wp_migration_verify/assets/` are under the SIL Open Font License (files included).
