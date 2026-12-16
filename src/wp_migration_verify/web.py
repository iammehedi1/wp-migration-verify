"""Entry points for the in-browser lab on the project page (run by Pyodide, same code as the CLI).

Every function takes bytes or text that the browser already holds and returns a dict. Nothing
is sent anywhere: the page loads the Python runtime from its own origin and runs locally.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import zlib
from typing import Any

from .compare import compare, input_error_report
from .manifest import ManifestError, parse
from .phpserial import check, looks_serialized, trim
from .render_html import render_body
from .scan import scan_dump


def _hosts(text: str) -> list[str]:
    return [h.strip() for h in text.replace(",", " ").split() if h.strip()]


def _raw(data: Any) -> bytes:
    # a browser Uint8Array arrives as a Pyodide JsProxy with to_bytes(); CPython callers pass bytes
    return bytes(data.to_bytes() if hasattr(data, "to_bytes") else data)


def _out(report: dict[str, Any]) -> dict[str, Any]:
    return {"exit_code": report["exit_code"], "result": report["result"], "html": render_body(report), "report": report}


def check_value(text: str) -> dict[str, Any]:
    """Same verdict as `wp-migration-verify check-value`; exit code 0 valid, 1 broken, 2 not serialized."""
    data = trim(text)
    if not looks_serialized(data):
        return {"exit_code": 2, "serialized": False, "bytes": len(data)}
    err = check(data)
    out: dict[str, Any] = {"exit_code": 0 if err is None else 1, "serialized": True, "bytes": len(data), "error": None}
    if err is not None:
        e = err.as_dict()
        start = max(0, err.offset - 30)
        out["error"] = e
        out["before"] = data[start:err.offset].decode("utf-8", "replace")
        out["after"] = data[err.offset:err.offset + 50].decode("utf-8", "replace")
    return out


def scan(data: Any, name: str, old_hosts: str) -> dict[str, Any]:
    """Same report as `wp-migration-verify scan-dump`; gzip is detected by magic bytes."""
    raw = _raw(data)
    fh: Any = io.BytesIO(raw)
    if raw[:2] == b"\x1f\x8b":
        fh = gzip.GzipFile(fileobj=fh)
    try:
        report = scan_dump(fh, name, _hosts(old_hosts))
    except (OSError, EOFError, zlib.error) as exc:
        return _out(input_error_report([{"label": "dump", "path": name, "message": f"cannot read ({exc})"}], "scan-dump"))
    if report["stats"]["rows"] == 0:  # type: ignore[index]
        return _out(input_error_report([{"label": "dump", "path": name,
                                         "message": "no INSERT rows found; not a SQL dump, or an empty one"}], "scan-dump"))
    report["strict"] = False
    return _out(report)


def compare_manifests(src: Any, src_name: str, tgt: Any, tgt_name: str,
                      old_hosts: str = "") -> dict[str, Any]:
    """Same report as `wp-migration-verify compare SOURCE TARGET`."""
    loaded = {}
    errors = []
    for label, raw, name in (("source", _raw(src), src_name), ("target", _raw(tgt), tgt_name)):
        try:
            loaded[label] = (parse(raw, name, label), hashlib.sha256(raw).hexdigest())
        except ManifestError as exc:
            errors.append({"label": exc.label, "path": exc.path, "message": exc.message})
    if errors:
        return _out(input_error_report(errors))
    (sd, ss), (td, ts) = loaded["source"], loaded["target"]
    return _out(compare(sd, src_name, ss, td, tgt_name, ts, _hosts(old_hosts)))
