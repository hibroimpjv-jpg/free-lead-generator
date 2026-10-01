"""Call tracker: a tiny local CRM so you never call the same office twice.

Stored as JSON next to config.json, keyed by Google place_id, so a lead keeps
its status across searches - search the same area next week and every office
you already worked shows up with its status and notes.
"""

from __future__ import annotations

import csv
import json
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Any

from . import config
from .models import Lead

STATUSES = (
    "New",
    "No answer",
    "Gatekeeper",
    "Callback",
    "Demo booked",
    "Not interested",
    "Closed - won",
    "Do not call",
)
# Leads in these states are finished - "hide worked leads" drops them.
DONE_STATUSES = {"Not interested", "Closed - won", "Do not call"}

TRACKER_PATH = config.app_data_dir() / "tracker.json"


class Tracker:
    def __init__(self, path: Path | None = None):
        self.path = Path(path or TRACKER_PATH)
        self._lock = threading.Lock()
        self.records: dict[str, dict[str, Any]] = {}
        self.load()

    # ------------------------------------------------------------- storage
    def load(self) -> None:
        try:
            if self.path.exists():
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    self.records = {k: v for k, v in data.items() if isinstance(v, dict)}
        except (OSError, ValueError):
            self.records = {}

    def save(self) -> None:
        with self._lock:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.records, indent=2, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)

    # ------------------------------------------------------------- queries
    @staticmethod
    def key(lead: Lead) -> str:
        return lead.place_id or f"{lead.name}|{lead.address}"

    def get(self, lead: Lead) -> dict[str, Any]:
        return self.records.get(self.key(lead), {})

    def status(self, lead: Lead) -> str:
        return self.get(lead).get("status", "New")

    def is_done(self, lead: Lead) -> bool:
        return self.status(lead) in DONE_STATUSES

    def callbacks_due(self, on: date | None = None) -> list[dict[str, Any]]:
        """Callbacks scheduled for today or earlier that are still open."""
        today = (on or date.today()).isoformat()
        due = [
            r for r in self.records.values()
            if r.get("callback") and r["callback"][:10] <= today and r.get("status") not in DONE_STATUSES
        ]
        return sorted(due, key=lambda r: r.get("callback", ""))

    def pipeline(self) -> list[dict[str, Any]]:
        """Every tracked lead: callbacks first (soonest), then most recently touched."""
        rows = list(self.records.values())
        rows.sort(key=lambda r: (not r.get("callback"), r.get("callback", ""), r.get("updated", "")))
        return rows

    # ------------------------------------------------------------- updates
    def update(self, lead: Lead, status: str, notes: str, callback: str) -> dict[str, Any]:
        now = datetime.now().isoformat(timespec="minutes")
        rec = self.records.setdefault(self.key(lead), {"history": [], "created": now})
        old_status = rec.get("status", "New")
        rec.update({
            "name": lead.name,
            "phone": lead.phone,
            "address": lead.address,
            "owner": lead.owner_name,
            "maps_url": lead.maps_url,
            "status": status,
            "notes": notes,
            "callback": callback.strip(),
            "updated": now,
        })
        if status != old_status or not rec["history"]:
            rec["history"].append({"at": now, "status": status})
        self.save()
        return rec

    def export_csv(self, path: Path) -> Path:
        path = Path(path)
        cols = ["Name", "Phone", "Owner", "Status", "Callback", "Notes", "Address",
                "Google Maps", "Last Updated", "History"]
        with path.open("w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.writer(fh)
            writer.writerow(cols)
            for r in self.pipeline():
                history = " > ".join(f"{h['at']} {h['status']}" for h in r.get("history", []))
                writer.writerow([
                    r.get("name", ""), r.get("phone", ""), r.get("owner", ""), r.get("status", ""),
                    r.get("callback", ""), r.get("notes", ""), r.get("address", ""),
                    r.get("maps_url", ""), r.get("updated", ""), history,
                ])
        return path


def valid_callback(text: str) -> bool:
    """Accept '', 'YYYY-MM-DD' or 'YYYY-MM-DD HH:MM'."""
    text = text.strip()
    if not text:
        return True
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M"):
        try:
            datetime.strptime(text, fmt)
            return True
        except ValueError:
            continue
    return False
