"""LeadForge desktop UI."""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import traceback
import webbrowser
from datetime import date, datetime, timedelta
from pathlib import Path
from tkinter import messagebox, ttk

import customtkinter as ctk

from .. import APP_NAME, __version__, config
from ..config import MODE_PRESETS, MODE_RECEPTIONIST, MODE_WEBSITE, MODES
from ..enrich import Enricher
from ..exporter import export_all, export_csv, export_html
from ..models import Lead
from ..places import PlacesClient, PlacesError
from ..promptgen import PROMPT_STYLES, build_pitch, build_prompt
from ..receptionist import (
    SalesSettings,
    analyse,
    build_receptionist_pitch,
    build_receptionist_prompt,
    opportunity_score,
    roi_summary,
)
from ..roipage import build_roi_page
from ..tracker import DONE_STATUSES, STATUSES, Tracker, valid_callback

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

BG = "#0f1115"
CARD = "#171a21"
LINE = "#252a34"
DIM = "#9aa3b0"
ACCENT = "#f2994a"
GOOD = "#5cc98b"

BUSINESS_TYPES = [
    "Coffee Shop", "Cafe", "Restaurant", "Pizzeria", "Bakery", "Bar", "Brewery",
    "Food Truck", "Auto Repair Shop", "Car Detailing", "Tire Shop", "Barbershop",
    "Hair Salon", "Nail Salon", "Spa", "Massage Therapist", "Tattoo Shop", "Gym",
    "Yoga Studio", "Martial Arts School", "Dentist", "Chiropractor", "Veterinarian",
    "Physical Therapist", "Plumber", "Electrician", "HVAC Contractor", "Roofing Contractor",
    "General Contractor", "Landscaping", "Lawn Care", "Cleaning Service", "Pest Control",
    "Moving Company", "Locksmith", "Appliance Repair", "Pet Grooming", "Dog Daycare",
    "Florist", "Jewelry Store", "Furniture Store", "Butcher Shop", "Boutique",
    "Photographer", "Law Firm", "Accountant", "Real Estate Agency", "Insurance Agency",
    "Daycare", "Driving School", "Dry Cleaner", "Print Shop", "Computer Repair",
]

DENTAL_TYPES = [
    "Dentist", "Dental Clinic", "Family Dentist", "Cosmetic Dentist", "Pediatric Dentist",
    "Orthodontist", "Emergency Dentist", "Dental Implants", "Oral Surgeon", "Endodontist",
    "Periodontist", "Prosthodontist",
]

SUBTITLES = {
    MODE_RECEPTIONIST: "dental offices losing calls - pitch them an AI receptionist",
    MODE_WEBSITE: "high-rated local businesses with no website",
}

SETUP_TEXT = """LeadForge needs a Google Places API key to pull business data.

It is free for normal use - Google gives every account a monthly credit that
covers thousands of leads - but you do have to create the key yourself.

  1.  Go to  console.cloud.google.com/projectcreate  and make a project.

  2.  In that project, open "APIs & Services" > "Library" and enable:
          - Places API (New)          <- required
          - Geocoding API             <- optional, improves location lookup

  3.  Go to "APIs & Services" > "Credentials" > "Create credentials" > "API key".
      Copy the key.

  4.  Enable billing on the project (Billing > Link a billing account).
      Google requires a card on file even while you stay inside the free credit.

  5.  Paste the key below and hit Save.

Leave "Application restrictions" set to None, or use an IP restriction.
An HTTP-referrer restriction will NOT work from a desktop app."""


def open_path(path: Path) -> None:
    try:
        if sys.platform == "win32":
            os.startfile(str(path))  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.run(["open", str(path)], check=False)
        else:
            subprocess.run(["xdg-open", str(path)], check=False)
    except OSError:
        pass


def _flat_button(parent, text: str, command, width: int = 112, height: int = 28) -> ctk.CTkButton:
    return ctk.CTkButton(parent, text=text, width=width, height=height, fg_color=BG, hover_color=LINE,
                         border_width=1, border_color=LINE, font=("Segoe UI", 12), command=command)


class ApiKeyDialog(ctk.CTkToplevel):
    def __init__(self, master, current: str, on_save):
        super().__init__(master)
        self.title("Google Places API key")
        self.geometry("720x620")
        self.configure(fg_color=BG)
        self.on_save = on_save
        self.transient(master)

        ctk.CTkLabel(self, text="Set up your API key", font=("Segoe UI", 20, "bold")).pack(
            anchor="w", padx=24, pady=(22, 8)
        )
        box = ctk.CTkTextbox(self, height=340, fg_color=CARD, border_color=LINE, border_width=1,
                             font=("Consolas", 12), wrap="word")
        box.pack(fill="both", expand=True, padx=24)
        box.insert("1.0", SETUP_TEXT)
        box.configure(state="disabled")

        ctk.CTkButton(
            self, text="Open Google Cloud Console", height=32, fg_color=CARD,
            hover_color=LINE, border_width=1, border_color=LINE,
            command=lambda: webbrowser.open("https://console.cloud.google.com/apis/credentials"),
        ).pack(anchor="w", padx=24, pady=(12, 4))

        ctk.CTkLabel(self, text="API key", text_color=DIM).pack(anchor="w", padx=24, pady=(8, 2))
        self.entry = ctk.CTkEntry(self, height=38, placeholder_text="AIza...", show="•")
        self.entry.pack(fill="x", padx=24)
        self.entry.insert(0, current)

        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=24, pady=16)
        self.show_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(row, text="Show key", variable=self.show_var, command=self._toggle).pack(side="left")
        ctk.CTkButton(row, text="Save", width=110, height=36, command=self._save).pack(side="right")

        self.after(120, self._focus)

    def _focus(self) -> None:
        try:
            self.grab_set()
            self.lift()
            self.entry.focus_set()
        except Exception:
            pass

    def _toggle(self) -> None:
        self.entry.configure(show="" if self.show_var.get() else "•")

    def _save(self) -> None:
        self.on_save(self.entry.get().strip())
        self.destroy()


class SalesSettingsDialog(ctk.CTkToplevel):
    """Your details for the call script + the ROI assumptions."""

    FIELDS = (
        ("your_name", "Your name", "Used in the call script and ROI page", str),
        ("company", "Your company", "Optional", str),
        ("demo_number", "Demo line phone number", "The number your AI receptionist demo answers on", str),
        ("monthly_price", "Your monthly price ($)", "What you charge per office per month", float),
        ("patient_value", "Value of one new patient ($)", "First-year revenue from a new patient", float),
        ("calls_per_day", "Calls per day (typical office)", "ROI assumption", int),
        ("missed_pct", "Calls missed (%)", "ROI assumption", float),
        ("new_patient_pct", "Missed calls that were a lost new patient (%)", "ROI assumption", float),
    )

    def __init__(self, master, cfg: dict, on_save):
        super().__init__(master)
        self.title("Sales settings")
        self.geometry("560x720")
        self.configure(fg_color=BG)
        self.on_save = on_save
        self.transient(master)

        ctk.CTkLabel(self, text="Sales settings", font=("Segoe UI", 20, "bold")).pack(
            anchor="w", padx=24, pady=(22, 2))
        ctk.CTkLabel(self, text="Fills in the AI receptionist call script, ROI tab and ROI pages.",
                     text_color=DIM, font=("Segoe UI", 12)).pack(anchor="w", padx=24, pady=(0, 10))

        body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=12)
        self.entries: dict[str, ctk.CTkEntry] = {}
        for key, label, hint, kind in self.FIELDS:
            ctk.CTkLabel(body, text=label, font=("Segoe UI", 13)).pack(anchor="w", padx=12, pady=(10, 0))
            entry = ctk.CTkEntry(body, height=34)
            entry.pack(fill="x", padx=12)
            value = cfg.get(key, "")
            entry.insert(0, f"{value:g}" if isinstance(value, float) else str(value))
            ctk.CTkLabel(body, text=hint, text_color=DIM, font=("Segoe UI", 11)).pack(anchor="w", padx=12)
            self.entries[key] = entry

        ctk.CTkButton(self, text="Save", width=120, height=36, command=self._save).pack(
            anchor="e", padx=24, pady=16)
        self.after(120, self._focus)

    def _focus(self) -> None:
        try:
            self.grab_set()
            self.lift()
        except Exception:
            pass

    def _save(self) -> None:
        values: dict = {}
        for key, label, _hint, kind in self.FIELDS:
            raw = self.entries[key].get().strip()
            if kind is str:
                values[key] = raw
                continue
            try:
                number = kind(float(raw.replace("$", "").replace(",", "").replace("%", "")))
            except ValueError:
                messagebox.showwarning(APP_NAME, f"'{label}' needs a number.", parent=self)
                return
            if number < 0 or (key.endswith("_pct") and number > 100):
                messagebox.showwarning(APP_NAME, f"'{label}' is out of range.", parent=self)
                return
            values[key] = number
        self.on_save(values)
        self.destroy()


class PipelineWindow(ctk.CTkToplevel):
    """Every office you've ever tracked, across all searches."""

    COLS = (("name", "Office", 230), ("phone", "Phone", 120), ("owner", "Ask for", 120),
            ("status", "Status", 110), ("callback", "Callback", 140), ("updated", "Last touched", 140),
            ("notes", "Notes", 260))

    def __init__(self, master, tracker: Tracker, out_dir: Path):
        super().__init__(master)
        self.title("Pipeline - every office you've worked")
        self.geometry("1140x560")
        self.configure(fg_color=BG)
        self.tracker = tracker
        self.out_dir = out_dir
        self.transient(master)

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=16, pady=(14, 6))
        self.title_lbl = ctk.CTkLabel(top, text="", font=("Segoe UI", 15, "bold"))
        self.title_lbl.pack(side="left")
        _flat_button(top, "Export CSV", self._export).pack(side="right", padx=4)
        _flat_button(top, "Open in Maps", self._maps).pack(side="right", padx=4)
        _flat_button(top, "Copy phone", self._copy_phone).pack(side="right", padx=4)
        _flat_button(top, "Refresh", self.refresh).pack(side="right", padx=4)

        wrap = ctk.CTkFrame(self, fg_color=CARD, corner_radius=8)
        wrap.pack(fill="both", expand=True, padx=16, pady=(0, 16))
        self.tree = ttk.Treeview(wrap, columns=[c[0] for c in self.COLS], show="headings",
                                 selectmode="browse", style="LF.Treeview")
        for key, title, width in self.COLS:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor="w", stretch=(key == "notes"))
        self.tree.tag_configure("due", foreground=ACCENT)
        self.tree.tag_configure("done", foreground="#6a7280")
        self.tree.pack(side="left", fill="both", expand=True, padx=(12, 0), pady=12)
        bar = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        bar.pack(side="right", fill="y", pady=12, padx=(0, 12))
        self.tree.configure(yscrollcommand=bar.set)
        self.rows: list[dict] = []
        self.refresh()

    def refresh(self) -> None:
        self.tracker.load()
        self.rows = self.tracker.pipeline()
        self.tree.delete(*self.tree.get_children())
        today = date.today().isoformat()
        for i, r in enumerate(self.rows):
            tags = ()
            if r.get("status") in DONE_STATUSES:
                tags = ("done",)
            elif r.get("callback") and r["callback"][:10] <= today:
                tags = ("due",)
            self.tree.insert("", "end", iid=str(i), tags=tags, values=(
                r.get("name", ""), r.get("phone", ""), r.get("owner", ""), r.get("status", ""),
                r.get("callback", ""), r.get("updated", "").replace("T", " "),
                " ".join(r.get("notes", "").split())[:120],
            ))
        due = len(self.tracker.callbacks_due())
        self.title_lbl.configure(text=f"{len(self.rows)} offices tracked  -  {due} callbacks due")

    def _selected(self) -> dict | None:
        sel = self.tree.selection()
        return self.rows[int(sel[0])] if sel else None

    def _copy_phone(self) -> None:
        row = self._selected()
        if row and row.get("phone"):
            self.clipboard_clear()
            self.clipboard_append(row["phone"])

    def _maps(self) -> None:
        row = self._selected()
        if row and row.get("maps_url"):
            webbrowser.open(row["maps_url"])

    def _export(self) -> None:
        path = self.out_dir / f"pipeline-{datetime.now().strftime('%Y-%m-%d_%H%M')}.csv"
        try:
            self.tracker.export_csv(path)
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"Could not write the file:\n\n{exc}", parent=self)
            return
        open_path(path.parent)


class LeadForgeApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME} {__version__} - local business leads from Google Maps")
        width = min(1380, self.winfo_screenwidth() - 80)
        height = min(880, self.winfo_screenheight() - 120)
        self.geometry(f"{width}x{height}")
        self.minsize(1080, 660)
        self.configure(fg_color=BG)

        self.cfg = config.load()
        self.tracker = Tracker()
        self.leads: list[Lead] = []
        self.current: Lead | None = None
        self.queue: queue.Queue = queue.Queue()
        self.worker: threading.Thread | None = None
        self.stop_flag = threading.Event()
        self.sort_state: dict[str, bool] = {}
        self.last_label = ""

        self._build_layout()
        self._restore()
        self.after(120, self._pump)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        if not self.cfg.get("api_key"):
            self.after(400, self.open_key_dialog)
        else:
            due = len(self.tracker.callbacks_due())
            if due:
                self._set_status(f"{due} callback{'s' if due != 1 else ''} due today - open Pipeline to see them")

    # ---------------------------------------------------------------- mode
    @property
    def mode(self) -> str:
        return self.cfg.get("mode", MODE_RECEPTIONIST)

    @property
    def receptionist(self) -> bool:
        return self.mode == MODE_RECEPTIONIST

    @property
    def sales(self) -> SalesSettings:
        return SalesSettings.from_config(self.cfg)

    # ------------------------------------------------------------- layout
    def _build_layout(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self._style_tree()
        self._build_header()
        self._build_sidebar()
        self._build_main()
        self._build_statusbar()

    def _build_header(self) -> None:
        bar = ctk.CTkFrame(self, fg_color=CARD, corner_radius=0, height=58)
        bar.grid(row=0, column=0, columnspan=2, sticky="ew")
        bar.grid_propagate(False)

        ctk.CTkLabel(bar, text="LeadForge", font=("Segoe UI", 20, "bold"),
                     text_color=ACCENT).pack(side="left", padx=(20, 12), pady=12)
        self.mode_switch = ctk.CTkSegmentedButton(
            bar, values=list(MODES), height=32, command=self._on_mode_change,
            selected_color=ACCENT, selected_hover_color="#d8853f", text_color="#e8eaed",
        )
        self.mode_switch.pack(side="left", padx=(0, 12))
        self.subtitle = ctk.CTkLabel(bar, text="", text_color=DIM, font=("Segoe UI", 13))
        self.subtitle.pack(side="left")

        ctk.CTkButton(bar, text="API key", width=90, height=32, fg_color=BG,
                      hover_color=LINE, border_width=1, border_color=LINE,
                      command=self.open_key_dialog).pack(side="right", padx=(6, 20), pady=12)
        self.key_dot = ctk.CTkLabel(bar, text="", font=("Segoe UI", 13))
        self.key_dot.pack(side="right", padx=4)
        ctk.CTkButton(bar, text="Sales settings", width=116, height=32, fg_color=BG,
                      hover_color=LINE, border_width=1, border_color=LINE,
                      command=self.open_sales_dialog).pack(side="right", padx=6, pady=12)
        ctk.CTkButton(bar, text="Pipeline", width=96, height=32, fg_color=BG,
                      hover_color=LINE, border_width=1, border_color=LINE,
                      command=self.open_pipeline).pack(side="right", padx=6, pady=12)

    def _build_sidebar(self) -> None:
        side = ctk.CTkScrollableFrame(self, fg_color=CARD, corner_radius=0, width=340)
        side.grid(row=1, column=0, sticky="nsw", rowspan=1)
        self.side = side
        pad = {"padx": 18, "fill": "x"}

        def heading(parent, text: str, top: int = 18) -> None:
            ctk.CTkLabel(parent, text=text.upper(), text_color=DIM,
                         font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=18, pady=(top, 6))

        heading(side, "What to look for", 12)
        self.type_box = ctk.CTkComboBox(side, values=DENTAL_TYPES, height=36)
        self.type_box.pack(**pad)
        ctk.CTkLabel(side, text="Pick one or type anything", text_color=DIM,
                     font=("Segoe UI", 11)).pack(anchor="w", padx=18, pady=(3, 0))

        heading(side, "Where")
        self.loc_entry = ctk.CTkEntry(side, height=36, placeholder_text="Austin, TX  /  M1 2AB  /  lat,lng")
        self.loc_entry.pack(**pad)

        self.radius_lbl = ctk.CTkLabel(side, text="Radius: 15 km", text_color=DIM, font=("Segoe UI", 12))
        self.radius_lbl.pack(anchor="w", padx=18, pady=(12, 0))
        self.radius = ctk.CTkSlider(side, from_=1, to=50, number_of_steps=49,
                                    command=lambda v: self.radius_lbl.configure(
                                        text=f"Radius: {int(float(v))} km  ({int(float(v) * 0.621)} mi)"))
        self.radius.pack(**pad)

        heading(side, "Lead quality")
        self.rating_lbl = ctk.CTkLabel(side, text="Minimum rating: 4.2", text_color=DIM, font=("Segoe UI", 12))
        self.rating_lbl.pack(anchor="w", padx=18)
        self.rating = ctk.CTkSlider(side, from_=3.0, to=5.0, number_of_steps=20,
                                    command=lambda v: self.rating_lbl.configure(
                                        text=f"Minimum rating: {float(v):.1f}"))
        self.rating.pack(**pad)

        self.reviews_lbl = ctk.CTkLabel(side, text="Minimum reviews: 15", text_color=DIM, font=("Segoe UI", 12))
        self.reviews_lbl.pack(anchor="w", padx=18, pady=(12, 0))
        self.reviews = ctk.CTkSlider(side, from_=0, to=300, number_of_steps=60,
                                     command=lambda v: self.reviews_lbl.configure(
                                         text=f"Minimum reviews: {int(float(v))}"))
        self.reviews.pack(**pad)

        self.leads_lbl = ctk.CTkLabel(side, text="How many leads: 25", text_color=DIM, font=("Segoe UI", 12))
        self.leads_lbl.pack(anchor="w", padx=18, pady=(12, 0))
        self.max_leads = ctk.CTkSlider(side, from_=5, to=200, number_of_steps=39,
                                       command=lambda v: self.leads_lbl.configure(
                                           text=f"How many leads: {int(float(v))}"))
        self.max_leads.pack(**pad)

        heading(side, "Filters")
        self.no_site = ctk.CTkCheckBox(side, text="Only businesses with NO website")
        self.no_site.pack(anchor="w", padx=18, pady=3)
        self.enrich = ctk.CTkCheckBox(side, text="Find email / Facebook / Instagram")
        self.enrich.pack(anchor="w", padx=18, pady=3)
        self.skip_closed = ctk.CTkCheckBox(side, text="Skip permanently closed")
        self.skip_closed.pack(anchor="w", padx=18, pady=3)
        self.hide_worked = ctk.CTkCheckBox(side, text="Skip offices I've finished (tracker)")
        self.hide_worked.pack(anchor="w", padx=18, pady=3)

        # ----- mode-specific block: website prompt style vs sales settings
        self.website_section = ctk.CTkFrame(side, fg_color="transparent")
        heading(self.website_section, "Website prompt")
        self.style_menu = ctk.CTkOptionMenu(self.website_section, values=list(PROMPT_STYLES), height=34,
                                            command=lambda _: self._refresh_prompt())
        self.style_menu.pack(**pad)
        ctk.CTkLabel(self.website_section, text="Extra instructions for the AI (optional)", text_color=DIM,
                     font=("Segoe UI", 11)).pack(anchor="w", padx=18, pady=(10, 4))
        self.notes = ctk.CTkTextbox(self.website_section, height=86, fg_color=BG, border_color=LINE,
                                    border_width=1, font=("Segoe UI", 12), wrap="word")
        self.notes.pack(**pad)

        self.sales_section = ctk.CTkFrame(side, fg_color="transparent")
        heading(self.sales_section, "Your pitch")
        self.sales_lbl = ctk.CTkLabel(self.sales_section, text="", text_color=DIM, justify="left",
                                      font=("Segoe UI", 12), anchor="w")
        self.sales_lbl.pack(anchor="w", padx=18)
        ctk.CTkButton(self.sales_section, text="Sales settings...", height=32, fg_color=BG, hover_color=LINE,
                      border_width=1, border_color=LINE, command=self.open_sales_dialog).pack(
            padx=18, pady=(8, 0), fill="x")

        self.search_btn = ctk.CTkButton(side, text="Find leads", height=44, font=("Segoe UI", 15, "bold"),
                                        fg_color=ACCENT, hover_color="#d8853f", text_color="#12141a",
                                        command=self.start_search)
        self.search_btn.pack(padx=18, pady=(20, 6), fill="x")
        self.stop_btn = ctk.CTkButton(side, text="Stop", height=32, fg_color=BG, hover_color=LINE,
                                      border_width=1, border_color=LINE, state="disabled",
                                      command=self.stop_search)
        self.stop_btn.pack(padx=18, pady=(0, 20), fill="x")

    def _build_main(self) -> None:
        main = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        main.grid(row=1, column=1, sticky="nsew", padx=(1, 0))
        main.grid_rowconfigure(0, weight=3, minsize=220)
        main.grid_rowconfigure(1, weight=4)
        main.grid_columnconfigure(0, weight=1)

        # ----- results table
        wrap = ctk.CTkFrame(main, fg_color=CARD, corner_radius=8)
        wrap.grid(row=0, column=0, sticky="nsew", padx=12, pady=(12, 6))
        wrap.grid_rowconfigure(1, weight=1)
        wrap.grid_columnconfigure(0, weight=1)

        top = ctk.CTkFrame(wrap, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 4))
        self.count_lbl = ctk.CTkLabel(top, text="No leads yet", font=("Segoe UI", 14, "bold"))
        self.count_lbl.pack(side="left")

        for text, cmd in (
            ("Export everything", self.export_everything),
            ("Call sheet", self.export_call_sheet),
            ("CSV", self.export_csv_only),
        ):
            _flat_button(top, text, cmd).pack(side="right", padx=4)

        cols = ("n", "name", "rating", "reviews", "phone", "contact", "city", "status", "score")
        self.tree = ttk.Treeview(wrap, columns=cols, show="headings", selectmode="browse", style="LF.Treeview")
        headings = {
            "n": ("#", 38), "name": ("Business", 230), "rating": ("Rating", 58),
            "reviews": ("Reviews", 72), "phone": ("Phone", 132), "contact": ("Contacts", 124),
            "city": ("City", 104), "status": ("Status", 100), "score": ("Score", 58),
        }
        for key, (title, width) in headings.items():
            self.tree.heading(key, text=title, command=lambda k=key: self._sort_by(k))
            anchor = "w" if key in ("name", "phone", "city", "contact", "status") else "center"
            self.tree.column(key, width=width, anchor=anchor, stretch=(key == "name"))
        self.tree.tag_configure("done", foreground="#6a7280")
        self.tree.grid(row=1, column=0, sticky="nsew", padx=(12, 0), pady=(4, 12))

        bar = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        bar.grid(row=1, column=1, sticky="ns", pady=(4, 12), padx=(0, 12))
        self.tree.configure(yscrollcommand=bar.set)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<Double-1>", lambda _e: self.open_maps())

        # ----- detail tabs
        self.tabs = ctk.CTkTabview(main, fg_color=CARD, corner_radius=8,
                                   segmented_button_selected_color=ACCENT,
                                   segmented_button_selected_hover_color="#d8853f",
                                   text_color="#e8eaed")
        self.tabs.grid(row=1, column=0, sticky="nsew", padx=12, pady=(6, 12))
        for name in ("Overview", "Call script", "AI prompt", "ROI", "Tracker", "Reviews"):
            self.tabs.add(name)

        self.overview = self._make_pane(self.tabs.tab("Overview"))
        self._overview_buttons(self.tabs.tab("Overview"))
        self.pitch_box = self._make_pane(self.tabs.tab("Call script"))
        self._copy_bar(self.tabs.tab("Call script"), "Copy script", lambda: self.pitch_box,
                       "  read it, don't recite it - and log the outcome in the Tracker tab")
        self.prompt_box = self._make_pane(self.tabs.tab("AI prompt"), mono=True)
        self.prompt_hint = self._copy_bar(self.tabs.tab("AI prompt"), "Copy prompt", lambda: self.prompt_box, "")
        self.roi_box = self._make_pane(self.tabs.tab("ROI"), mono=True)
        self._roi_buttons(self.tabs.tab("ROI"))
        self._build_tracker_tab(self.tabs.tab("Tracker"))
        self.reviews_box = self._make_pane(self.tabs.tab("Reviews"))

    def _make_pane(self, parent, mono: bool = False) -> ctk.CTkTextbox:
        parent.grid_rowconfigure(0, weight=1)
        parent.grid_columnconfigure(0, weight=1)
        box = ctk.CTkTextbox(parent, fg_color=BG, border_color=LINE, border_width=1, wrap="word",
                             font=("Consolas", 12) if mono else ("Segoe UI", 13))
        box.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
        box.configure(state="disabled")
        return box

    def _copy_bar(self, parent, label: str, getter, hint: str) -> ctk.CTkLabel:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.grid(row=1, column=0, sticky="ew", padx=6, pady=(0, 6))
        ctk.CTkButton(row, text=label, width=140, height=32, fg_color=ACCENT,
                      hover_color="#d8853f", text_color="#12141a", font=("Segoe UI", 13, "bold"),
                      command=lambda: self._copy(getter())).pack(side="left")
        hint_lbl = ctk.CTkLabel(row, text=hint, text_color=DIM, font=("Segoe UI", 11))
        hint_lbl.pack(side="left")
        return hint_lbl

    def _overview_buttons(self, parent) -> None:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.grid(row=1, column=0, sticky="ew", padx=6, pady=(0, 6))
        for text, cmd in (
            ("Open in Google Maps", self.open_maps),
            ("Website", lambda: self._open_field("website")),
            ("Facebook", lambda: self._open_field("facebook")),
            ("Instagram", lambda: self._open_field("instagram")),
            ("Copy phone", self.copy_phone),
        ):
            ctk.CTkButton(row, text=text, height=30, width=136, fg_color=CARD, hover_color=LINE,
                          border_width=1, border_color=LINE, font=("Segoe UI", 12),
                          command=cmd).pack(side="left", padx=(0, 6))

    def _roi_buttons(self, parent) -> None:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.grid(row=1, column=0, sticky="ew", padx=6, pady=(0, 6))
        ctk.CTkButton(row, text="Save ROI page", width=140, height=32, fg_color=ACCENT,
                      hover_color="#d8853f", text_color="#12141a", font=("Segoe UI", 13, "bold"),
                      command=self.save_roi_page).pack(side="left")
        ctk.CTkButton(row, text="Change assumptions", width=150, height=32, fg_color=CARD, hover_color=LINE,
                      border_width=1, border_color=LINE, font=("Segoe UI", 12),
                      command=self.open_sales_dialog).pack(side="left", padx=6)
        ctk.CTkLabel(row, text="  interactive page for the owner - attach it to your follow-up email",
                     text_color=DIM, font=("Segoe UI", 11)).pack(side="left")

    def _build_tracker_tab(self, parent) -> None:
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(2, weight=1)

        quick = ctk.CTkFrame(parent, fg_color="transparent")
        quick.grid(row=0, column=0, sticky="ew", padx=6, pady=(6, 4))
        ctk.CTkLabel(quick, text="Quick log:", text_color=DIM, font=("Segoe UI", 12)).pack(side="left", padx=(0, 6))
        for status in ("No answer", "Gatekeeper", "Demo booked", "Not interested"):
            ctk.CTkButton(quick, text=status, width=110, height=28, fg_color=CARD, hover_color=LINE,
                          border_width=1, border_color=LINE, font=("Segoe UI", 12),
                          command=lambda s=status: self._quick_status(s)).pack(side="left", padx=(0, 6))

        form = ctk.CTkFrame(parent, fg_color="transparent")
        form.grid(row=1, column=0, sticky="ew", padx=6, pady=4)
        ctk.CTkLabel(form, text="Status", text_color=DIM, font=("Segoe UI", 12)).pack(side="left")
        self.status_menu = ctk.CTkOptionMenu(form, values=list(STATUSES), width=150, height=30)
        self.status_menu.pack(side="left", padx=(6, 16))
        ctk.CTkLabel(form, text="Callback", text_color=DIM, font=("Segoe UI", 12)).pack(side="left")
        self.callback_entry = ctk.CTkEntry(form, width=150, height=30, placeholder_text="YYYY-MM-DD HH:MM")
        self.callback_entry.pack(side="left", padx=6)
        for text, days in (("Tomorrow", 1), ("Next week", 7)):
            ctk.CTkButton(form, text=text, width=84, height=28, fg_color=CARD, hover_color=LINE,
                          border_width=1, border_color=LINE, font=("Segoe UI", 12),
                          command=lambda d=days: self._set_callback(d)).pack(side="left", padx=(0, 6))

        self.tracker_notes = ctk.CTkTextbox(parent, fg_color=BG, border_color=LINE, border_width=1,
                                            wrap="word", font=("Segoe UI", 13))
        self.tracker_notes.grid(row=2, column=0, sticky="nsew", padx=6, pady=4)

        bottom = ctk.CTkFrame(parent, fg_color="transparent")
        bottom.grid(row=3, column=0, sticky="ew", padx=6, pady=(0, 6))
        ctk.CTkButton(bottom, text="Save", width=120, height=32, fg_color=ACCENT, hover_color="#d8853f",
                      text_color="#12141a", font=("Segoe UI", 13, "bold"),
                      command=self.save_tracker).pack(side="left")
        self.history_lbl = ctk.CTkLabel(bottom, text="", text_color=DIM, font=("Segoe UI", 11),
                                        anchor="w", justify="left")
        self.history_lbl.pack(side="left", padx=12)

    def _build_statusbar(self) -> None:
        bar = ctk.CTkFrame(self, fg_color=CARD, corner_radius=0, height=44)
        bar.grid(row=2, column=0, columnspan=2, sticky="ew")
        bar.grid_propagate(False)
        self.status = ctk.CTkLabel(bar, text="Ready", text_color=DIM, font=("Segoe UI", 12), anchor="w")
        self.status.pack(side="left", padx=20)
        self.progress = ctk.CTkProgressBar(bar, width=280, height=8, progress_color=ACCENT)
        self.progress.pack(side="right", padx=20)
        self.progress.set(0)

    def _style_tree(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("LF.Treeview", background=BG, fieldbackground=BG, foreground="#e8eaed",
                        rowheight=30, borderwidth=0, font=("Segoe UI", 12))
        style.configure("LF.Treeview.Heading", background=CARD, foreground=DIM, relief="flat",
                        font=("Segoe UI", 11, "bold"), padding=(6, 6))
        style.map("LF.Treeview.Heading", background=[("active", LINE)])
        style.map("LF.Treeview", background=[("selected", "#2b3442")],
                  foreground=[("selected", "#ffffff")])

    # ------------------------------------------------------------ settings
    def _restore(self) -> None:
        c = self.cfg
        self.mode_switch.set(self.mode)
        self.type_box.set(c["business_type"])
        self.loc_entry.insert(0, c["location"])
        self.radius.set(c["radius_km"])
        self.radius_lbl.configure(text=f"Radius: {int(c['radius_km'])} km  ({int(c['radius_km'] * 0.621)} mi)")
        self.max_leads.set(c["max_leads"])
        self.leads_lbl.configure(text=f"How many leads: {int(c['max_leads'])}")
        for widget, key in ((self.enrich, "enrich_socials"),
                            (self.skip_closed, "skip_closed"),
                            (self.hide_worked, "hide_worked")):
            widget.select() if c[key] else widget.deselect()
        self._apply_quality(c)
        self.style_menu.set(c["prompt_style"])
        self.notes.insert("1.0", c["extra_notes"])
        self._update_key_dot()
        self._apply_mode_chrome()

    def _apply_quality(self, values: dict) -> None:
        """Rating / reviews / website filter - the settings a mode switch resets."""
        self.rating.set(values["min_rating"])
        self.rating_lbl.configure(text=f"Minimum rating: {float(values['min_rating']):.1f}")
        self.reviews.set(values["min_reviews"])
        self.reviews_lbl.configure(text=f"Minimum reviews: {int(values['min_reviews'])}")
        self.no_site.select() if values["only_without_website"] else self.no_site.deselect()

    def _apply_mode_chrome(self) -> None:
        """Everything on screen that reads differently per mode."""
        rec = self.receptionist
        self.subtitle.configure(text=SUBTITLES[self.mode])
        self.type_box.configure(values=DENTAL_TYPES if rec else BUSINESS_TYPES)
        self.enrich.configure(text="Find owner, email & phone complaints" if rec
                              else "Find email / Facebook / Instagram")
        self.tree.heading("contact", text="Ask for" if rec else "Contacts")
        self.tree.heading("score", text="Opp." if rec else "Score")
        self.prompt_hint.configure(
            text="  paste into your voice agent (Vapi, Retell, Bland, Synthflow...) before you call"
            if rec else "  paste straight into Claude, ChatGPT, v0, Lovable, Bolt...")

        self.website_section.pack_forget()
        self.sales_section.pack_forget()
        (self.sales_section if rec else self.website_section).pack(fill="x", before=self.search_btn)
        self._update_sales_label()

    def _update_sales_label(self) -> None:
        s = self.sales
        missing = [label for label, value in (("your name", s.your_name), ("demo number", s.demo_number))
                   if not value]
        text = (f"Demo line: {s.demo_number or 'not set'}\n"
                f"Price: ${s.monthly_price:,.0f}/mo   New patient: ${s.patient_value:,.0f}")
        if missing:
            text += f"\nSet {' and '.join(missing)} before calling"
        self.sales_lbl.configure(text=text, text_color=ACCENT if missing else DIM)

    def _on_mode_change(self, mode: str) -> None:
        if mode == self.mode:
            return
        preset = MODE_PRESETS[mode]
        self.cfg["mode"] = mode
        self.type_box.set(preset["business_type"])
        self._apply_quality(preset)
        self._apply_mode_chrome()
        self.cfg.update(self._collect())
        config.save(self.cfg)

        if self.leads:
            if self.receptionist:
                self.leads.sort(key=lambda x: x.opportunity, reverse=True)
            else:
                self.leads.sort(key=lambda x: x.score, reverse=True)
            self._fill_tree()
            if self.current:
                self._show(self.current)

        if mode == MODE_RECEPTIONIST:
            self._set_status("AI Receptionist mode: website filter OFF, dentists, 40+ reviews, ranked by "
                             "missed-call opportunity")
        else:
            self._set_status("Website mode: only businesses with no website")

    def _collect(self) -> dict:
        return {
            "mode": self.mode,
            "api_key": self.cfg.get("api_key", ""),
            "business_type": self.type_box.get().strip(),
            "location": self.loc_entry.get().strip(),
            "radius_km": round(float(self.radius.get()), 1),
            "min_rating": round(float(self.rating.get()), 1),
            "min_reviews": int(self.reviews.get()),
            "max_leads": int(self.max_leads.get()),
            "only_without_website": bool(self.no_site.get()),
            "enrich_socials": bool(self.enrich.get()),
            "skip_closed": bool(self.skip_closed.get()),
            "hide_worked": bool(self.hide_worked.get()),
            "prompt_style": self.style_menu.get(),
            "extra_notes": self.notes.get("1.0", "end").strip(),
            "last_export_dir": self.cfg.get("last_export_dir", ""),
        }

    def _update_key_dot(self) -> None:
        ok = bool(self.cfg.get("api_key"))
        self.key_dot.configure(text="key set" if ok else "no key", text_color=GOOD if ok else ACCENT)

    def open_key_dialog(self) -> None:
        ApiKeyDialog(self, self.cfg.get("api_key", ""), self._save_key)

    def _save_key(self, key: str) -> None:
        self.cfg["api_key"] = key
        config.save(self.cfg)
        self._update_key_dot()
        self._set_status("API key saved" if key else "API key cleared")

    def open_sales_dialog(self) -> None:
        SalesSettingsDialog(self, self.cfg, self._save_sales)

    def _save_sales(self, values: dict) -> None:
        self.cfg.update(values)
        config.save(self.cfg)
        self._update_sales_label()
        if self.current:
            self._show(self.current)
        self._set_status("Sales settings saved - scripts and ROI updated")

    def open_pipeline(self) -> None:
        PipelineWindow(self, self.tracker, self._out_dir())

    # -------------------------------------------------------------- search
    def start_search(self) -> None:
        if self.worker and self.worker.is_alive():
            return
        cfg = self._collect()

        if not cfg["api_key"]:
            messagebox.showwarning(APP_NAME, "Add your Google Places API key first (button top right).")
            self.open_key_dialog()
            return
        if not cfg["business_type"]:
            messagebox.showwarning(APP_NAME, "Pick a business type to search for.")
            return
        if not cfg["location"]:
            messagebox.showwarning(APP_NAME, "Enter a location, e.g. 'Austin, TX'.")
            return

        self.cfg.update(cfg)
        config.save(self.cfg)

        self.leads = []
        self.current = None
        self.tree.delete(*self.tree.get_children())
        for box in (self.overview, self.prompt_box, self.pitch_box, self.roi_box, self.reviews_box):
            self._set_pane(box, "")
        self._load_tracker_fields(None)
        self.count_lbl.configure(text="Searching...")

        self.stop_flag.clear()
        self.search_btn.configure(state="disabled", text="Searching...")
        self.stop_btn.configure(state="normal")
        self.last_label = f"{cfg['business_type']} - {cfg['location']}"

        skip_ids: set[str] = set()
        if cfg["hide_worked"]:
            self.tracker.load()
            skip_ids = {k for k, r in self.tracker.records.items() if r.get("status") in DONE_STATUSES}

        self.worker = threading.Thread(target=self._run_search, args=(cfg, skip_ids), daemon=True)
        self.worker.start()

    def stop_search(self) -> None:
        self.stop_flag.set()
        self._set_status("Stopping...")

    def _run_search(self, cfg: dict, skip_ids: set[str]) -> None:
        def progress(msg: str, frac: float) -> None:
            self.queue.put(("progress", msg, frac))

        receptionist = cfg["mode"] == MODE_RECEPTIONIST
        try:
            client = PlacesClient(cfg["api_key"])
            leads = client.find_leads(
                business_type=cfg["business_type"],
                location=cfg["location"],
                radius_km=cfg["radius_km"],
                min_rating=cfg["min_rating"],
                min_reviews=cfg["min_reviews"],
                max_leads=cfg["max_leads"],
                only_without_website=cfg["only_without_website"],
                skip_closed=cfg["skip_closed"],
                skip_ids=skip_ids,
                progress=lambda m, f: progress(m, f * 0.7),
                should_stop=self.stop_flag.is_set,
            )

            # Offline reads first (owner from reviews, hours gaps) so the web
            # lookup only has to search for what is still missing.
            for lead in leads:
                analyse(lead)

            if leads and cfg["enrich_socials"] and not self.stop_flag.is_set():
                Enricher().enrich_all(
                    leads,
                    workers=3,
                    progress=lambda m, f: progress(m, 0.7 + f * 0.25),
                    should_stop=self.stop_flag.is_set,
                    receptionist=receptionist,
                )

            progress("Writing prompts and scripts...", 0.97)
            for lead in leads:
                lead.opportunity = opportunity_score(lead)
                lead.prompt = build_prompt(lead, cfg["prompt_style"], cfg["extra_notes"])
                lead.receptionist_prompt = build_receptionist_prompt(lead)
            if receptionist:
                leads.sort(key=lambda x: x.opportunity, reverse=True)

            self.queue.put(("done", leads, client.requests_made, client.skipped_known))
        except PlacesError as exc:
            self.queue.put(("error", str(exc)))
        except Exception:
            self.queue.put(("error", "Unexpected error:\n\n" + traceback.format_exc(limit=3)))

    def _pump(self) -> None:
        try:
            while True:
                msg = self.queue.get_nowait()
                kind = msg[0]
                if kind == "progress":
                    self._set_status(msg[1])
                    self.progress.set(msg[2])
                elif kind == "done":
                    self._finish(msg[1], msg[2], msg[3])
                elif kind == "error":
                    self._fail(msg[1])
        except queue.Empty:
            pass
        self.after(120, self._pump)

    def _finish(self, leads: list[Lead], calls: int, skipped: int = 0) -> None:
        self.leads = leads
        self._fill_tree()
        self.search_btn.configure(state="normal", text="Find leads")
        self.stop_btn.configure(state="disabled")
        self.progress.set(1.0 if leads else 0)

        if not leads:
            self.count_lbl.configure(text="No leads matched")
            self._set_status(f"Nothing matched. Try a bigger radius, a lower rating bar, or fewer minimum reviews. ({calls} API calls)")
            return

        no_phone = sum(1 for x in leads if not x.phone)
        self.count_lbl.configure(text=f"{len(leads)} leads")
        skipped_txt = f" Skipped {skipped} you'd already finished." if skipped else ""
        if self.receptionist:
            self._set_status(
                f"{len(leads)} offices, best opportunity first - {len(leads) - no_phone} with a phone, "
                f"{sum(1 for x in leads if x.owner_name)} with an owner name, "
                f"{sum(1 for x in leads if x.phone_pain or x.web_pain)} with phone complaints. "
                f"{calls} API calls used.{skipped_txt}"
            )
        else:
            self._set_status(
                f"{len(leads)} leads - {len(leads) - no_phone} with a phone number, "
                f"{sum(1 for x in leads if x.email)} with an email, "
                f"{sum(1 for x in leads if x.facebook or x.instagram)} with socials. {calls} API calls used.{skipped_txt}"
            )
        self.tree.selection_set(self.tree.get_children()[0])

    def _fail(self, message: str) -> None:
        self.search_btn.configure(state="normal", text="Find leads")
        self.stop_btn.configure(state="disabled")
        self.progress.set(0)
        self.count_lbl.configure(text="Search failed")
        self._set_status("Search failed")
        messagebox.showerror(f"{APP_NAME} - search failed", message)

    # --------------------------------------------------------------- table
    def _row_values(self, i: int, lead: Lead) -> tuple:
        status = self.tracker.status(lead)
        if self.receptionist:
            contact, score = lead.owner_name or "-", str(lead.opportunity)
        else:
            contact, score = lead.socials or "-", f"{lead.score:.2f}"
        return (i, lead.name, f"{lead.rating:.1f}", lead.review_count, lead.phone or "-", contact,
                lead.city or "-", "" if status == "New" else status, score)

    def _fill_tree(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for i, lead in enumerate(self.leads, 1):
            tags = ("done",) if self.tracker.is_done(lead) else ()
            self.tree.insert("", "end", iid=str(i - 1), values=self._row_values(i, lead), tags=tags)

    def _sort_by(self, key: str) -> None:
        if not self.leads:
            return
        reverse = not self.sort_state.get(key, False)
        self.sort_state[key] = reverse
        getters = {
            "n": lambda x: 0, "name": lambda x: x.name.lower(), "rating": lambda x: x.rating,
            "reviews": lambda x: x.review_count, "phone": lambda x: x.phone or "zzz",
            "contact": (lambda x: x.owner_name or "zzz") if self.receptionist else (lambda x: x.socials or "zzz"),
            "city": lambda x: x.city.lower(),
            "status": lambda x: STATUSES.index(self.tracker.status(x)) if self.tracker.status(x) in STATUSES else 0,
            "score": (lambda x: x.opportunity) if self.receptionist else (lambda x: x.score),
        }
        current = self.current
        self.leads.sort(key=getters.get(key, lambda x: x.name), reverse=reverse)
        self._fill_tree()
        if current in self.leads:
            self.tree.selection_set(str(self.leads.index(current)))

    def _on_select(self, _event=None) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        if 0 <= idx < len(self.leads):
            self.current = self.leads[idx]
            self._show(self.current)

    def _overview_text(self, lead: Lead) -> str:
        score_line = (f"{lead.rating} stars   -   {lead.review_count} Google reviews   -   "
                      + (f"opportunity {lead.opportunity}/100" if self.receptionist else f"lead score {lead.score:.2f}"))
        lines = [
            lead.name,
            "=" * max(len(lead.name), 12),
            "",
            f"{lead.category}" + (f"   {lead.price_level}" if lead.price_level else ""),
            score_line,
            "",
        ]
        if self.receptionist:
            if lead.owner_name:
                note = {"business name": "", "reviews": "   (named in reviews - may be an associate, confirm the owner)",
                        "web": "   (found on the web - verify)"}.get(lead.owner_source, "")
                lines.append(f"Ask for    {lead.owner_name}{note}")
            else:
                lines.append("Ask for    owner not found - ask the front desk which doctor owns the practice")
        lines += [
            f"Phone      {lead.phone or 'not found'}" + ("   (found on the web, verify it)" if lead.phone_source == "web" else ""),
            f"Address    {lead.address}",
        ]
        if lead.email:
            lines.append(f"Email      {lead.email}")
        for label, value in (("Website", lead.website), ("Facebook", lead.facebook),
                             ("Instagram", lead.instagram), ("TikTok", lead.tiktok), ("Yelp", lead.yelp)):
            if value:
                lines.append(f"{label:<10} {value}")
        lines.append(f"Maps       {lead.maps_url}")

        if self.receptionist:
            if lead.phone_pain or lead.web_pain:
                lines += ["", "Phone complaints (your opener)"] + [f"  {p}" for p in lead.phone_pain + lead.web_pain]
            else:
                lines += ["", "Phone complaints", "  none in the reviews Google returned - lead with the hours gaps"]
            if lead.hours_gaps:
                lines += ["", "When their phones go unanswered"] + [f"  {g}" for g in lead.hours_gaps]

        if lead.hours:
            lines += ["", "Hours"] + [f"  {h}" for h in lead.hours]
        if lead.attributes:
            lines += ["", "Features", "  " + ", ".join(lead.attributes)]
        if lead.vibe and not self.receptionist:
            lines += ["", "Read of the place", f"  {lead.vibe}"]
        if lead.menu_items:
            lines += ["", "What reviewers keep naming", "  " + ", ".join(lead.menu_items)]
        if lead.summary:
            lines += ["", "Google blurb", f"  {lead.summary}"]
        return "\n".join(lines)

    def _show(self, lead: Lead) -> None:
        self._set_pane(self.overview, self._overview_text(lead))
        if self.receptionist:
            self._set_pane(self.prompt_box, lead.receptionist_prompt)
            self._set_pane(self.pitch_box, build_receptionist_pitch(lead, self.sales))
            self._set_pane(self.roi_box, roi_summary(lead, self.sales))
        else:
            self._set_pane(self.prompt_box, lead.prompt)
            self._set_pane(self.pitch_box, build_pitch(lead))
            self._set_pane(self.roi_box, "The ROI calculator is for AI Receptionist mode - switch modes at the top.")

        if lead.reviews:
            chunks = []
            for r in lead.reviews:
                chunks.append(f"{'*' * int(round(r.rating))}  {r.rating}   {r.author}   {r.relative_time}\n{r.text}\n")
            self._set_pane(self.reviews_box, "\n".join(chunks))
        else:
            self._set_pane(self.reviews_box, "No review text came back for this business.")
        self._load_tracker_fields(lead)

    def _refresh_prompt(self) -> None:
        if not self.current:
            return
        style = self.style_menu.get()
        notes = self.notes.get("1.0", "end").strip()
        for lead in self.leads:
            lead.prompt = build_prompt(lead, style, notes)
        if not self.receptionist:
            self._set_pane(self.prompt_box, self.current.prompt)
        self._set_status(f"Prompts rebuilt as '{style}'")

    def _set_pane(self, box: ctk.CTkTextbox, text: str) -> None:
        box.configure(state="normal")
        box.delete("1.0", "end")
        box.insert("1.0", text)
        box.configure(state="disabled")

    def _set_status(self, text: str) -> None:
        self.status.configure(text=text)

    # ------------------------------------------------------------ tracker
    def _load_tracker_fields(self, lead: Lead | None) -> None:
        rec = self.tracker.get(lead) if lead else {}
        self.status_menu.set(rec.get("status", "New"))
        self.callback_entry.delete(0, "end")
        if rec.get("callback"):
            self.callback_entry.insert(0, rec["callback"])
        self.tracker_notes.delete("1.0", "end")
        self.tracker_notes.insert("1.0", rec.get("notes", ""))
        history = rec.get("history", [])
        self.history_lbl.configure(
            text=("History: " + "  >  ".join(f"{h['at'].replace('T', ' ')} {h['status']}" for h in history[-4:]))
            if history else ("Not called yet" if lead else ""))

    def _set_callback(self, days: int) -> None:
        when = (datetime.now() + timedelta(days=days)).replace(hour=10, minute=0)
        self.callback_entry.delete(0, "end")
        self.callback_entry.insert(0, when.strftime("%Y-%m-%d %H:%M"))
        self.status_menu.set("Callback")

    def _quick_status(self, status: str) -> None:
        self.status_menu.set(status)
        self.save_tracker()

    def save_tracker(self) -> None:
        if not self.current:
            self._set_status("Pick a lead first")
            return
        callback = self.callback_entry.get().strip()
        if not valid_callback(callback):
            messagebox.showwarning(APP_NAME, "Callback needs to look like 2026-10-14 or 2026-10-14 15:30.")
            return
        try:
            self.tracker.update(self.current, self.status_menu.get(),
                                self.tracker_notes.get("1.0", "end").strip(), callback)
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"Could not save the tracker:\n\n{exc}")
            return
        idx = self.leads.index(self.current)
        self.tree.item(str(idx), values=self._row_values(idx + 1, self.current),
                       tags=("done",) if self.tracker.is_done(self.current) else ())
        self._load_tracker_fields(self.current)
        self._set_status(f"{self.current.name}: {self.status_menu.get()}"
                         + (f" - callback {callback}" if callback else ""))

    # ------------------------------------------------------------ actions
    def _copy(self, box: ctk.CTkTextbox) -> None:
        text = box.get("1.0", "end").strip()
        if not text:
            return
        self.clipboard_clear()
        self.clipboard_append(text)
        self.update()
        self._set_status(f"Copied {len(text):,} characters to the clipboard")

    def copy_phone(self) -> None:
        if self.current and self.current.phone:
            self.clipboard_clear()
            self.clipboard_append(self.current.phone)
            self.update()
            self._set_status(f"Copied {self.current.phone}")

    def open_maps(self) -> None:
        self._open_field("maps_url")

    def _open_field(self, field: str) -> None:
        if not self.current:
            return
        url = getattr(self.current, field, "")
        if url:
            webbrowser.open(url)
        else:
            self._set_status(f"No {field.replace('_url', '')} link for {self.current.name}")

    def save_roi_page(self) -> None:
        if not self.current:
            self._set_status("Pick a lead first")
            return
        if not self.receptionist:
            self._set_status("Switch to AI Receptionist mode to make an ROI page")
            return
        folder = self._out_dir() / "ROI pages"
        safe = "".join(ch for ch in self.current.name if ch.isalnum() or ch in " -_").strip() or "office"
        path = folder / f"{safe} - missed call ROI.html"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            path.write_text(build_roi_page(self.current, self.sales), encoding="utf-8")
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"Could not write the file:\n\n{exc}")
            return
        self._set_status(f"ROI page saved to {path}")
        open_path(path)

    # ------------------------------------------------------------- exports
    def _out_dir(self) -> Path:
        stored = self.cfg.get("last_export_dir", "")
        if stored and Path(stored).is_dir():
            return Path(stored)
        return config.default_output_dir()

    def _guard(self) -> bool:
        if not self.leads:
            messagebox.showinfo(APP_NAME, "Run a search first.")
            return False
        return True

    def _statuses(self) -> dict[str, str]:
        return {lead.place_id: self.tracker.status(lead) for lead in self.leads}

    def export_everything(self) -> None:
        if not self._guard():
            return
        try:
            result = export_all(self.leads, self._out_dir(), self.last_label, self.mode,
                                self.sales, self._statuses())
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"Could not write the export:\n\n{exc}")
            return
        self.cfg["last_export_dir"] = str(self._out_dir())
        config.save(self.cfg)
        self._set_status(f"Exported {len(self.leads)} leads to {result['folder']}")
        open_path(result["folder"])

    def export_call_sheet(self) -> None:
        if not self._guard():
            return
        path = self._out_dir() / f"call-sheet-{len(self.leads)}-leads.html"
        try:
            export_html(self.leads, path, self.last_label, self.mode, self.sales, self._statuses())
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"Could not write the file:\n\n{exc}")
            return
        self._set_status(f"Call sheet saved to {path}")
        open_path(path)

    def export_csv_only(self) -> None:
        if not self._guard():
            return
        path = self._out_dir() / f"leads-{len(self.leads)}.csv"
        try:
            export_csv(self.leads, path, self._statuses())
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"Could not write the file:\n\n{exc}")
            return
        self._set_status(f"CSV saved to {path}")
        open_path(path.parent)

    # --------------------------------------------------------------- close
    def _on_close(self) -> None:
        self.stop_flag.set()
        try:
            self.cfg.update(self._collect())
            config.save(self.cfg)
        except Exception:
            pass
        self.destroy()


def run() -> None:
    LeadForgeApp().mainloop()
