---
version: 1
slug: "scripts-build-site-py"
primary_target: "scripts/build_site.py"
related_targets: ["src/wp_migration_verify/render_html.py"]
---

# Surface: Pages walkthrough (site/) and the CLI HTML report (render_html.py)

Mode: Read (walkthrough, report), with one Operate panel (the in-browser lab). Audience: hosting engineers and senior reviewers checking whether the tool proves what it claims. Task: understand the result of a migration in seconds, then drill to the exact row, key and byte. Proof: CI migration-lab evidence (real runs on throwaway containers, fictional content) and fixtures (synthetic, labelled). Constraint: static on GitHub Pages under /wp-migration-verify/; the report is one self-contained file with no network.

Unattended run: no decision page was served (subagent, no question tool); the assigned direction is built as dealt. Grounded list, by resonance: 1 laboratory certificate of analysis with chain of custody, 2 freight bill of lading and outturn report, 3 building survey condition report, 4 engineering drawing sheet under check (assigned), 5 aircraft maintenance release, 6 removal-company inventory, 7 statistical yearbook tables.

## Direction contract

THESIS: The report is a drawing sheet that has been checked. Every finding is located by a zone reference, measured with a dimension line, and marked by the checker. It refuses the dark dashboard of green and red pills.

OWN-WORLD: drafting-film white ground, blue-black ink linework, checker's red pencil for failures, highlighter yellow behind verified values, non-photo blue pencil for notes and warnings, graphite for skipped. Lettering: Barlow (ISO-drafting grotesk) for all text; Red Hat Mono only for bytes, hashes, paths and numbers. Margin zone grid (A-H, 1-n) on the sheet border; title block bottom-right on desktop, top on mobile; revision table for the three lab runs. State is a mark, not a hue: tick, cross, query, dash, always with a word.

STORY: The reader sees the verdict and exit code in the title block, reads which checks failed, opens one, sees the serialized string dimensioned (declared 60 bytes, measured 64, +4), then sees that the same code ran in CI on two WordPress containers, and tries it in the browser.

FIRST VIEWPORT: Left: page title and one-sentence purpose, then the naive-migration detail drawing: the broken widget_text value with a dimension line over the string and the +4 callout in red pencil. Right/bottom: title block with result, exit code, inputs sha256, commit. Primary action: "Run it in your browser" link to the lab section; secondary: GitHub.

FORM: engineering drawing sheet under check, position 4 of 7; seed:8a972368f2d197ea
Raises: from brick instructions (declined): every element sits on one module grid, the stud discipline becomes an 8px module and zone grid. From cutting bench (declined): state is a mark, not a hue. From datamatics (declined): table density courage, tabular numerals, no decorative grey boxes. From j-card (declined): figures right-aligned tight to the rule. Deep dive, club sleeve: declined, nothing kept.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
