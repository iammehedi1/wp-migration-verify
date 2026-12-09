"""Command line entry point.

Exit codes:
  0  verified match: both manifests valid and every check passed or was skipped
  1  differences: both manifests valid and at least one check failed
  2  input failure: a manifest is missing, unreadable, malformed or off-schema,
     or the command line is invalid. Nothing was verified.
"""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .compare import EXIT_INPUT_ERROR, compare, input_error_report
from .manifest import ManifestError, load

STATUS_LABEL = {"pass": "PASS", "fail": "FAIL", "skipped": "SKIP"}
RESULT_LABEL = {"match": "VERIFIED MATCH", "differences": "DIFFERENCES FOUND", "input_error": "INPUT FAILURE"}


def render_text(report: dict) -> str:
    lines = [f"wp-migration-verify: {RESULT_LABEL[report['result']]} (exit {report['exit_code']})"]
    if report["result"] == "input_error":
        lines += [f"  {e['label']}: {e['path']}: {e['message']}" for e in report["errors"]]
        lines.append("Nothing was compared. Fix the input and run again.")
        return "\n".join(lines) + "\n"
    for label in ("source", "target"):
        i = report["inputs"][label]
        lines.append(f"{label:<8}{i['path']}  {i['home_url']}  sha256:{i['sha256'][:12]}")
    lines.append("")
    for c in report["checks"]:
        lines.append(f"[{STATUS_LABEL[c['status']]}] {c['title']}: {c['summary']}")
        if c["id"] in ("content_counts", "woocommerce_orders"):
            for r in c["rows"]:
                if not r["match"]:
                    lines.append(f"       {r['name']:<20} source {r['source']:>7,}  target {r['target']:>7,}  ({r['delta']:+,})")
        elif c["id"] == "media":
            lines += [f"       missing  {p}" for p in c["missing"]]
            lines += [f"       changed  {m['path']}  size {m['source_size']:,} -> {m['target_size']:,}" for m in c["changed"]]
        elif c["id"] == "old_domain_urls":
            lines += [f"       {r['host']:<36} {r['count']:>5,} reference{'' if r['count'] == 1 else 's'}" for r in c["rows"]]
    t = report["totals"]
    lines += ["", f"{t['pass']} passed, {t['fail']} failed, {t['skipped']} skipped"]
    return "\n".join(lines) + "\n"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="wp-migration-verify",
        description="Compare two WordPress manifest snapshots. Inputs are only read, never written.",
        epilog="Exit codes: 0 verified match, 1 differences found, 2 input failure (nothing verified).",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)
    c = sub.add_parser("compare", help="compare a source and a target manifest",
                       epilog="Exit codes: 0 verified match, 1 differences found, 2 input failure.")
    c.add_argument("source", help="manifest exported from the old site")
    c.add_argument("target", help="manifest exported from the migrated site")
    c.add_argument("--json", action="store_true", help="print the report as JSON")
    c.add_argument("--old-domain", action="append", default=[], metavar="HOST",
                   help="extra old host to search for in target content (repeatable)")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    loaded, errors = {}, []
    for label in ("source", "target"):
        path = getattr(args, label)
        try:
            loaded[label] = (path, *load(path, label))
        except ManifestError as exc:
            errors.append({"label": exc.label, "path": exc.path, "message": exc.message})
    if errors:
        report = input_error_report(errors)
    else:
        (sp, sd, ss), (tp, td, ts) = loaded["source"], loaded["target"]
        report = compare(sd, sp, ss, td, tp, ts, args.old_domain)

    if args.json:
        sys.stdout.write(json.dumps(report, indent=2, sort_keys=True) + "\n")
    elif report["exit_code"] == EXIT_INPUT_ERROR:
        sys.stderr.write(render_text(report))
    else:
        sys.stdout.write(render_text(report))
    return report["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
