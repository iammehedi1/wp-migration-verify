# Product

<!-- impeccable:product-schema 1 -->

<!-- Inferred from the owner's written brief (BRIEF-V2, project 03) by an unattended agent; no interview took place. -->

## Platform

web

## Users

WordPress hosting and support engineers, agency developers and senior hosting staff who move live sites between servers (often WooCommerce stores) and must say, with evidence, that nothing was lost before DNS is switched or the old server is shut down. Secondary audience: senior engineers and CTOs judging the owner's portfolio, who skim the README and the Pages walkthrough for verifiable depth.

## Product Purpose

A read-only CLI that proves a WordPress migration is complete. It compares manifests exported from the old and new site (tables, charsets, settings, uploads, serialized data integrity, old-domain references in every encoding, WooCommerce orders, HPOS sync, subscriptions, users, cron, plugins, theme), scans SQL dumps for serialized data broken by a naive search-replace before import, and crawls sitemap samples on both sites with host overrides so it works before DNS changes. Success: a migration ships with a report that names every gap, or states that every check passed, and never mistakes a failed export for a match.

## Positioning

The headline proof is a real migration between two WordPress containers in CI, including a deliberately broken `sed` search-replace that corrupts serialized PHP; the tool catches it and WordPress itself is shown reading the damaged option as false. Its serialized-data validator is differentially tested against PHP's own `unserialize()`.

## Operating Context

Run from a terminal on the server (exporter via WP-CLI) or a laptop (compare, scan-dump, crawl). Reports go to stdout as text, JSON or a self-contained HTML file that is attached to tickets or sent to a client. Exit codes 0 match, 1 differences, 2 input failure drive automation.

## Capabilities and Constraints

- Read-only by construction: no command writes files; crawl only sends GET requests.
- Standard library Python 3.10+; exporter is a WP-CLI eval-file script (PHP 7.4+).
- The Pages site must work fully on GitHub Pages under `/wp-migration-verify/` with synthetic data, and runs the real Python package in the browser.

## Brand Commitments

- Do not name any employer of the owner. No fake stars, users, testimonials or invented metrics. Plain, specific technical English.
- Owner portfolio: https://mehediwp.com/ (link only).

## Evidence on Hand

- `fixtures/*.json`: fictional "Juniper Lane Bakery" manifests (synthetic).
- `evidence/migration-lab/`: manifests and reports produced by the CI migration lab (real runs of the code on throwaway containers; fictional content).
- No customer data, benchmarks beyond committed ones, or user counts exist; none may be invented.

## Product Principles

1. An input failure is never a pass.
2. Every number on a page comes from a committed artifact.
3. Say what was simulated and what ran where.
4. The report names the exact row, key and byte offset, not just a count.
