"""Self-contained HTML rendering of any report. Placeholder until the designed report lands."""

from __future__ import annotations

from html import escape
from typing import Any

from .render_text import render_text


def render_html(report: dict[str, Any]) -> str:
    return f"<!doctype html><meta charset=utf-8><title>wp-migration-verify</title><pre>{escape(render_text(report))}</pre>\n"
