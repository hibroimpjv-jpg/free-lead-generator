"""Persistent settings, stored per-user outside the app folder."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

APP_DIR_NAME = "LeadForge"

DEFAULTS: dict[str, Any] = {
    "api_key": "",
    "business_type": "Coffee Shop",
    "location": "",
    "radius_km": 15.0,
    "min_rating": 4.2,
    "min_reviews": 15,
    "max_leads": 25,
    "only_without_website": True,
    "enrich_socials": True,
    "skip_closed": True,
    "extra_notes": "",
    "last_export_dir": "",
    "prompt_style": "Full build brief",
}


def app_data_dir() -> Path:
    """%APPDATA%/LeadForge on Windows, ~/.config/LeadForge elsewhere."""
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    path = Path(base) / APP_DIR_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


CONFIG_PATH = app_data_dir() / "config.json"


def load() -> dict[str, Any]:
    cfg = dict(DEFAULTS)
    try:
        if CONFIG_PATH.exists():
            stored = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(stored, dict):
                cfg.update({k: v for k, v in stored.items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass  # corrupt or unreadable config -> fall back to defaults
    return cfg


def save(cfg: dict[str, Any]) -> None:
    try:
        clean = {k: v for k, v in cfg.items() if k in DEFAULTS}
        CONFIG_PATH.write_text(json.dumps(clean, indent=2), encoding="utf-8")
    except OSError:
        pass


def default_output_dir() -> Path:
    """Where exports land by default: Desktop/LeadForge Leads."""
    desktop = Path(os.path.expanduser("~")) / "Desktop"
    base = desktop if desktop.is_dir() else Path(os.path.expanduser("~"))
    out = base / "LeadForge Leads"
    out.mkdir(parents=True, exist_ok=True)
    return out
