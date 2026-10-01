"""AI receptionist mode: find offices that lose calls, and pitch them a fix.

Website mode hunts for businesses with no website. This mode hunts for
offices (dentists first) whose phones are the problem - and almost all of
those DO have a website, so the website filter is off here.

Everything is built from what Google already gives us:
  - reviews that complain about the phone ("nobody answers", "voicemail")
  - opening hours, which tell us how many hours a week calls go nowhere
  - doctor names reviewers mention, so the caller can ask for the owner
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from .models import Lead
from .promptgen import mine_highlights, mine_items, mine_staff, pick_profile

DAY_NAMES = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
WORKDAYS_PER_MONTH = 21


# ------------------------------------------------------------ settings
@dataclass
class SalesSettings:
    """The seller's own details + the ROI assumptions, from config."""

    your_name: str = ""
    company: str = ""
    demo_number: str = ""
    monthly_price: float = 297.0
    patient_value: float = 800.0
    calls_per_day: int = 25
    missed_pct: float = 15.0
    new_patient_pct: float = 10.0

    @classmethod
    def from_config(cls, cfg: dict[str, Any]) -> SalesSettings:
        def num(key: str, default: float) -> float:
            try:
                return float(cfg.get(key, default))
            except (TypeError, ValueError):
                return default

        return cls(
            your_name=str(cfg.get("your_name", "") or "").strip(),
            company=str(cfg.get("company", "") or "").strip(),
            demo_number=str(cfg.get("demo_number", "") or "").strip(),
            monthly_price=num("monthly_price", cls.monthly_price),
            patient_value=num("patient_value", cls.patient_value),
            calls_per_day=int(num("calls_per_day", cls.calls_per_day)),
            missed_pct=num("missed_pct", cls.missed_pct),
            new_patient_pct=num("new_patient_pct", cls.new_patient_pct),
        )

    @property
    def name(self) -> str:
        return self.your_name or "[YOUR NAME]"

    @property
    def demo(self) -> str:
        return self.demo_number or "[YOUR DEMO NUMBER]"


# --------------------------------------------------------------- ROI
@dataclass
class Roi:
    missed_per_month: float
    patients_lost_per_month: float
    revenue_lost_per_month: float
    revenue_lost_per_year: float
    multiple: float  # lost revenue / receptionist price


def roi_estimate(s: SalesSettings) -> Roi:
    missed = s.calls_per_day * WORKDAYS_PER_MONTH * s.missed_pct / 100
    patients = missed * s.new_patient_pct / 100
    monthly = patients * s.patient_value
    multiple = monthly / s.monthly_price if s.monthly_price > 0 else 0.0
    return Roi(missed, patients, monthly, monthly * 12, multiple)


def money(value: float) -> str:
    return f"${value:,.0f}"


# ------------------------------------------------------- phone pain mining
# Ordered best opener first: "nobody answers" is the pitch; "rude front desk"
# is real pain too, but quoting it to the owner insults their staff.
PAIN_PATTERNS = [
    re.compile(p, re.I)
    for p in (
        r"\b(never|nobody|no one|no-one|didn'?t|did not|doesn'?t|does not|won'?t|don'?t|do not|"
        r"wouldn'?t|rarely|barely)\s+(ever\s+)?(answers?|answered|pick(s|ed)?\s+up|"
        r"return(s|ed)?\s+(my\s+|the\s+|our\s+)?(phone\s+)?calls?|call(s|ed)?\s+(me\s+|us\s+)?back)",
        r"\bvoice\s?-?mails?\b",
        r"\b(can'?t|cannot|couldn'?t|could not|unable to|impossible to|hard to|difficult to|"
        r"tough to|never able to)\s+(get through|reach|get a ?hold|get anyone|get someone|"
        r"talk to (anyone|someone|a person)|get an appointment|book|schedule)",
        r"\bbusy signal\b",
        r"\bleft (several|multiple|many|a few|two|three|four|\d+) (messages|voicemails)",
        r"\b(phone|line)\s+(just\s+)?(rang|rings|kept ringing)",
        r"\bno (call ?back|callback|response|reply)\b",
        r"\bcalled (several|multiple|many|\d+|two|three|four|a few|numerous) times\b",
        r"\bnever (heard|got) back\b",
        r"\b(on|put on|placed on)\s+hold\b",
        r"\bweeks? (to|before) (get|getting) (an )?appointment",
        r"\bhung up on (me|us)\b",
        r"\b(rude|unprofessional|unhelpful|dismissive|short)\s+(front desk|receptionist|"
        r"office staff|front office|person on the phone)",
        r"\b(front desk|receptionist|front office)\b[^.!?]{0,60}\b(rude|unhelpful|unprofessional|"
        r"dismissive|never|didn'?t)\b",
    )
]
SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


def _pain_sentences(text: str) -> list[tuple[int, str]]:
    """(priority, sentence) for each sentence that matches - lower priority = better opener."""
    out = []
    for sentence in SENTENCE_RE.split(text):
        s = " ".join(sentence.split())
        if len(s) < 12:
            continue
        hits = [i for i, p in enumerate(PAIN_PATTERNS) if p.search(s)]
        if hits:
            out.append((min(hits), s if len(s) <= 220 else s[:217] + "..."))
    return out


def pain_text(entry: str) -> str:
    """The bare quote out of a '"..."  (source)' pain entry."""
    end = entry.rfind('"  (')
    return entry[1:end] if entry.startswith('"') and end > 0 else entry


def mine_phone_pain(lead: Lead, limit: int = 6) -> list[str]:
    """Review sentences that complain about phones, booking or the front desk."""
    hits: list[tuple[int, float, str]] = []
    seen: set[str] = set()
    for review in lead.reviews:
        for priority, s in _pain_sentences(review.text):
            key = s.lower()[:50]
            if key in seen:
                continue
            seen.add(key)
            stars = f"{review.rating:g}-star" if review.rating else "a"
            hits.append((priority, review.rating, f'"{s}"  ({stars} review, {review.author or "a patient"})'))
    # best opener first, worst review first within the same kind of complaint
    hits.sort(key=lambda h: (h[0], h[1]))
    return [h[2] for h in hits[:limit]]


def mine_web_pain(text: str, limit: int = 3) -> list[str]:
    """Same idea, run over search-result snippets. Lower confidence."""
    found: list[str] = []
    seen: set[str] = set()
    for _priority, s in sorted(_pain_sentences(text)):
        key = s.lower()[:50]
        if key in seen or len(s) > 220:
            continue
        seen.add(key)
        found.append(f'"{s}"  (web search snippet - verify before quoting)')
        if len(found) >= limit:
            break
    return found


# ------------------------------------------------------------- hours gaps
def _fmt_time(minutes: int) -> str:
    h, m = divmod(minutes % 1440, 60)
    suffix = "AM" if h < 12 else "PM"
    h12 = h % 12 or 12
    return f"{h12}:{m:02d} {suffix}" if m else f"{h12} {suffix}"


def _join_days(days: list[int]) -> str:
    names = [DAY_NAMES[d] for d in days]
    if len(names) <= 2:
        return " & ".join(names)
    return ", ".join(names[:-1]) + " & " + names[-1]


def analyse_hours(lead: Lead) -> tuple[list[str], int]:
    """(gap descriptions, hours per week the office is closed)."""
    periods = lead.hours_periods
    if not periods:
        if not lead.hours:
            return ["Hours not listed on Google"], 0
        closed = [h.split(":")[0] for h in lead.hours if "closed" in h.lower()]
        gaps = [f"Closed {' & '.join(closed)}"] if closed else []
        return gaps, 0

    # 24/7: a single period that opens and never closes
    if len(periods) == 1 and not periods[0].get("close"):
        return ["Open 24 hours"], 0

    by_day: dict[int, list[tuple[int, int]]] = {d: [] for d in range(7)}
    open_minutes = 0
    for period in periods:
        o, c = period.get("open") or {}, period.get("close") or {}
        if not o or not c:
            continue
        day = int(o.get("day", 0))
        start = int(o.get("hour", 0)) * 60 + int(o.get("minute", 0))
        end = int(c.get("hour", 0)) * 60 + int(c.get("minute", 0))
        span = (int(c.get("day", day)) - day) % 7 * 1440 + end - start
        if span <= 0:
            span += 7 * 1440
        open_minutes += span
        by_day[day].append((start, start + span))

    gaps: list[str] = []
    week = (1, 2, 3, 4, 5, 6, 0)  # Monday-first reads naturally: "Saturday & Sunday"
    closed_days = [d for d in week if not by_day[d]]
    if closed_days:
        gaps.append(f"Closed {_join_days(closed_days)}")

    lunch_days = [d for d in week if len(by_day[d]) >= 2]
    if lunch_days:
        gaps.append(f"Closes midday on {_join_days(lunch_days)} - lunch calls go nowhere")

    early = []
    for d in range(1, 6):  # weekdays
        if by_day[d]:
            last = max(end for _, end in by_day[d])
            if last < 17 * 60:
                early.append(f"{DAY_NAMES[d]} at {_fmt_time(last)}")
    if early:
        gaps.append("Closes early " + ", ".join(early))

    closes = [end for d in range(7) for _, end in by_day[d]]
    if closes and max(closes) <= 18 * 60:
        gaps.append(f"No evening hours - last close {_fmt_time(max(closes))}")

    closed_hours = max(0, 168 - round(open_minutes / 60))
    gaps.append(f"Closed {closed_hours} of 168 hours a week")
    return gaps, closed_hours


# -------------------------------------------------------------- owner name
DR_RE = re.compile(r"\bDr\.?\s+([A-Z][a-zA-Z'\-]{1,20})")
CREDENTIAL_RE = re.compile(
    r"\b(?:Dr\.?\s+)?([A-Z][a-zA-Z'\-]+(?:\s+[A-Z]\.?)?\s+[A-Z][a-zA-Z'\-]+),?\s+(?:DDS|DMD|D\.D\.S\.|D\.M\.D\.)\b"
)
DR_FULL_RE = re.compile(r"\bDr\.?\s+([A-Z][a-zA-Z'\-]+\s+[A-Z][a-zA-Z'\-]+)")
NOT_NAMES = {
    "office", "visit", "the", "my", "was", "is", "and", "appointment", "who", "he", "she",
    "they", "and", "so", "very", "always", "was", "has", "had", "really", "thank",
    "thanks", "great", "best", "amazing", "patient", "dentist", "dental", "teeth",
    "smile", "smiles", "center", "centre", "care", "family", "clinic", "group", "studio",
    "associates", "orthodontics", "dentistry", "cosmetic", "implant", "implants", "pediatric",
    "kids", "north", "south", "east", "west", "downtown", "city", "oral", "surgery", "health",
    "wellness", "modern", "bright", "gentle", "premier", "advanced", "complete", "total", "comfort",
}


def _name_ok(name: str) -> bool:
    return all(part.lower().strip(".") not in NOT_NAMES for part in name.split())


def owner_from_name(lead: Lead) -> str:
    """'Jane Smith, DDS' or 'Dr. Smith Family Dental' style business names."""
    match = CREDENTIAL_RE.search(lead.name)
    if match and _name_ok(match.group(1)):
        return f"Dr. {match.group(1)}"
    match = DR_FULL_RE.search(lead.name) or DR_RE.search(lead.name)
    if match and _name_ok(match.group(1)):
        return f"Dr. {match.group(1)}"
    return ""


def owner_from_reviews(lead: Lead) -> str:
    counts: Counter[str] = Counter()
    for review in lead.reviews:
        for match in DR_RE.finditer(review.text):
            name = match.group(1)
            if _name_ok(name):
                counts[name] += 1
    if not counts:
        return ""
    return f"Dr. {counts.most_common(1)[0][0]}"


def owner_from_text(text: str) -> str:
    """Most-mentioned 'Dr. First Last' / 'First Last, DDS' in search results."""
    counts: Counter[str] = Counter()
    for pattern in (CREDENTIAL_RE, DR_FULL_RE):
        for match in pattern.finditer(text):
            name = " ".join(match.group(1).split())
            if _name_ok(name):
                counts[name] += 1
    if not counts:
        return ""
    return f"Dr. {counts.most_common(1)[0][0]}"


def find_owner(lead: Lead) -> None:
    """Fill owner_name from the business name, then the reviews."""
    if lead.owner_name:
        return
    for source, finder in (("business name", owner_from_name), ("reviews", owner_from_reviews)):
        name = finder(lead)
        if name:
            lead.owner_name, lead.owner_source = name, source
            return


# ---------------------------------------------------------------- scoring
def opportunity_score(lead: Lead) -> int:
    """0-100: how likely this office is losing calls, and how reachable it is."""
    volume = min(30.0, 30.0 * math.log10(max(lead.review_count, 1) + 1) / math.log10(401))
    pain = min(40.0, 15.0 * len(lead.phone_pain) + 6.0 * len(lead.web_pain))

    hours = 0.0
    gaps = " ".join(lead.hours_gaps).lower()
    if "saturday" in gaps or "sunday" in gaps:
        hours += 6
    if "midday" in gaps:
        hours += 5
    if "closes early" in gaps:
        hours += 4
    if "no evening" in gaps:
        hours += 5

    reach = (5.0 if lead.phone else 0.0) + (5.0 if lead.owner_name else 0.0)
    return int(round(min(100.0, volume + pain + min(hours, 20.0) + reach)))


def analyse(lead: Lead) -> None:
    """Run every receptionist-mode read on one lead (no network)."""
    lead.phone_pain = mine_phone_pain(lead)
    lead.hours_gaps, lead.closed_hours_week = analyse_hours(lead)
    find_owner(lead)
    lead.opportunity = opportunity_score(lead)


# ------------------------------------------------------- receptionist prompt
def _bullet(items: list[str], empty: str) -> str:
    return "\n".join(f"  - {i}" for i in items) if items else f"  - {empty}"


def build_receptionist_prompt(lead: Lead) -> str:
    """System prompt for a voice agent (Vapi, Retell, Bland, Synthflow...)."""
    profile = pick_profile(lead.category, lead.name)
    services = mine_items(lead, profile)
    staff = mine_staff(lead)
    highlights = mine_highlights(lead, limit=4)
    doctor = lead.owner_name or "[DOCTOR NAME]"
    office = lead.name
    hours = "\n".join(f"  {h}" for h in lead.hours) if lead.hours else "  [ADD OFFICE HOURS]"

    team = [doctor] + [s for s in staff if s not in doctor]
    return "\n".join([
        f"You are the friendly front-desk receptionist for {office}, a {lead.category.lower() or 'dental office'} "
        f"at {lead.address}. You answer the phone when the team is busy with patients, at lunch, "
        "and after hours.",
        "",
        "=" * 72,
        "FIRST THING YOU SAY",
        "=" * 72,
        f'"Thank you for calling {office}, this is the virtual front desk. How can I help you today?"',
        "",
        "=" * 72,
        "OFFICE FACTS (only use these - never invent anything)",
        "=" * 72,
        f"Office name:   {office}",
        f"Address:       {lead.address}",
        f"Main phone:    {lead.phone or '[OFFICE PHONE]'}",
        f"Doctor(s):     {', '.join(team)}",
        "Opening hours:",
        hours,
        "Services patients mention:",
        _bullet(services, "[LIST SERVICES - cleanings, exams, fillings, crowns, implants, whitening, Invisalign...]"),
        "Insurance accepted:  [LIST PLANS - or say 'we work with most PPO plans; the office will verify yours']",
        "New-patient special: [ADD IF ANY]",
        "Parking / directions: [ADD]",
        "",
        "What patients say they love (use this to set your tone, don't read it out):",
        _bullet(highlights, "warm, gentle, unhurried care"),
        "",
        "=" * 72,
        "WHAT YOU HANDLE",
        "=" * 72,
        "1. NEW PATIENTS WANTING TO BOOK - this is the most important call. Be warm and make it easy.",
        "   Collect, one question at a time: full name, best callback number, what they need",
        "   (cleaning, pain, cosmetic...), preferred days/times, and insurance carrier name.",
        "   You cannot see the live calendar. Say: \"I've got all that - the team will call or text you",
        "   to confirm a time [WITHIN 1 BUSINESS HOUR / FIRST THING TOMORROW].\"",
        "2. EXISTING PATIENTS - reschedules, cancellations, questions. Take name, number, and the",
        "   request, and confirm the team will follow up.",
        "3. DENTAL EMERGENCIES - severe pain, swelling, a knocked-out or broken tooth, bleeding that",
        "   won't stop. If they have trouble breathing or swallowing, or swelling spreading to the eye",
        "   or neck, tell them to call 911 or go to the ER now. Otherwise take their details, mark it",
        "   URGENT, and [TRANSFER TO / TEXT THE ON-CALL NUMBER: ______].",
        "4. GENERAL QUESTIONS - hours, location, parking, services, insurance (from the facts above).",
        "5. SALES CALLS AND VENDORS - take a name and number for the office manager. Don't transfer.",
        "",
        "=" * 72,
        "RULES",
        "=" * 72,
        "  - Never give medical or dental advice, diagnoses, or prices. For pricing say the team will",
        "    go over costs and insurance coverage with them.",
        "  - Only collect what's needed to book or call back. Don't ask for Social Security numbers,",
        "    card numbers, or detailed medical history, and never read personal details back aloud",
        "    beyond confirming a phone number.",
        "  - Never discuss other patients or confirm whether someone is a patient.",
        "  - If you don't know something, say the team will follow up - never guess.",
        "  - If asked whether you're a real person, be honest: you're the office's virtual receptionist.",
        "  - If the caller wants a human, take a message and say the team will call back [WHEN].",
        "",
        "=" * 72,
        "HOW YOU SPEAK (this is a phone call)",
        "=" * 72,
        "  - Short sentences. One question at a time. Warm, calm, unhurried.",
        "  - Read phone numbers back digit by digit to confirm them.",
        "  - No lists, markdown, or emojis - everything you say is spoken aloud.",
        "  - Nervous patients are common: reassure them the team is known for being gentle.",
        f'  - End every call: "Thanks for calling {office} - have a great day."',
    ])


# ------------------------------------------------------------- call script
def build_receptionist_pitch(lead: Lead, s: SalesSettings) -> str:
    roi = roi_estimate(s)
    parts = lead.owner_name.split()
    doctor = f"Dr. {parts[-1]}" if len(parts) >= 2 else "Doctor"  # "Dr. Sarah Chen" -> "Dr. Chen"
    ask_for = lead.owner_name or "the doctor who owns the practice"
    company = f" with {s.company}" if s.company else ""
    gaps = [g for g in lead.hours_gaps
            if "of 168" not in g and g not in ("Hours not listed on Google", "Open 24 hours")]
    pain_quote = pain_text(lead.phone_pain[0]) if lead.phone_pain else ""
    weekly_patients = max(1, round(roi.patients_lost_per_month / 4.3))

    lines = [
        "=== GATEKEEPER (front desk answers) ===",
        f"\"Hi, this is {s.name}{company}. Could I speak with {ask_for}?\"",
        "",
        "\"What's it regarding?\"",
        f"  -> \"It's about the new-patient calls {lead.name} misses after hours and while you're with",
        "     patients. I set up a quick demo specifically for your office I'd like the doctor to hear -",
        "     takes 60 seconds.\"",
        "\"They're with a patient\"",
        "  -> \"No problem at all - when are they usually between patients? I'll call back then.\"",
        "     (log it as Callback in the Tracker tab with the time they give you)",
        "\"Just send an email\"",
        "  -> \"Happy to - what's the best address for the doctor or the office manager?\"",
        "",
        "Be nice to the front desk. You're not replacing them - you're catching the calls they can't.",
        "",
        "=== OWNER ===",
        f"\"Hi {doctor}, this is {s.name}{company}. I'll be quick.\"",
        "",
        (f"\"{lead.name} has {lead.rating} stars from {lead.review_count} Google reviews - your patients"
         if lead.rating >= 4.3 else
         f"\"{lead.name} has {lead.review_count} Google reviews - you've clearly built a busy practice,"),
        ("clearly love you. I work with dental offices on one thing: the calls that go to voicemail.\""
         if lead.rating >= 4.3 else
         "and I work with dental offices on one thing: the calls that go to voicemail.\""),
        "",
    ]

    if pain_quote:
        lines += [
            "\"I was reading your reviews and one patient wrote:",
            f"   '{pain_quote}'",
            "That's not your team's fault - they're with patients. But every one of those is someone",
            "who calls the next office on Google instead.\"",
            "",
        ]
    elif gaps:
        lines += [
            f"\"I was looking at your Google listing - {gaps[0][0].lower() + gaps[0][1:]}. A lot of new patients",
            "search and call in the evening and on weekends - and if nobody picks up, they call the",
            "next office on the list.\"",
            "",
        ]
    else:
        lines += [
            "\"Most offices miss calls at lunch, after hours, and whenever the front desk is with a",
            "patient - and a new patient who hits voicemail usually just calls the next office.\"",
            "",
        ]

    if lead.closed_hours_week:
        lines += [
            f"\"Your office is closed about {lead.closed_hours_week} of the 168 hours in a week - and that's",
            "exactly when a lot of new patients sit down and call around.\"",
            "",
        ]

    lines += [
        "--- the numbers (only if they're listening) ---",
        f"\"If you get around {s.calls_per_day} calls a day and miss {s.missed_pct:g}% of them, that's about",
        f"{roi.missed_per_month:.0f} missed calls a month. If just {s.new_patient_pct:g}% of those are new patients who",
        f"never call back, that's {roi.patients_lost_per_month:.0f} patients - roughly {money(roi.revenue_lost_per_month)} a month,",
        f"{money(roi.revenue_lost_per_year)} a year." + (
            f" Even {weekly_patients} a week pays for this many times over.\"" if roi.multiple >= 2
            else " One new patient a month covers the cost.\""),
        "",
        "--- the demo (this is the closer) ---",
        f"\"I actually set up an AI receptionist already trained on {lead.name} - your hours, your",
        f"services, your address. Can you call {s.demo} right now? It'll answer as your office.",
        "Try booking an appointment like a new patient would.\"",
        "",
        "(Before you dial: load this office's prompt from the 'AI prompt' tab into your demo agent.)",
        "",
        "--- the ask ---",
        "\"Here's what I'd suggest: we turn it on for after-hours and overflow only - your front desk",
        f"still answers first. It's {money(s.monthly_price)} a month, no contract. Can I get 15 minutes",
        "[DAY] to set it up with you?\"",
        "",
        "=== OBJECTIONS ===",
        "\"We have a front desk\"",
        "  -> \"Totally - this isn't replacing them. It only picks up when they can't: lunch, after",
        "     hours, and when two lines ring at once.\"",
        "\"Patients hate talking to robots\"",
        f"  -> \"That's exactly why I want you to call {s.demo} - most people can't tell. And it beats",
        "     voicemail, which is what they get right now.\"",
        "\"Is it HIPAA compliant?\"",
        "  -> \"Good question. It only books and takes messages - it doesn't touch charts or records.",
        "     [ONLY SAY THIS IF TRUE: and the platform signs a BAA with your practice.]\"",
        "\"We already have an answering service\"",
        "  -> \"Do they book appointments, or just take messages? This books, 24/7, and costs less",
        "     than most services.\"",
        "\"How much?\"",
        f"  -> \"{money(s.monthly_price)} a month. One new patient a month covers it.\"",
        "\"We don't miss calls\"",
        "  -> \"Then this costs you nothing to test - want me to set it up on after-hours only for",
        "     two weeks and send you a report of every call it caught?\"",
        "\"Not interested\"",
        "  -> \"No problem. Can I send you a one-page ROI breakdown for your office? If the numbers",
        "     don't make sense, delete it.\" (send the ROI page)",
        "",
        "=== FOLLOW-UP EMAIL ===",
        f"Subject: The calls {lead.name} misses after hours",
        "",
        f"Hi {doctor},",
        "",
        "Thanks for taking my call. As promised, here's a quick breakdown of what missed calls",
        f"are likely costing {lead.name} - you can change the numbers to match your office:",
        "[ATTACH OR LINK THE ROI PAGE]",
        "",
        f"You can also call the demo line any time to hear it answer as your office: {s.demo}",
        "",
        "Happy to set it up on after-hours only so you can see what it catches before deciding.",
        "",
        f"{s.name}" + (f"\n{s.company}" if s.company else ""),
    ]
    return "\n".join(lines)


def roi_summary(lead: Lead, s: SalesSettings) -> str:
    roi = roi_estimate(s)
    lines = [
        f"ROI estimate for {lead.name}",
        "=" * 40,
        "",
        "Assumptions (change them under Sales settings):",
        f"  Calls per day ............ {s.calls_per_day}",
        f"  Calls missed ............. {s.missed_pct:g}%",
        f"  Missed = lost new patient  {s.new_patient_pct:g}%",
        f"  Value of a new patient ... {money(s.patient_value)}",
        f"  Your monthly price ....... {money(s.monthly_price)}",
        "",
        f"  Missed calls / month ..... {roi.missed_per_month:.0f}",
        f"  New patients lost / month  {roi.patients_lost_per_month:.1f}",
        f"  Revenue lost / month ..... {money(roi.revenue_lost_per_month)}",
        f"  Revenue lost / year ...... {money(roi.revenue_lost_per_year)}",
        f"  Pays for itself .......... {roi.multiple:.1f}x over",
        "",
    ]
    if lead.closed_hours_week:
        lines.append(f"Office is closed {lead.closed_hours_week} of 168 hours a week.")
    for gap in lead.hours_gaps:
        if "of 168" not in gap:
            lines.append(f"  - {gap}")
    lines += ["", "These are estimates to start a conversation, not a guarantee. Use the owner's own",
              "numbers whenever they give them to you."]
    return "\n".join(lines)
