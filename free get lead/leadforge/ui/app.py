"""LeadForge desktop UI."""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import traceback
import webbrowser
from pathlib import Path
from tkinter import messagebox, ttk

import customtkinter as ctk

from .. import APP_NAME, __version__, config
from ..enrich import Enricher
from ..exporter import export_all, export_csv, export_html
from ..models import Lead
from ..places import PlacesClient, PlacesError
from ..promptgen import PROMPT_STYLES, build_pitch, build_prompt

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


class LeadForgeApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME} {__version__} - website leads from Google Maps")
        width = min(1340, self.winfo_screenwidth() - 80)
        height = min(860, self.winfo_screenheight() - 120)
        self.geometry(f"{width}x{height}")
        self.minsize(1060, 640)
        self.configure(fg_color=BG)

        self.cfg = config.load()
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

    # ------------------------------------------------------------- layout
    def _build_layout(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self._build_header()
        self._build_sidebar()
        self._build_main()
        self._build_statusbar()

    def _build_header(self) -> None:
        bar = ctk.CTkFrame(self, fg_color=CARD, corner_radius=0, height=58)
        bar.grid(row=0, column=0, columnspan=2, sticky="ew")
        bar.grid_propagate(False)

        ctk.CTkLabel(bar, text="LeadForge", font=("Segoe UI", 20, "bold"),
                     text_color=ACCENT).pack(side="left", padx=(20, 10), pady=12)
        ctk.CTkLabel(bar, text="high-rated local businesses with no website",
                     text_color=DIM, font=("Segoe UI", 13)).pack(side="left")

        ctk.CTkButton(bar, text="API key", width=96, height=32, fg_color=BG,
                      hover_color=LINE, border_width=1, border_color=LINE,
                      command=self.open_key_dialog).pack(side="right", padx=(6, 20), pady=12)
        self.key_dot = ctk.CTkLabel(bar, text="", font=("Segoe UI", 13))
        self.key_dot.pack(side="right", padx=4)

    def _build_sidebar(self) -> None:
        side = ctk.CTkScrollableFrame(self, fg_color=CARD, corner_radius=0, width=340)
        side.grid(row=1, column=0, sticky="nsw", rowspan=1)
        pad = {"padx": 18, "fill": "x"}

        def heading(text: str, top: int = 18) -> None:
            ctk.CTkLabel(side, text=text.upper(), text_color=DIM,
                         font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=18, pady=(top, 6))

        heading("What to look for", 12)
        self.type_box = ctk.CTkComboBox(side, values=BUSINESS_TYPES, height=36)
        self.type_box.pack(**pad)
        ctk.CTkLabel(side, text="Pick one or type anything", text_color=DIM,
                     font=("Segoe UI", 11)).pack(anchor="w", padx=18, pady=(3, 0))

        heading("Where")
        self.loc_entry = ctk.CTkEntry(side, height=36, placeholder_text="Austin, TX  /  M1 2AB  /  lat,lng")
        self.loc_entry.pack(**pad)

        self.radius_lbl = ctk.CTkLabel(side, text="Radius: 15 km", text_color=DIM, font=("Segoe UI", 12))
        self.radius_lbl.pack(anchor="w", padx=18, pady=(12, 0))
        self.radius = ctk.CTkSlider(side, from_=1, to=50, number_of_steps=49,
                                    command=lambda v: self.radius_lbl.configure(
                                        text=f"Radius: {int(float(v))} km  ({int(float(v) * 0.621)} mi)"))
        self.radius.pack(**pad)

        heading("Lead quality")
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

        heading("Filters")
        self.no_site = ctk.CTkCheckBox(side, text="Only businesses with NO website")
        self.no_site.pack(anchor="w", padx=18, pady=3)
        self.enrich = ctk.CTkCheckBox(side, text="Find email / Facebook / Instagram")
        self.enrich.pack(anchor="w", padx=18, pady=3)
        self.skip_closed = ctk.CTkCheckBox(side, text="Skip permanently closed")
        self.skip_closed.pack(anchor="w", padx=18, pady=3)

        heading("Website prompt")
        self.style_menu = ctk.CTkOptionMenu(side, values=list(PROMPT_STYLES), height=34,
                                            command=lambda _: self._refresh_prompt())
        self.style_menu.pack(**pad)
        ctk.CTkLabel(side, text="Extra instructions for the AI (optional)", text_color=DIM,
                     font=("Segoe UI", 11)).pack(anchor="w", padx=18, pady=(10, 4))
        self.notes = ctk.CTkTextbox(side, height=86, fg_color=BG, border_color=LINE,
                                    border_width=1, font=("Segoe UI", 12), wrap="word")
        self.notes.pack(**pad)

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
            ctk.CTkButton(top, text=text, width=112, height=28, fg_color=BG, hover_color=LINE,
                          border_width=1, border_color=LINE, font=("Segoe UI", 12),
                          command=cmd).pack(side="right", padx=4)

        self._style_tree()
        cols = ("n", "name", "rating", "reviews", "phone", "contact", "city", "score")
        self.tree = ttk.Treeview(wrap, columns=cols, show="headings", selectmode="browse", style="LF.Treeview")
        headings = {
            "n": ("#", 38), "name": ("Business", 240), "rating": ("Rating", 62),
            "reviews": ("Reviews", 80), "phone": ("Phone", 128), "contact": ("Contacts", 108),
            "city": ("City", 112), "score": ("Score", 58),
        }
        for key, (title, width) in headings.items():
            self.tree.heading(key, text=title, command=lambda k=key: self._sort_by(k))
            anchor = "w" if key in ("name", "phone", "city", "contact") else "center"
            self.tree.column(key, width=width, anchor=anchor, stretch=(key == "name"))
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
        for name in ("Overview", "Website prompt", "Call script", "Reviews"):
            self.tabs.add(name)

        self.overview = self._make_pane(self.tabs.tab("Overview"))
        self._overview_buttons(self.tabs.tab("Overview"))
        self.prompt_box = self._make_pane(self.tabs.tab("Website prompt"), mono=True)
        self._copy_bar(self.tabs.tab("Website prompt"), "Copy prompt", lambda: self.prompt_box)
        self.pitch_box = self._make_pane(self.tabs.tab("Call script"))
        self._copy_bar(self.tabs.tab("Call script"), "Copy script", lambda: self.pitch_box)
        self.reviews_box = self._make_pane(self.tabs.tab("Reviews"))

    def _make_pane(self, parent, mono: bool = False) -> ctk.CTkTextbox:
        parent.grid_rowconfigure(0, weight=1)
        parent.grid_columnconfigure(0, weight=1)
        box = ctk.CTkTextbox(parent, fg_color=BG, border_color=LINE, border_width=1, wrap="word",
                             font=("Consolas", 12) if mono else ("Segoe UI", 13))
        box.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
        box.configure(state="disabled")
        return box

    def _copy_bar(self, parent, label: str, getter) -> None:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.grid(row=1, column=0, sticky="ew", padx=6, pady=(0, 6))
        ctk.CTkButton(row, text=label, width=140, height=32, fg_color=ACCENT,
                      hover_color="#d8853f", text_color="#12141a", font=("Segoe UI", 13, "bold"),
                      command=lambda: self._copy(getter())).pack(side="left")
        ctk.CTkLabel(row, text="  paste straight into Claude, ChatGPT, v0, Lovable, Bolt...",
                     text_color=DIM, font=("Segoe UI", 11)).pack(side="left")

    def _overview_buttons(self, parent) -> None:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.grid(row=1, column=0, sticky="ew", padx=6, pady=(0, 6))
        for text, cmd in (
            ("Open in Google Maps", self.open_maps),
            ("Facebook", lambda: self._open_field("facebook")),
            ("Instagram", lambda: self._open_field("instagram")),
            ("Copy phone", self.copy_phone),
        ):
            ctk.CTkButton(row, text=text, height=30, width=150, fg_color=CARD, hover_color=LINE,
                          border_width=1, border_color=LINE, font=("Segoe UI", 12),
                          command=cmd).pack(side="left", padx=(0, 6))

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
        self.type_box.set(c["business_type"])
        self.loc_entry.insert(0, c["location"])
        self.radius.set(c["radius_km"])
        self.radius_lbl.configure(text=f"Radius: {int(c['radius_km'])} km  ({int(c['radius_km'] * 0.621)} mi)")
        self.rating.set(c["min_rating"])
        self.rating_lbl.configure(text=f"Minimum rating: {c['min_rating']:.1f}")
        self.reviews.set(c["min_reviews"])
        self.reviews_lbl.configure(text=f"Minimum reviews: {int(c['min_reviews'])}")
        self.max_leads.set(c["max_leads"])
        self.leads_lbl.configure(text=f"How many leads: {int(c['max_leads'])}")
        for widget, key in ((self.no_site, "only_without_website"),
                            (self.enrich, "enrich_socials"),
                            (self.skip_closed, "skip_closed")):
            widget.select() if c[key] else widget.deselect()
        self.style_menu.set(c["prompt_style"])
        self.notes.insert("1.0", c["extra_notes"])
        self._update_key_dot()

    def _collect(self) -> dict:
        return {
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
        self._set_pane(self.overview, "")
        self._set_pane(self.prompt_box, "")
        self._set_pane(self.pitch_box, "")
        self._set_pane(self.reviews_box, "")
        self.count_lbl.configure(text="Searching...")

        self.stop_flag.clear()
        self.search_btn.configure(state="disabled", text="Searching...")
        self.stop_btn.configure(state="normal")
        self.last_label = f"{cfg['business_type']} - {cfg['location']}"

        self.worker = threading.Thread(target=self._run_search, args=(cfg,), daemon=True)
        self.worker.start()

    def stop_search(self) -> None:
        self.stop_flag.set()
        self._set_status("Stopping...")

    def _run_search(self, cfg: dict) -> None:
        def progress(msg: str, frac: float) -> None:
            self.queue.put(("progress", msg, frac))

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
                progress=lambda m, f: progress(m, f * 0.7),
                should_stop=self.stop_flag.is_set,
            )

            if leads and cfg["enrich_socials"] and not self.stop_flag.is_set():
                Enricher().enrich_all(
                    leads,
                    workers=3,
                    progress=lambda m, f: progress(m, 0.7 + f * 0.25),
                    should_stop=self.stop_flag.is_set,
                )

            progress("Writing website prompts...", 0.97)
            for lead in leads:
                lead.prompt = build_prompt(lead, cfg["prompt_style"], cfg["extra_notes"])

            self.queue.put(("done", leads, client.requests_made))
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
                    self._finish(msg[1], msg[2])
                elif kind == "error":
                    self._fail(msg[1])
        except queue.Empty:
            pass
        self.after(120, self._pump)

    def _finish(self, leads: list[Lead], calls: int) -> None:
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
        self._set_status(
            f"{len(leads)} leads - {len(leads) - no_phone} with a phone number, "
            f"{sum(1 for x in leads if x.email)} with an email, "
            f"{sum(1 for x in leads if x.facebook or x.instagram)} with socials. {calls} API calls used."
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
    def _fill_tree(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for i, lead in enumerate(self.leads, 1):
            self.tree.insert(
                "", "end", iid=str(i - 1),
                values=(i, lead.name, f"{lead.rating:.1f}", lead.review_count,
                        lead.phone or "-", lead.socials or "-", lead.city or "-", f"{lead.score:.2f}"),
            )

    def _sort_by(self, key: str) -> None:
        if not self.leads:
            return
        reverse = not self.sort_state.get(key, False)
        self.sort_state[key] = reverse
        getters = {
            "n": lambda x: 0, "name": lambda x: x.name.lower(), "rating": lambda x: x.rating,
            "reviews": lambda x: x.review_count, "phone": lambda x: x.phone or "zzz",
            "contact": lambda x: x.socials or "zzz", "city": lambda x: x.city.lower(),
            "score": lambda x: x.score,
        }
        self.leads.sort(key=getters.get(key, lambda x: x.name), reverse=reverse)
        self._fill_tree()

    def _on_select(self, _event=None) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        if 0 <= idx < len(self.leads):
            self.current = self.leads[idx]
            self._show(self.current)

    def _show(self, lead: Lead) -> None:
        lines = [
            lead.name,
            "=" * max(len(lead.name), 12),
            "",
            f"{lead.category}" + (f"   {lead.price_level}" if lead.price_level else ""),
            f"{lead.rating} stars   -   {lead.review_count} Google reviews   -   lead score {lead.score:.2f}",
            "",
            f"Phone      {lead.phone or 'not found'}" + ("   (found on the web, verify it)" if lead.phone_source == "web" else ""),
            f"Address    {lead.address}",
        ]
        if lead.email:
            lines.append(f"Email      {lead.email}")
        for label, value in (("Facebook", lead.facebook), ("Instagram", lead.instagram),
                             ("TikTok", lead.tiktok), ("Yelp", lead.yelp)):
            if value:
                lines.append(f"{label:<10} {value}")
        lines.append(f"Maps       {lead.maps_url}")

        if lead.hours:
            lines += ["", "Hours"] + [f"  {h}" for h in lead.hours]
        if lead.attributes:
            lines += ["", "Features", "  " + ", ".join(lead.attributes)]
        if lead.vibe:
            lines += ["", "Read of the place", f"  {lead.vibe}"]
        if lead.menu_items:
            lines += ["", "What reviewers keep naming", "  " + ", ".join(lead.menu_items)]
        if lead.summary:
            lines += ["", "Google blurb", f"  {lead.summary}"]

        self._set_pane(self.overview, "\n".join(lines))
        self._set_pane(self.prompt_box, lead.prompt)
        self._set_pane(self.pitch_box, build_pitch(lead))

        if lead.reviews:
            chunks = []
            for r in lead.reviews:
                chunks.append(f"{'*' * int(round(r.rating))}  {r.rating}   {r.author}   {r.relative_time}\n{r.text}\n")
            self._set_pane(self.reviews_box, "\n".join(chunks))
        else:
            self._set_pane(self.reviews_box, "No review text came back for this business.")

    def _refresh_prompt(self) -> None:
        if not self.current:
            return
        style = self.style_menu.get()
        notes = self.notes.get("1.0", "end").strip()
        for lead in self.leads:
            lead.prompt = build_prompt(lead, style, notes)
        self._set_pane(self.prompt_box, self.current.prompt)
        self._set_status(f"Prompts rebuilt as '{style}'")

    def _set_pane(self, box: ctk.CTkTextbox, text: str) -> None:
        box.configure(state="normal")
        box.delete("1.0", "end")
        box.insert("1.0", text)
        box.configure(state="disabled")

    def _set_status(self, text: str) -> None:
        self.status.configure(text=text)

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

    def export_everything(self) -> None:
        if not self._guard():
            return
        try:
            result = export_all(self.leads, self._out_dir(), self.last_label)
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
            export_html(self.leads, path, self.last_label)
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
            export_csv(self.leads, path)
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
