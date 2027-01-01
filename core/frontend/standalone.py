"""Shared controls for self-contained HTML responses, including offline error pages."""

from pathlib import Path

STANDALONE_CONTROLS = (Path(__file__).parent / "static/assets/css/standalone-controls.css").read_text(encoding="utf-8")
