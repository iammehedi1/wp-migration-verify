# wp-migration-verify

A read-only Python CLI that proves a WordPress migration is complete. Export a manifest from the old site and one from the new site, then compare them for:

- **Missing or changed media**: every upload path, with sha256 and size.
- **Content counts**: rows per post type.
- **Old-domain URLs**: absolute links to the old host left in post content, postmeta and options.
- **WooCommerce order counts**: orders per status (HPOS or legacy tables).

It tells an input failure apart from a verified match. A missing, broken or empty manifest is never reported as "match".

**Preview:** https://iammehedi1.github.io/wp-migration-verify/ (a sample report rendered by the CLI from fictional fixtures at build time, with the exit-code legend and downloads.)

## Setup

Python 3.10 or newer. No runtime dependencies (standard library only).

```sh
python3 -m venv .venv
.venv/bin/pip install -e '.[test]'
```

## Usage

```sh
wp-migration-verify compare fixtures/source.json fixtures/target-match.json
wp-migration-verify compare fixtures/source.json fixtures/target-drift.json --json > report.json
wp-migration-verify compare old.json new.json --old-domain staging.example.org
```

`--old-domain` adds hosts to search for besides the source's `home_url` host (repeatable). If source and target share a host and no extra host is given, the URL check is skipped with a stated reason.

### Exit codes

| Code | Result | Meaning |
|---|---|---|
| 0 | Verified match | Both manifests valid; every check passed or was skipped with a reason. |
| 1 | Differences found | Both manifests valid; at least one check failed. |
| 2 | Input failure | A manifest is missing, unreadable, not UTF-8 JSON, off-schema, or empty, or the command line is wrong. Nothing was verified. |

Human-readable output goes to stdout (stderr for input failures). `--json` always prints a JSON report to stdout, including for input failures (`"result": "input_error"`, with no `checks`).

### Exporting a manifest

On the server that hosts the site, with WP-CLI:

```sh
wp eval-file exporter/export-manifest.php > manifest.json
```

The exporter only runs `SELECT` queries and reads files under the uploads directory. It skips revisions and auto-drafts in content counts, and skips GUIDs in the URL scan (GUIDs should keep the old domain). Keep real manifests on the machine that produced them: they list every upload path and order count of a live store.

## Manifest format

Versioned JSON, documented in [`schema/manifest.v1.schema.json`](schema/manifest.v1.schema.json). Required keys: `schema` (`"wp-migration-verify/manifest"`), `schema_version` (`1`), `site.home_url`, `content_counts`, `media[]` (`path`, `sha256`, `size`), `url_hosts`, and `woocommerce` (`null` when not installed, else `{"order_counts": {...}}`). Unknown keys are ignored, so later exporters can add fields without breaking v1 readers.

## Tests

```sh
.venv/bin/pytest -v
```

Covers: matching pair (exit 0), intentional mismatch with each difference asserted (exit 1), malformed JSON, wrong schema version, bad fields, empty inventory, missing file, directory input and usage errors (all exit 2), deterministic text and JSON output, input files byte-identical (sha256, size, mtime) after every run, read-only (0444) inputs, and the Pages build resolving every local link.

CI also runs `scripts/ci-exporter.sh`: a throwaway WordPress + WooCommerce site on MariaDB, exported before and after a `wp search-replace` (expects exit 0) and after deliberate damage (expects exit 1 with the exact missing file). That job needs Docker and runs only in GitHub Actions.

## Fixtures

All fictional ("Juniper Lane Bakery", reserved `example.com` / `example.net` hosts):

- `fixtures/source.json`: the old site.
- `fixtures/target-match.json`: a clean migration to a new host.
- `fixtures/target-drift.json`: two missing files, one truncated file, two lost posts, 23 old-host links, three lost completed orders.

`tests/data/` holds the broken manifests used for the exit 2 cases.

## Architecture decisions

- **Standard library only.** Easy to copy onto a server and run without pip access.
- **Manifests, not live connections.** The CLI never talks to a database or site. It compares two files, so it can run anywhere and cannot change either site.
- **Read-only by construction.** Inputs are opened once with `open(path, "rb")`; the exact bytes are hashed and the hash goes in the report, so a report can be tied to the files it checked. There is no output-file option that could overwrite an input; redirect stdout instead.
- **Input failure is its own exit code.** An empty inventory (no content and no media) is rejected, because an exporter that silently failed would otherwise "match" another failed export.
- **Deterministic reports.** Sorted keys and rows, no timestamps added by the tool. The same inputs give byte-identical output.
- **Extra media in the target is reported but not a failure.** Missing and changed files are failures.
- **The preview is built by the CLI.** `scripts/build_site.py` runs the real command on the fixtures, fails the build if any exit code is not the expected 0/1/2, and renders the JSON into static HTML with relative URLs.

## Known limits

- Media is compared by path, size and sha256 from the manifests. The tool does not fetch files from either site.
- The URL scan counts hosts in absolute `http(s)://` URLs (plain and JSON-escaped). It does not decode serialized PHP or base64 payloads, and does not see protocol-relative `//host` links.
- Content counts are per post type only; it does not diff individual posts, terms, users or comments.
- Multisite is not handled; export each site separately.
- The JSON Schema file documents the format; the CLI enforces the same rules in code and does not read the schema file.

## License

MIT. The preview uses IBM Plex (SIL Open Font License 1.1, license in `site/fonts/OFL.txt`).
