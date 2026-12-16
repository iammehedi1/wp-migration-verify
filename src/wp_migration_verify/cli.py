"""Command line entry point.

Exit codes (every command):
  0  verified match / clean: every check passed, warned or was skipped with a reason
  1  differences: at least one check failed (with --strict, warnings count as failures)
  2  input failure: a file is missing, unreadable, malformed or off-schema, a site could not
     be crawled at all, or the command line is invalid. Nothing was verified.

Reports go to stdout. No command writes files, so an input can never be overwritten.
"""

from __future__ import annotations

import argparse
import json
import sys
import zlib
from typing import Any

from . import __version__
from .compare import EXIT_INPUT_ERROR, compare, input_error_report
from .manifest import ManifestError, load
from .render_text import render_text

EXIT_HELP = "exit codes: 0 verified match, 1 differences found, 2 input failure (nothing verified)"


def _formats(p: argparse.ArgumentParser) -> None:
    p.add_argument("--format", choices=("text", "json", "html"), default="text",
                   help="report format on stdout (default: text)")
    p.add_argument("--json", action="store_const", const="json", dest="format", help="same as --format json")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="wp-migration-verify",
        description="Prove a WordPress migration is complete. Read-only: inputs are only read, sites only get GET requests.",
        epilog=EXIT_HELP,
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True, metavar="COMMAND")

    c = sub.add_parser(
        "compare", help="compare manifests exported from the old and the new site",
        description="Compare two manifests made by exporter/export-manifest.php "
                    "(wp eval-file export-manifest.php old-host=OLD > manifest.json).",
        epilog=EXIT_HELP)
    c.add_argument("source", help="manifest exported from the old site")
    c.add_argument("target", help="manifest exported from the migrated site")
    c.add_argument("--old-domain", action="append", default=[], metavar="HOST",
                   help="extra old host to look for in target content (repeatable); the source home host is always used")
    c.add_argument("--strict", action="store_true", help="treat warnings as failures (exit 1)")
    _formats(c)

    s = sub.add_parser(
        "scan-dump", help="check a SQL dump for broken serialized data, old-domain references and mojibake",
        description="Stream a mysqldump / wp db export / phpMyAdmin dump (plain or gzip, or - for stdin) "
                    "and report serialized PHP values that no longer unserialize, references to old hosts in "
                    "every encoding, and double-encoded UTF-8. No database server needed.",
        epilog=EXIT_HELP)
    s.add_argument("dump", help="SQL dump file (.sql or .sql.gz), or - for stdin")
    s.add_argument("--old-domain", action="append", default=[], metavar="HOST",
                   help="host that should no longer appear (repeatable)")
    s.add_argument("--prefix", help="table prefix (default: detected from <prefix>options + <prefix>posts)")
    s.add_argument("--strict", action="store_true", help="treat warnings as failures (exit 1)")
    _formats(s)

    w = sub.add_parser(
        "crawl", help="sample sitemap URLs and compare status, title, canonical and redirects on old vs new",
        description="Fetch a deterministic sample of sitemap URLs from both sites (GET only, redirects "
                    "recorded, not followed). Use --resolve or --connect-to to reach the new server "
                    "before DNS points at it.",
        epilog="example: crawl https://shop.example.com https://shop.example.com --connect-to "
               "shop.example.com:443:203.0.113.10:443   (old = current DNS, new = new server)\n" + EXIT_HELP)
    w.add_argument("old", help="old site base URL, e.g. https://shop.example.com")
    w.add_argument("new", help="new site base URL (may be the same URL when combined with --connect-to)")
    w.add_argument("--sitemap", help="sitemap path or URL on the old site (default: robots.txt, then "
                                     "/wp-sitemap.xml, /sitemap_index.xml, /sitemap.xml)")
    w.add_argument("--paths", metavar="FILE",
                   help="extra paths to compare, one per line (redirect sources, top landing pages)")
    w.add_argument("--sample", type=int, default=50, metavar="N", help="pages to compare (default 50)")
    w.add_argument("--seed", default="wp-migration-verify", help="sampling seed; same seed, same pages")
    w.add_argument("--resolve", action="append", default=[], metavar="HOST:PORT:ADDR",
                   help="like curl --resolve: connect to ADDR for HOST:PORT (repeatable)")
    w.add_argument("--connect-to", action="append", default=[], metavar="HOST:PORT:ADDR:PORT",
                   help="like curl --connect-to (repeatable)")
    w.add_argument("--timeout", type=float, default=15.0, help="seconds per request (default 15)")
    w.add_argument("--workers", type=int, default=4, help="parallel requests (default 4)")
    w.add_argument("--insecure", action="store_true", help="do not verify TLS certificates (staging only)")
    w.add_argument("--strict", action="store_true", help="treat warnings as failures (exit 1)")
    _formats(w)

    v = sub.add_parser(
        "check-value", help="diagnose one serialized PHP value read from stdin",
        description="Read one value (for example an option_value copied from phpMyAdmin) from stdin and "
                    "say whether PHP can unserialize it, and where it breaks.",
        epilog="exit codes: 0 valid, 1 broken, 2 not serialized data")
    v.add_argument("--json", action="store_true", help="print the result as JSON")
    return p


def _emit(report: dict[str, Any], fmt: str) -> int:
    if fmt == "json":
        sys.stdout.write(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    elif fmt == "html":
        from .render_html import render_html
        sys.stdout.write(render_html(report))
    elif report["exit_code"] == EXIT_INPUT_ERROR:
        sys.stderr.write(render_text(report))
    else:
        sys.stdout.write(render_text(report))
    return int(report["exit_code"])


def _strict(report: dict[str, Any], strict: bool) -> dict[str, Any]:
    if strict and report["result"] == "match" and any(c["status"] == "warn" for c in report["checks"]):
        report.update(result="differences", exit_code=1)
    report["strict"] = strict
    return report


def cmd_compare(args: argparse.Namespace) -> int:
    loaded: dict[str, tuple[str, Any, str]] = {}
    errors = []
    for label in ("source", "target"):
        path = getattr(args, label)
        try:
            loaded[label] = (path, *load(path, label))
        except ManifestError as exc:
            errors.append({"label": exc.label, "path": exc.path, "message": exc.message})
    if errors:
        return _emit(input_error_report(errors), args.format)
    (sp, sd, ss), (tp, td, ts) = loaded["source"], loaded["target"]
    return _emit(compare(sd, sp, ss, td, tp, ts, args.old_domain, args.strict), args.format)


def cmd_scan(args: argparse.Namespace) -> int:
    from .scan import scan_dump, scan_path
    try:
        if args.dump == "-":
            report = scan_dump(sys.stdin.buffer, "-", args.old_domain, args.prefix)
        else:
            report = scan_path(args.dump, args.old_domain, args.prefix)
    except (OSError, EOFError, zlib.error) as exc:
        msg = ("file not found" if isinstance(exc, FileNotFoundError)
               else f"cannot read ({getattr(exc, 'strerror', None) or exc})")
        return _emit(input_error_report([{"label": "dump", "path": args.dump, "message": msg}], "scan-dump"),
                     args.format)
    if report["stats"]["rows"] == 0:  # type: ignore[index]
        return _emit(input_error_report([{"label": "dump", "path": args.dump,
                                          "message": "no INSERT rows found; not a SQL dump, or an empty one"}],
                                        "scan-dump"), args.format)
    return _emit(_strict(report, args.strict), args.format)


def cmd_crawl(args: argparse.Namespace) -> int:
    from .crawl import CrawlInputError, crawl, parse_route, read_paths
    try:
        routes = [parse_route(r, False) for r in args.resolve] + [parse_route(r, True) for r in args.connect_to]
        if args.sample < 1:
            raise CrawlInputError("--sample must be at least 1")
        report = crawl(args.old, args.new, sitemap=args.sitemap, n=args.sample, seed=args.seed, routes=routes,
                       timeout=args.timeout, insecure=args.insecure, workers=args.workers,
                       extra_paths=read_paths(args.paths) if args.paths else None)
    except CrawlInputError as exc:
        return _emit(input_error_report([{"label": "crawl", "path": args.old, "message": str(exc)}], "crawl"),
                     args.format)
    return _emit(_strict(report, args.strict), args.format)


def cmd_check_value(args: argparse.Namespace) -> int:
    from .phpserial import check, looks_serialized, trim
    data = trim(sys.stdin.buffer.read())
    if not looks_serialized(data):
        result: dict[str, Any] = {"serialized": False, "valid": None, "bytes": len(data)}
        code = 2
    else:
        err = check(data)
        result = {"serialized": True, "valid": err is None, "bytes": len(data),
                  "error": err.as_dict() if err else None}
        code = 0 if err is None else 1
    if args.json:
        sys.stdout.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
    elif code == 2:
        sys.stdout.write("not serialized PHP data (WordPress would store and return it as a plain string)\n")
    elif code == 0:
        sys.stdout.write(f"valid: PHP unserialize() accepts these {len(data):,} bytes\n")
    else:
        e = result["error"]
        sys.stdout.write(f"broken at byte {e['offset']}: {e['message']}\n")
        start = max(0, e["offset"] - 30)
        snippet = data[start:e["offset"] + 50].decode("utf-8", "replace")
        sys.stdout.write(f"  ...{snippet}...\n  {' ' * (3 + len(data[start:e['offset']].decode('utf-8', 'replace')))}^\n")
        sys.stdout.write("WordPress reads this value as false. Fix it with a serialization-aware tool "
                         "(wp search-replace), not a text replace.\n")
    return code


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handler = {"compare": cmd_compare, "scan-dump": cmd_scan, "crawl": cmd_crawl, "check-value": cmd_check_value}
    return handler[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
