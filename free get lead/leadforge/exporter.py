"""Get leads out of the app: CSV, JSON, per-lead prompt files, HTML call sheet.

In AI receptionist mode the call sheet, prompts and extras switch over to the
receptionist pitch, and every lead also gets a personalised ROI page.
"""

from __future__ import annotations

import csv
import html
import json
import re
from datetime import datetime
from pathlib import Path

from .config import MODE_RECEPTIONIST
from .models import Lead
from .promptgen import build_pitch
from .receptionist import SalesSettings, build_receptionist_pitch
from .roipage import build_roi_page

CSV_COLUMNS = [
    "Name", "Category", "Rating", "Reviews", "Lead Score", "Phone", "Phone Source",
    "Email", "Address", "City", "Website", "Facebook", "Instagram", "TikTok", "Yelp",
    "Google Maps", "Price", "Status", "Hours", "Attributes", "Vibe", "Popular Items",
    "Highlights", "Notes", "Owner / Doctor", "Owner Source", "Opportunity", "Phone Complaints",
    "After-hours Gaps", "Closed Hours / Week", "Tracker Status", "AI Website Prompt",
    "AI Receptionist Prompt",
]


def _safe(name: str, limit: int = 60) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*]', "", name).strip().rstrip(".")
    cleaned = re.sub(r"\s+", " ", cleaned)
    return (cleaned[:limit] or "lead").strip()


def _stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d_%H%M")


def export_csv(leads: list[Lead], path: Path, statuses: dict[str, str] | None = None) -> Path:
    path = Path(path)
    statuses = statuses or {}
    with path.open("w", newline="", encoding="utf-8-sig") as fh:  # BOM so Excel reads UTF-8
        writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for lead in leads:
            row = lead.flat_dict()
            row["Tracker Status"] = statuses.get(lead.place_id, "")
            writer.writerow(row)
    return path


def export_json(leads: list[Lead], path: Path) -> Path:
    path = Path(path)
    payload = {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "count": len(leads),
        "leads": [lead.as_dict() for lead in leads],
    }
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def export_prompts(leads: list[Lead], folder: Path, attr: str = "prompt") -> Path:
    """One .txt per lead, ready to paste straight into an AI builder / voice agent."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for i, lead in enumerate(leads, 1):
        name = f"{i:02d} - {_safe(lead.name)}.txt"
        (folder / name).write_text(getattr(lead, attr), encoding="utf-8")
    return folder


def roi_filename(index: int, lead: Lead) -> str:
    return f"{index:02d} - {_safe(lead.name)}.html"


def export_roi_pages(leads: list[Lead], folder: Path, settings: SalesSettings) -> dict[str, str]:
    """One ROI calculator page per lead. Returns place_id -> path relative to the export root."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    links: dict[str, str] = {}
    for i, lead in enumerate(leads, 1):
        name = roi_filename(i, lead)
        (folder / name).write_text(build_roi_page(lead, settings), encoding="utf-8")
        links[lead.place_id] = f"{folder.name}/{name}"
    return links


# --------------------------------------------------------------- call sheet
_CSS = """
:root{--bg:#0f1115;--card:#171a21;--line:#252a34;--txt:#e8eaed;--dim:#9aa3b0;
--accent:#f2994a;--good:#5cc98b;--chip:#20242d}
*{box-sizing:border-box}
body{margin:0;padding:32px 20px;background:var(--bg);color:var(--txt);
font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
.wrap{max-width:1080px;margin:0 auto}
h1{font-size:26px;margin:0 0 4px}
.sub{color:var(--dim);margin-bottom:28px;font-size:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;
padding:20px 22px;margin-bottom:18px}
.top{display:flex;justify-content:space-between;gap:16px;flex-wrap:wrap;align-items:flex-start}
.name{font-size:19px;font-weight:650;margin:0}
.cat{color:var(--dim);font-size:13px;margin-top:2px}
.rating{white-space:nowrap;font-weight:650;color:var(--accent);font-size:17px}
.rating small{display:block;color:var(--dim);font-weight:400;font-size:12px;text-align:right}
.rows{margin:14px 0 0;display:grid;grid-template-columns:110px 1fr;gap:6px 14px;font-size:14px}
.k{color:var(--dim)}
.v a{color:#6fb2ff;text-decoration:none;word-break:break-all}
.v a:hover{text-decoration:underline}
.tel{color:var(--good);font-weight:650;font-size:16px;text-decoration:none}
.chips{margin-top:12px;display:flex;flex-wrap:wrap;gap:6px}
.chip{background:var(--chip);border:1px solid var(--line);border-radius:99px;
padding:3px 10px;font-size:12px;color:var(--dim)}
details{margin-top:14px;border-top:1px solid var(--line);padding-top:12px}
summary{cursor:pointer;color:var(--accent);font-size:14px;font-weight:600;
list-style:none;user-select:none}
summary::-webkit-details-marker{display:none}
summary::before{content:"> ";font-family:monospace}
details[open] summary::before{content:"v "}
pre{background:#0b0d11;border:1px solid var(--line);border-radius:8px;padding:14px;
overflow-x:auto;white-space:pre-wrap;word-wrap:break-word;font-size:12.5px;
line-height:1.5;color:#cfd4dc;max-height:460px}
button.copy{margin-top:10px;background:var(--accent);color:#12141a;border:0;
border-radius:7px;padding:8px 16px;font-weight:650;cursor:pointer;font-size:13px}
button.copy:hover{filter:brightness(1.08)}
.quote{border-left:3px solid var(--line);padding:2px 0 2px 12px;margin:8px 0;
color:var(--dim);font-size:13.5px;font-style:italic}
.none{color:#6a7280}
.opp{white-space:nowrap;font-weight:700;font-size:17px;text-align:right}
.opp small{display:block;color:var(--dim);font-weight:400;font-size:12px}
.hot{color:#ff7a59}.warm{color:var(--accent)}.cool{color:var(--dim)}
.status{background:#1d2b3a;border-color:#2c4057;color:#9cc7ff}
.pain{border-left:3px solid #ff7a59;padding:2px 0 2px 12px;margin:8px 0;font-size:13.5px}
.ask{color:var(--good);font-weight:650}
@media print{body{background:#fff;color:#000}.card{border-color:#ccc;background:#fff}
pre,details{display:none}}
"""

_JS = """
function copyPrompt(id, btn){
  const el = document.getElementById(id);
  navigator.clipboard.writeText(el.textContent).then(function(){
    const old = btn.textContent;
    btn.textContent = 'Copied!';
    setTimeout(function(){ btn.textContent = old; }, 1400);
  });
}
"""


def _link(url: str, label: str = "") -> str:
    if not url:
        return '<span class="none">-</span>'
    return f'<a href="{html.escape(url)}" target="_blank" rel="noopener">{html.escape(label or url)}</a>'


def _card(
    lead: Lead,
    index: int,
    mode: str = "",
    settings: SalesSettings | None = None,
    status: str = "",
    roi_link: str = "",
) -> str:
    e = html.escape
    receptionist = mode == MODE_RECEPTIONIST
    rows = []
    if receptionist:
        rows.append(("Ask for", f'<span class="ask">{e(lead.owner_name)}</span>'
                     + (f' <span class="chip">from {e(lead.owner_source)} - verify</span>'
                        if lead.owner_source in ("web", "reviews") else "")
                     if lead.owner_name else '<span class="none">owner not found - ask who owns the practice</span>'))
    rows += [
        ("Phone", f'<a class="tel" href="tel:{e(re.sub(r"[^0-9+]", "", lead.phone))}">{e(lead.phone)}</a>'
                  + (' <span class="chip">found on web</span>' if lead.phone_source == "web" else "")
         if lead.phone else '<span class="none">no number found</span>'),
        ("Address", e(lead.address) or '<span class="none">-</span>'),
        ("Maps", _link(lead.maps_url, "Open in Google Maps")),
    ]
    if lead.email:
        rows.append(("Email", f'<a href="mailto:{e(lead.email)}">{e(lead.email)}</a>'))
    if lead.facebook:
        rows.append(("Facebook", _link(lead.facebook)))
    if lead.instagram:
        rows.append(("Instagram", _link(lead.instagram)))
    if lead.tiktok:
        rows.append(("TikTok", _link(lead.tiktok)))
    if lead.yelp:
        rows.append(("Yelp", _link(lead.yelp)))
    if lead.website:
        rows.append(("Website", _link(lead.website)))
    if lead.hours:
        rows.append(("Hours", "<br>".join(e(h) for h in lead.hours)))
    if receptionist and lead.hours_gaps:
        rows.append(("Phone gaps", "<br>".join(e(g) for g in lead.hours_gaps)))
    if roi_link:
        rows.append(("ROI page", f'<a href="{e(roi_link)}" target="_blank">Open the ROI calculator for this office</a>'))
    if lead.vibe and not receptionist:
        rows.append(("Vibe", e(lead.vibe)))
    if lead.menu_items:
        rows.append(("They're known for", e(", ".join(lead.menu_items))))
    if lead.notes:
        rows.append(("Notes", e(lead.notes)))

    row_html = "".join(f'<div class="k">{k}</div><div class="v">{v}</div>' for k, v in rows)
    chip_list = [f'<span class="chip status">{e(status)}</span>'] if status and status != "New" else []
    chip_list += [f'<span class="chip">{e(a)}</span>' for a in lead.attributes]
    chips = "".join(chip_list)

    if receptionist:
        quotes = "".join(f'<div class="pain">{e(p)}</div>' for p in lead.phone_pain + lead.web_pain)
        heat = "hot" if lead.opportunity >= 60 else "warm" if lead.opportunity >= 35 else "cool"
        badge = (f'<div class="opp {heat}">{lead.opportunity}/100<small>opportunity &middot; '
                 f'{lead.rating} &#9733; {lead.review_count} reviews</small></div>')
        pitch = build_receptionist_pitch(lead, settings or SalesSettings())
        prompt, prompt_label = lead.receptionist_prompt, "AI receptionist prompt"
    else:
        quotes = "".join(f'<div class="quote">"{e(h)}"</div>' for h in lead.highlights[:3])
        badge = f'<div class="rating">{lead.rating} &#9733;<small>{lead.review_count} reviews</small></div>'
        pitch = build_pitch(lead)
        prompt, prompt_label = lead.prompt, "AI website prompt"

    return f"""
<div class="card">
  <div class="top">
    <div>
      <p class="name">{index}. {e(lead.name)}</p>
      <div class="cat">{e(lead.category)}{" &middot; " + e(lead.price_level) if lead.price_level else ""}</div>
    </div>
    {badge}
  </div>
  <div class="rows">{row_html}</div>
  {f'<div class="chips">{chips}</div>' if chips else ""}
  {quotes}
  <details>
    <summary>Cold call script</summary>
    <pre id="pitch{index}">{e(pitch)}</pre>
    <button class="copy" onclick="copyPrompt('pitch{index}', this)">Copy script</button>
  </details>
  <details>
    <summary>{prompt_label}</summary>
    <pre id="prompt{index}">{e(prompt)}</pre>
    <button class="copy" onclick="copyPrompt('prompt{index}', this)">Copy prompt</button>
  </details>
</div>"""


def export_html(
    leads: list[Lead],
    path: Path,
    search_label: str = "",
    mode: str = "",
    settings: SalesSettings | None = None,
    statuses: dict[str, str] | None = None,
    roi_links: dict[str, str] | None = None,
) -> Path:
    path = Path(path)
    statuses, roi_links = statuses or {}, roi_links or {}
    cards = "".join(
        _card(lead, i, mode, settings, statuses.get(lead.place_id, ""), roi_links.get(lead.place_id, ""))
        for i, lead in enumerate(leads, 1)
    )
    with_phone = sum(1 for x in leads if x.phone)
    with_social = sum(1 for x in leads if x.facebook or x.instagram)
    with_email = sum(1 for x in leads if x.email)
    if mode == MODE_RECEPTIONIST:
        with_owner = sum(1 for x in leads if x.owner_name)
        with_pain = sum(1 for x in leads if x.phone_pain or x.web_pain)
        summary = (f"{len(leads)} offices ranked by AI receptionist opportunity &middot; {with_phone} with a "
                   f"phone number &middot; {with_owner} with an owner name &middot; {with_pain} with phone "
                   "complaints in reviews")
    else:
        summary = (f"{len(leads)} businesses with no website &middot; {with_phone} with a phone number "
                   f"&middot; {with_social} with socials &middot; {with_email} with an email")

    doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>LeadForge call sheet - {html.escape(search_label or 'leads')}</title>
<style>{_CSS}</style></head><body><div class="wrap">
<h1>Call sheet - {html.escape(search_label or 'Leads')}</h1>
<div class="sub">{summary}
&middot; generated {datetime.now().strftime('%d %b %Y, %H:%M')}</div>
{cards}
</div><script>{_JS}</script></body></html>"""
    path.write_text(doc, encoding="utf-8")
    return path


def export_all(
    leads: list[Lead],
    folder: Path,
    label: str = "",
    mode: str = "",
    settings: SalesSettings | None = None,
    statuses: dict[str, str] | None = None,
) -> dict[str, Path]:
    """Write every format into a timestamped folder."""
    folder = Path(folder)
    slug = _safe(label, 40).replace(" ", "-").lower() or "leads"
    out = folder / f"{slug}_{_stamp()}"
    out.mkdir(parents=True, exist_ok=True)

    if mode == MODE_RECEPTIONIST:
        settings = settings or SalesSettings()
        roi_links = export_roi_pages(leads, out / "roi-pages", settings)
        prompts = export_prompts(leads, out / "receptionist-prompts", "receptionist_prompt")
    else:
        roi_links = {}
        prompts = export_prompts(leads, out / "website-prompts")

    return {
        "csv": export_csv(leads, out / "leads.csv", statuses),
        "json": export_json(leads, out / "leads.json"),
        "html": export_html(leads, out / "call-sheet.html", label, mode, settings, statuses, roi_links),
        "prompts": prompts,
        "folder": out,
    }
