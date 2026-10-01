"""Persistent settings, stored per-user outside the app folder."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

APP_DIR_NAME = "LeadForge"

MODE_WEBSITE = "Website leads"
MODE_RECEPTIONIST = "AI Receptionist"
MODES = (MODE_RECEPTIONIST, MODE_WEBSITE)

# What switching mode resets the search sliders to. Receptionist mode wants
# busy offices (lots of reviews) and does NOT care whether they have a site.
MODE_PRESETS: dict[str, dict[str, Any]] = {
    MODE_RECEPTIONIST: {
        "business_type": "Dentist",
        "min_rating": 3.5,
        "min_reviews": 40,
        "only_without_website": False,
    },
    MODE_WEBSITE: {
        "business_type": "Coffee Shop",
        "min_rating": 4.2,
        "min_reviews": 15,
        "only_without_website": True,
    },
}

DEFAULTS: dict[str, Any] = {
    "mode": MODE_RECEPTIONIST,
    "api_key": "",
    "business_type": "Dentist",
    "location": "",
    "radius_km": 15.0,
    "min_rating": 3.5,
    "min_reviews": 40,
    "max_leads": 25,
    "only_without_website": False,
    "enrich_socials": True,
    "skip_closed": True,
    "hide_worked": True,
    "extra_notes": "",
    "last_export_dir": "",
    "prompt_style": "Full build brief",
    # sales settings (AI receptionist pitch + ROI pages)
    "your_name": "",
    "company": "",
    "demo_number": "",
    "monthly_price": 297.0,
    "patient_value": 800.0,
    "calls_per_day": 25,
    "missed_pct": 15.0,
    "new_patient_pct": 10.0,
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
                if "mode" not in stored:
                    # Config from before modes existed: start in the new
                    # receptionist mode with its filters, not the old website ones.
                    cfg.update(MODE_PRESETS[MODE_RECEPTIONIST])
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
