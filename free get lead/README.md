# LeadForge

Finds highly-rated local businesses that **have no website**, pulls their contact
details, and writes you a ready-to-paste AI prompt that builds each one a website
matched to their actual vibe and reviews.

Built for people who cold call businesses to sell them a website.

![LeadForge](leadforge.png)

---

## What it does

1. You pick a **business type** (coffee shop, auto repair, barber, dentist, plumber —
   anything, the field is free text) and a **location**.
2. It searches Google Maps data in a radius around that location and keeps only
   businesses that are **well rated**, have **enough reviews**, and have **no website**.
3. For each keeper it pulls the phone number, address, opening hours, price level,
   features (outdoor seating, dog friendly, 24/7 emergency…), and up to 5 real reviews.
4. It then searches the public web for the things Google doesn't expose:
   **email, Facebook, Instagram, TikTok, Yelp** — and a phone number if Google had none.
5. It reads the reviews to work out what the place is actually *like* — the vibe, the
   menu items or services customers keep naming, the best pull-quotes.
6. It writes a **website build prompt** per lead that you paste into Claude, ChatGPT,
   v0, Lovable, Bolt, or any other AI site builder.
7. It also writes you a **cold call script** for that specific business.

Everything exports to CSV, JSON, individual prompt `.txt` files, and a clickable
HTML call sheet with tap-to-call links.

---

## Setup

### Option A — run the exe

Download `LeadForge.exe` and double-click it. Nothing to install.

Windows SmartScreen will warn you the first time because the exe is unsigned:
click **More info → Run anyway**.

### Option B — run from source

```bash
pip install -r requirements.txt
python main.py
```

### Then: get a Google API key (one time, ~5 minutes)

LeadForge uses the official Google Places API. You need your own key.

1. Create a project at [console.cloud.google.com/projectcreate](https://console.cloud.google.com/projectcreate)
2. **APIs & Services → Library** → enable:
   - **Places API (New)** — required
   - **Geocoding API** — optional, makes location lookup more accurate
3. **APIs & Services → Credentials → Create credentials → API key** → copy it
4. **Billing → Link a billing account** — Google requires a card even inside the free credit
5. Open LeadForge, click **API key** (top right), paste, **Save**

> Set "Application restrictions" to **None** or an **IP** restriction.
> An HTTP-referrer restriction will not work from a desktop app.

The key is stored in `%APPDATA%\LeadForge\config.json` on your machine only.

---

## What it costs

Google gives every account a recurring monthly credit (**$200** at time of writing)
that most people never exhaust with this tool.

LeadForge is built in two phases specifically to keep the bill down:

| Phase | What it does | Runs on |
|---|---|---|
| 1 | Text search — name, rating, phone, **has-website?** | every business scanned |
| 2 | Details — reviews, hours, vibe attributes (the pricey tier) | **only qualified leads** |

So scanning 400 coffee shops to find 25 without a website costs you 25 detail
calls, not 400. The status bar tells you exactly how many API calls each run used.

Enrichment (email / Facebook / Instagram) uses public search results and costs nothing.

---

## Using it

**Business type** — free text. "Coffee Shop", "Auto Repair Shop", "Wedding Photographer",
whatever you're selling into today.

**Where** — `Austin, TX`, `Manchester UK`, a postal code, or raw `30.26,-97.74`.

**Radius** — 1–50 km. Bigger radius = more tiles searched = more API calls.

**Minimum rating / reviews** — the quality bar. A 4.8-star business with 300 reviews
and no website is a much better call than a 4.2 with 12.

**How many leads** — 5 to 200. It stops as soon as it has that many.

**Only businesses with NO website** — the whole point. Leave it on. Turn it off if you
want to see everyone in an area.

**Find email / Facebook / Instagram** — adds roughly a second per lead. Worth it: for a
business with no website, its Facebook page usually *is* its website.

**Extra instructions** — anything you type here gets appended to every AI prompt.
Good for things like *"include an online ordering section"* or *"match the style of
their Instagram"*.

### The four tabs

- **Overview** — everything about the lead, plus buttons to open Maps / socials, copy the phone
- **Website prompt** — the generated brief. **Copy prompt** → paste into any AI builder
- **Call script** — an opener written around *this* business's rating and category, with objection handling
- **Reviews** — the raw Google reviews so you can reference one on the call

Click any column header to sort. Double-click a row to open it in Google Maps.

### Prompt styles

| Style | Use it for |
|---|---|
| **Full build brief** | The complete brief — facts, reviews, palette, fonts, section-by-section structure. Best results. |
| **Quick prompt** | One paragraph. For when you're pasting into something with a small input box. |
| **Landing page only** | Single screen focused entirely on getting the visitor to call. |

Changing the style regenerates the prompts for every lead in the list.

### Exports

**Export everything** writes a timestamped folder containing:

```
coffee-shop-austin-tx_2026-08-28_2043/
├── leads.csv              25 columns, opens straight in Excel
├── leads.json             full structured data including every review
├── call-sheet.html        clickable call sheet - tap-to-call, maps links, copy buttons
└── website-prompts/
    ├── 01 - Bluebird Roasters.txt
    └── 02 - Ramirez Auto Care.txt
```

`sample-call-sheet.html` in this repo is an example of that output with placeholder
businesses, so you can see the format before you run a real search.

The **call sheet** is the one to actually work from — open it in a browser, it has a
copy button on every prompt and script, and it prints cleanly if you want it on paper.

---

## How the prompts get good

The prompt isn't a template with the name swapped in. For each lead it:

- **Matches an archetype** from 16 built-in profiles (coffee shop, pizzeria, auto repair,
  barbershop, salon, trades, clinic, tattoo studio, legal/finance…) — each with its own
  colour palette, font pairing, photography brief, page structure, and primary call to action.
- **Mines the reviews** for the menu items or services people actually name. If reviewers
  keep mentioning the cold brew and the croissants, those go in the menu section.
- **Derives the vibe** from review language — "cosy and intimate, genuinely friendly
  service, a local secret worth finding" beats any generic adjective you'd guess.
- **Pulls quotable lines** out of the reviews to use as testimonials, verbatim, with attribution.
- **Names staff** that reviewers praised by name.

It also tells the AI, explicitly, **not to invent** awards, prices, years in business, or
certifications — anything unknown comes out as a visible `[PLACEHOLDER]` for the owner to
fill in. A demo site full of made-up claims is a bad sales asset and a worse first
impression, so the brief blocks that by default.

---

## Notes

- **Data source.** This uses Google's official Places API, not a scraper. Scraping Google
  Maps breaks their terms of service and gets your IP blocked within a few hundred
  requests; the API is the version of this that keeps working.
- **Enrichment is best-effort.** Emails and social profiles come from public search
  results. Expect a hit rate, not a guarantee — and sanity-check a phone number labelled
  *found on the web* before you dial it, since it came from a search result rather than
  from Google's record for that business.
- **Check the website filter.** A business can have a website that isn't linked on its
  Google profile. It's uncommon, but worth a five-second search before you pitch someone
  on not having one.
- **Calling.** Cold calling businesses is legal in most places, but business-to-business
  calling rules, do-not-call registries, and recording consent vary by country and state.
  That part's on you.

---

## Project layout

```
main.py                 entry point
build_exe.py            builds dist/LeadForge.exe
make_icon.py            regenerates the app icon
leadforge/
├── models.py           Lead + Review dataclasses
├── config.py           settings in %APPDATA%/LeadForge
├── places.py           Google Places API client, two-phase search, geo tiling
├── enrich.py           email / social / fallback-phone discovery
├── promptgen.py        archetype profiles, review mining, prompt + pitch writers
├── exporter.py         CSV / JSON / HTML call sheet / prompt files
└── ui/app.py           CustomTkinter desktop UI
```

Rebuild the exe after any change with:

```bash
python build_exe.py
```
