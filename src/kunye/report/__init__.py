"""Rendering a :class:`~kunye.models.ScanReport` for people and programs."""

from kunye.report._display import display
from kunye.report.json_ import render_json
from kunye.report.text import render_text

__all__ = ["display", "render_json", "render_text"]
