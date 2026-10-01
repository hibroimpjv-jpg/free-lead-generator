"""A one-page, interactive ROI calculator to send an office after the call.

Self-contained HTML (no external files), personalised with the office name,
its Google hours gaps and your demo number. The owner can drag the sliders
to their own numbers - which is the point: they talk themselves into it.
"""

from __future__ import annotations

import html
import json
import re

from .models import Lead
from .receptionist import WORKDAYS_PER_MONTH, SalesSettings

_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Missed-call cost - __OFFICE__</title>
<style>
:root{--bg:#f6f7f9;--card:#fff;--ink:#16202b;--dim:#5b6675;--line:#e3e7ec;--accent:#12726b;
--accent-soft:#e6f2f0;--warn:#b5482a}
@media (prefers-color-scheme:dark){:root{--bg:#0f1318;--card:#171c23;--ink:#e8ecf1;--dim:#9aa5b3;
--line:#27303b;--accent:#3fb7a9;--accent-soft:#16302d;--warn:#f08a6b}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
font:16px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
.wrap{max-width:760px;margin:0 auto;padding:32px 16px 48px}
h1{font-size:26px;line-height:1.25;margin:0 0 6px}
.sub{color:var(--dim);font-size:14px;margin-bottom:24px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:22px;margin-bottom:16px}
.card h2{font-size:15px;text-transform:uppercase;letter-spacing:.06em;color:var(--dim);margin:0 0 14px}
.field{margin-bottom:16px}
.field label{display:flex;justify-content:space-between;gap:12px;font-size:15px;margin-bottom:6px}
.field output{font-weight:700;font-variant-numeric:tabular-nums}
input[type=range]{width:100%;accent-color:var(--accent)}
.big{font-size:40px;font-weight:800;color:var(--warn);font-variant-numeric:tabular-nums;line-height:1.1}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin-top:16px}
.stat{background:var(--accent-soft);border-radius:10px;padding:12px 14px}
.stat b{display:block;font-size:22px;font-variant-numeric:tabular-nums}
.stat span{font-size:13px;color:var(--dim)}
ul{margin:0;padding-left:20px}
li{margin:4px 0}
.cta{text-align:center}
.cta a{display:inline-block;margin-top:10px;background:var(--accent);color:#fff;text-decoration:none;
font-weight:700;padding:14px 22px;border-radius:10px;font-size:18px}
.fine{color:var(--dim);font-size:12.5px;margin-top:20px}
</style></head><body><div class="wrap">
<h1>What missed calls may be costing __OFFICE__</h1>
<div class="sub">__PREPARED__</div>

<div class="card">
<h2>Your numbers - drag to match your office</h2>
<div class="field"><label for="calls">Calls to the office per day <output id="callsOut"></output></label>
<input id="calls" type="range" min="5" max="150" step="1"></div>
<div class="field"><label for="missed">Calls that go unanswered <output id="missedOut"></output></label>
<input id="missed" type="range" min="1" max="60" step="1"></div>
<div class="field"><label for="np">Missed callers who were new patients and booked elsewhere <output id="npOut"></output></label>
<input id="np" type="range" min="1" max="50" step="1"></div>
<div class="field"><label for="value">Value of one new patient (first year) <output id="valueOut"></output></label>
<input id="value" type="range" min="200" max="5000" step="50"></div>
</div>

<div class="card">
<h2>Estimated revenue lost to missed calls</h2>
<div class="big" id="perMonth"></div><div style="color:var(--dim)">per month</div>
<div class="grid">
<div class="stat"><b id="perYear"></b><span>per year</span></div>
<div class="stat"><b id="missedMo"></b><span>missed calls a month</span></div>
<div class="stat"><b id="patients"></b><span>new patients lost a month</span></div>
<div class="stat"><b id="multiple"></b><span>return on __PRICE__/mo</span></div>
</div>
</div>

__HOURS__

<div class="card cta">
<h2>Hear it answer as your office</h2>
<div>An AI receptionist set up with __OFFICE__'s hours and services. It answers after hours,
at lunch, and when the front desk is busy - and books new patients instead of sending them to voicemail.</div>
__DEMO__
</div>

<div class="fine">These are estimates based on the assumptions above, not a guarantee. Adjust the
sliders to your office's real numbers.</div>
</div>
<script>
const S = __SETTINGS__;
const $ = id => document.getElementById(id);
const fmt = n => "$" + Math.round(n).toLocaleString();
$("calls").value = S.calls; $("missed").value = S.missed; $("np").value = S.np; $("value").value = S.value;
function calc(){
  const calls = +$("calls").value, missed = +$("missed").value, np = +$("np").value, value = +$("value").value;
  $("callsOut").textContent = calls; $("missedOut").textContent = missed + "%";
  $("npOut").textContent = np + "%"; $("valueOut").textContent = fmt(value);
  const missedMo = calls * S.workdays * missed / 100;
  const patients = missedMo * np / 100;
  const month = patients * value;
  $("perMonth").textContent = fmt(month);
  $("perYear").textContent = fmt(month * 12);
  $("missedMo").textContent = Math.round(missedMo);
  $("patients").textContent = patients.toFixed(1);
  $("multiple").textContent = S.price > 0 ? (month / S.price).toFixed(1) + "x" : "-";
}
document.querySelectorAll("input[type=range]").forEach(el => el.addEventListener("input", calc));
calc();
</script></body></html>"""


def build_roi_page(lead: Lead, s: SalesSettings) -> str:
    e = html.escape
    prepared = "Prepared for " + e(lead.name)
    if s.your_name or s.company:
        prepared += " by " + e(", ".join(x for x in (s.your_name, s.company) if x))

    gaps = [g for g in lead.hours_gaps if g not in ("Hours not listed on Google", "Open 24 hours")]
    hours = ""
    if gaps:
        items = "".join(f"<li>{e(g)}</li>" for g in gaps)
        hours = (
            '<div class="card"><h2>When your phones go unanswered</h2>'
            f"<div>From {e(lead.name)}'s Google listing:</div><ul>{items}</ul>"
            "<div style=\"margin-top:10px;color:var(--dim)\">Plenty of new patients search and call in the "
            "evening, at lunch, and on weekends.</div></div>"
        )

    if s.demo_number:
        tel = re.sub(r"[^0-9+]", "", s.demo_number)
        demo = f'<a href="tel:{e(tel)}">Call {e(s.demo_number)}</a>'
    else:
        demo = '<div style="margin-top:10px"><b>[YOUR DEMO NUMBER]</b></div>'

    settings = json.dumps({
        "calls": s.calls_per_day, "missed": s.missed_pct, "np": s.new_patient_pct,
        "value": s.patient_value, "price": s.monthly_price, "workdays": WORKDAYS_PER_MONTH,
    })
    price = f"${s.monthly_price:,.0f}"

    page = _PAGE
    for token, value in (
        ("__OFFICE__", e(lead.name)), ("__PREPARED__", prepared), ("__HOURS__", hours),
        ("__DEMO__", demo), ("__SETTINGS__", settings), ("__PRICE__", e(price)),
    ):
        page = page.replace(token, value)
    return page
