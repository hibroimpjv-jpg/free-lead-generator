"""Turn a lead into a website brief you can paste into any AI builder.

The value here is not the template - it is that the brief is built from the
business's own Google reviews. Real customer language, the dishes people
actually name, the rating, the hours. That is what makes the generated site
feel like it belongs to THAT business instead of a stock template.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from .models import Lead

PROMPT_STYLES = ("Full build brief", "Quick prompt", "Landing page only")


@dataclass(frozen=True)
class Profile:
    """Design direction for a category of business."""

    label: str
    keywords: tuple[str, ...]
    palette: str
    fonts: str
    mood: str
    imagery: str
    catalog_label: str
    catalog_terms: tuple[str, ...]
    sections: tuple[str, ...]
    cta: str


GENERIC = Profile(
    label="Local business",
    keywords=(),
    palette="Deep slate #1F2933, warm white #FAFAF7, single accent #E4572E, muted grey-blue #7C8DA6",
    fonts="Headings 'Poppins' semi-bold, body 'Inter' regular",
    mood="clean, trustworthy, local, straightforward",
    imagery="Real photos of the storefront, the team, and work in progress. No stock handshakes.",
    catalog_label="Services",
    catalog_terms=(),
    sections=(
        "Hero with name, one-line promise, phone button",
        "About / the story",
        "Services",
        "Reviews",
        "Location + hours",
        "Contact",
    ),
    cta="Call now",
)

PROFILES: tuple[Profile, ...] = (
    Profile(
        label="Coffee shop / cafe",
        keywords=("coffee", "cafe", "café", "espresso", "roaster", "coffeehouse", "tea"),
        palette="Espresso brown #3B2416, cream #F3E9DC, sage #7D8C6E, burnt caramel #C98A45",
        fonts="Headings 'Fraunces' or 'Playfair Display', body 'Inter' - warm editorial feel",
        mood="cozy, artisanal, neighbourhood regulars, slow morning light",
        imagery="Close-up latte art, beans, the bar, sunlight on a wooden table, hands holding a cup",
        catalog_label="Menu",
        catalog_terms=(
            "latte", "cappuccino", "espresso", "americano", "cold brew", "flat white",
            "mocha", "macchiato", "matcha", "chai", "croissant", "bagel", "muffin",
            "avocado toast", "scone", "sandwich", "pastry", "breakfast burrito",
            "cortado", "pour over", "smoothie", "brownie", "cheesecake", "quiche",
        ),
        sections=(
            "Hero - shop name, tagline, 'Order ahead' + 'Get directions' buttons",
            "Menu with the drinks and food people actually mention in reviews",
            "Our story / how we roast",
            "Gallery",
            "Reviews pulled from Google",
            "Find us - map, hours, parking",
            "Footer with socials",
        ),
        cta="Order ahead",
    ),
    Profile(
        label="Restaurant",
        keywords=("restaurant", "diner", "bistro", "eatery", "kitchen", "grill", "steakhouse",
                  "taqueria", "sushi", "ramen", "thai", "indian", "mexican", "italian", "bbq",
                  "barbecue", "seafood", "burger", "noodle", "buffet", "food truck",
                  "cafeteria", "deli counter"),
        palette="Charcoal #16130F, ivory #FBF6EE, deep red #8C2F26, brass #C9A227",
        fonts="Headings 'Playfair Display', body 'Source Sans 3' - appetising and confident",
        mood="appetite-first, generous, warm service, full tables",
        imagery="Overhead hero dish, steam, plated close-ups, the dining room at golden hour",
        catalog_label="Menu",
        catalog_terms=(
            "appetizer", "starter", "entree", "special", "taco", "burrito", "pasta",
            "pizza", "burger", "steak", "salmon", "shrimp", "wings", "salad", "soup",
            "curry", "noodles", "rice", "dessert", "brunch", "lunch special", "combo",
            "margarita", "cocktail", "wine", "beer", "sushi", "roll", "ramen",
        ),
        sections=(
            "Hero - hunger-inducing photo, name, cuisine, 'Book a table' + 'View menu'",
            "Signature dishes (the ones reviewers name)",
            "Full menu by course",
            "The story / the chef",
            "Reviews",
            "Reservations + hours + map",
            "Footer",
        ),
        cta="Book a table",
    ),
    Profile(
        label="Pizzeria",
        keywords=("pizza", "pizzeria", "slice"),
        palette="Tomato red #C1272D, charcoal #1C1B1A, mozzarella cream #FFF8EC, basil #2E7D4F",
        fonts="Headings 'Bebas Neue' or 'Anton', body 'Inter' - loud and hungry",
        mood="family joint, generous slices, weeknight go-to",
        imagery="Cheese pull, wood-fired oven, boxes stacked, flour on the counter",
        catalog_label="Menu",
        catalog_terms=("pepperoni", "margherita", "cheese", "slice", "pie", "calzone",
                       "garlic knots", "wings", "stromboli", "salad", "sub", "crust",
                       "sauce", "topping", "deep dish", "thin crust"),
        sections=(
            "Hero - cheese pull photo, 'Order online' + phone",
            "Menu with sizes and toppings",
            "Deals / family bundles",
            "Reviews",
            "Delivery area + hours",
            "Footer",
        ),
        cta="Order online",
    ),
    Profile(
        label="Bakery",
        keywords=("bakery", "bake", "patisserie", "donut", "doughnut", "cake", "cupcake", "bread"),
        palette="Warm butter #F5D9A8, chocolate #4A2E1E, dusty rose #D9A6A0, cream #FFFBF3",
        fonts="Headings 'Cormorant Garamond', body 'Karla' - soft and handmade",
        mood="handmade, early mornings, sweet, family recipes",
        imagery="Trays of pastry, dusted sugar, hands kneading, the display case",
        catalog_label="Menu",
        catalog_terms=("croissant", "sourdough", "baguette", "cake", "cupcake", "cookie",
                       "donut", "doughnut", "brownie", "pie", "tart", "muffin", "danish",
                       "cinnamon roll", "bread", "custom cake", "wedding cake", "macaron"),
        sections=(
            "Hero - the display case, 'See today's bakes'",
            "What we bake",
            "Custom orders / cakes form",
            "Our story",
            "Reviews",
            "Hours + map",
            "Footer",
        ),
        cta="Order a custom cake",
    ),
    Profile(
        label="Bar / pub / brewery",
        keywords=("bar", "pub", "tavern", "brewery", "brewpub", "cocktail", "lounge", "taproom", "wine"),
        palette="Near-black #121212, amber #D98A2B, oxblood #6E2233, warm grey #A39E93",
        fonts="Headings 'Oswald', body 'Inter' - night-time, high contrast",
        mood="late nights, good crowd, local hangout",
        imagery="Backlit bottles, taps, low warm lighting, a busy bar top",
        catalog_label="Drinks & food",
        catalog_terms=("ipa", "lager", "stout", "pilsner", "draft", "pint", "cocktail",
                       "margarita", "old fashioned", "whiskey", "wine", "happy hour",
                       "wings", "burger", "nachos", "trivia", "live music", "karaoke"),
        sections=(
            "Hero - atmosphere shot, tonight's hours",
            "Drinks list",
            "Food",
            "What's on - live music, trivia, sports",
            "Reviews",
            "Find us + hours",
            "Footer",
        ),
        cta="See what's on tonight",
    ),
    Profile(
        label="Auto repair / mechanic",
        keywords=("auto", "mechanic", "car repair", "automotive", "tire", "tyre", "muffler",
                  "transmission", "collision", "body shop", "oil change", "brake",
                  "car detail", "auto detail", "detailing", "car wash", "windshield"),
        palette="Steel navy #16222E, safety orange #F26419, concrete grey #B8BCC0, white #FFFFFF",
        fonts="Headings 'Barlow Condensed' bold, body 'Inter' - industrial and legible",
        mood="honest, no-nonsense, decades of experience, straight answers",
        imagery="Clean bay, lift, tools laid out, mechanic mid-work. Nothing greasy or dark.",
        catalog_label="Services",
        catalog_terms=("oil change", "brakes", "brake pads", "transmission", "alignment",
                       "tires", "tyres", "diagnostic", "check engine", "battery", "ac",
                       "air conditioning", "suspension", "exhaust", "inspection", "tune up",
                       "timing belt", "radiator", "clutch", "bodywork", "detailing"),
        sections=(
            "Hero - 'Honest repairs, done right' + big phone number + 'Get a quote'",
            "Services with plain-English explanations",
            "Why trust us - years in business, certifications (leave as placeholders)",
            "Reviews - lead with the honesty/fair-price ones",
            "Book an appointment form",
            "Location + hours",
            "Footer",
        ),
        cta="Get a free quote",
    ),
    Profile(
        label="Barbershop",
        keywords=("barber", "barbershop", "fade", "mens grooming"),
        palette="Ink black #111111, bone #EFEAE1, vintage red #A2242F, brushed chrome #C6C6C6",
        fonts="Headings 'Oswald' or 'Alfa Slab One', body 'Inter' - classic shop signage",
        mood="sharp, traditional, banter, walk-ins welcome",
        imagery="Chair, clippers, a finished fade, the shop mirror line",
        catalog_label="Services & prices",
        catalog_terms=("fade", "taper", "haircut", "beard trim", "hot towel", "shave",
                       "lineup", "line up", "kids cut", "buzz", "design", "hair wash"),
        sections=(
            "Hero - cut photo, 'Book your chair'",
            "Services + price list",
            "Meet the barbers",
            "Gallery of cuts",
            "Reviews",
            "Walk-in hours + map",
            "Footer with Instagram feed",
        ),
        cta="Book a cut",
    ),
    Profile(
        label="Hair / nail / beauty salon",
        keywords=("salon", "hair", "nail", "beauty", "lash", "brow", "wax", "stylist", "spa",
                  "massage", "facial", "esthetic", "aesthetic"),
        palette="Soft blush #E8D5D0, deep plum #3A2434, gold #C9A227, off-white #FDFBF9",
        fonts="Headings 'Cormorant Garamond' or 'Marcellus', body 'Jost' - elevated and calm",
        mood="polished, relaxing, self-care, treat yourself",
        imagery="Soft-lit interiors, before/after work, hands, product flat-lays",
        catalog_label="Treatments",
        catalog_terms=("balayage", "highlights", "color", "colour", "blowout", "keratin",
                       "extensions", "manicure", "pedicure", "gel", "acrylic", "dip",
                       "lashes", "lash extensions", "brows", "microblading", "facial",
                       "massage", "wax", "haircut", "updo", "bridal"),
        sections=(
            "Hero - hero treatment photo, 'Book an appointment'",
            "Treatments + price ranges",
            "Meet the team",
            "Before / after gallery",
            "Reviews",
            "Booking + hours + map",
            "Footer with Instagram",
        ),
        cta="Book an appointment",
    ),
    Profile(
        label="Gym / fitness studio",
        keywords=("gym", "fitness", "crossfit", "yoga", "pilates", "martial arts", "boxing",
                  "jiu", "dance studio", "personal train"),
        palette="Jet #0E0E10, electric lime #C6F24E, slate #2A2D34, white #FFFFFF",
        fonts="Headings 'Archivo Black' or 'Anton', body 'Inter' - bold and energetic",
        mood="high energy, community, results, no ego",
        imagery="Mid-rep action, sweat, the floor at full class, coaches spotting",
        catalog_label="Classes & memberships",
        catalog_terms=("class", "membership", "personal training", "pt", "drop in", "wod",
                       "yoga", "pilates", "spin", "hiit", "strength", "boxing", "sparring",
                       "free trial", "coach", "beginner", "open gym"),
        sections=(
            "Hero - action shot, 'Claim your free trial'",
            "Class timetable",
            "Membership options",
            "Meet the coaches",
            "Transformation stories / reviews",
            "Location + hours",
            "Footer",
        ),
        cta="Start a free trial",
    ),
    Profile(
        label="Home services trade",
        keywords=("plumb", "electric", "hvac", "heating", "cooling", "roof", "handyman",
                  "contractor", "construction", "remodel", "renovation", "flooring",
                  "painter", "painting", "garage door", "fence", "pool service", "solar",
                  "locksmith", "appliance repair", "window", "siding", "concrete",
                  "computer repair", "phone repair", "it support"),
        palette="Trust blue #10457A, high-vis yellow #FFC233, slate #333A42, white #FFFFFF",
        fonts="Headings 'Barlow' bold, body 'Inter' - clear and dependable",
        mood="licensed, punctual, upfront pricing, emergency-ready",
        imagery="Clean van, uniformed tech at a door, finished work, tidy job site",
        catalog_label="Services",
        catalog_terms=("emergency", "repair", "install", "installation", "replacement",
                       "leak", "drain", "water heater", "furnace", "ac", "air conditioning",
                       "rewiring", "panel", "roof replacement", "gutter", "estimate",
                       "inspection", "maintenance", "same day", "24/7", "licensed", "insured"),
        sections=(
            "Hero - '24/7 emergency service' + tap-to-call phone bar that sticks on mobile",
            "Services grid",
            "Service area map",
            "Why us - licensed, insured, upfront quotes (placeholders where unknown)",
            "Reviews",
            "Request a quote form",
            "Footer",
        ),
        cta="Get a free estimate",
    ),
    Profile(
        label="Cleaning / landscaping",
        keywords=("clean", "maid", "janitorial", "landscap", "lawn", "garden", "tree service",
                  "pressure wash", "pest control", "moving", "movers", "junk removal"),
        palette="Fresh green #2E7D4F, sky #DCEEF3, charcoal #23282B, white #FFFFFF",
        fonts="Headings 'Poppins' semi-bold, body 'Inter' - fresh and friendly",
        mood="reliable, thorough, friendly crew, satisfaction guaranteed",
        imagery="Before/after splits, crew at work, spotless finished result",
        catalog_label="Services",
        catalog_terms=("deep clean", "move out", "recurring", "weekly", "biweekly", "one time",
                       "mowing", "trimming", "mulch", "cleanup", "hauling", "pressure washing",
                       "window cleaning", "carpet", "estimate", "free quote", "eco friendly"),
        sections=(
            "Hero - before/after slider, 'Get a free quote'",
            "Services + what's included",
            "Pricing tiers (placeholder numbers, clearly marked)",
            "Service area",
            "Reviews",
            "Quote request form",
            "Footer",
        ),
        cta="Get a free quote",
    ),
    Profile(
        label="Dental / medical / clinic",
        keywords=("dental", "dentist", "orthodont", "doctor", "clinic", "medical", "physio",
                  "chiropract", "optometr", "podiatr", "vet", "veterinar", "urgent care",
                  "therapy", "counsel", "psycholog", "physical therap", "physiotherap",
                  "dermatolog", "pediatric"),
        palette="Clinical teal #12726B, soft mint #E6F2F0, deep navy #16232E, white #FFFFFF",
        fonts="Headings 'DM Serif Display' or 'Source Serif 4', body 'Inter' - calm and credible",
        mood="calm, gentle, unhurried, genuinely reassuring",
        imagery="Bright clean rooms, warm staff portraits, patients at ease. Nothing clinical-cold.",
        catalog_label="Treatments",
        catalog_terms=("cleaning", "checkup", "check up", "exam", "whitening", "implant",
                       "crown", "root canal", "braces", "invisalign", "extraction",
                       "emergency", "new patient", "insurance", "consultation", "x-ray",
                       "adjustment", "physical therapy", "vaccination", "surgery"),
        sections=(
            "Hero - warm photo, 'Book your first visit' + phone",
            "Treatments explained without jargon",
            "Meet the practitioners",
            "New patient info + insurance (placeholders)",
            "Reviews - lead with 'gentle' and 'not scary' ones",
            "Book online + hours + map + parking",
            "Footer",
        ),
        cta="Book an appointment",
    ),
    Profile(
        label="Tattoo / piercing studio",
        keywords=("tattoo", "piercing", "ink", "body art"),
        palette="Black #0A0A0A, bone white #EDE9E3, blood red #7C1C1C, cold steel #8A8F98",
        fonts="Headings 'Cinzel' or 'Bebas Neue', body 'Inter' - heavy, high contrast",
        mood="artistic, precise, sterile, custom work only",
        imagery="Healed tattoo close-ups, the artist's hand, flash sheets, the studio",
        catalog_label="Work & artists",
        catalog_terms=("custom", "flash", "cover up", "black and grey", "colour", "color",
                       "traditional", "realism", "fine line", "portrait", "sleeve",
                       "piercing", "consultation", "deposit", "touch up", "aftercare"),
        sections=(
            "Hero - a standout piece, 'Book a consult'",
            "Portfolio gallery by artist",
            "Artists + their styles",
            "How booking works + deposits + aftercare",
            "Reviews",
            "Studio location + hours",
            "Footer with Instagram",
        ),
        cta="Book a consultation",
    ),
    Profile(
        label="Pet services",
        keywords=("pet", "groom", "grooming", "dog", "dog daycare", "kennel",
                  "boarding", "puppy", "cattery", "animal"),
        palette="Playful teal #2A9D8F, sunny #F4C95D, warm charcoal #2B2B2B, cream #FFF9EF",
        fonts="Headings 'Nunito' bold, body 'Nunito Sans' - friendly and round",
        mood="loving, playful, safe hands, treats your pet like family",
        imagery="Happy dogs mid-groom, staff cuddling animals, before/after grooms",
        catalog_label="Services",
        catalog_terms=("grooming", "bath", "nail trim", "de-shed", "boarding", "daycare",
                       "walking", "training", "puppy", "cat", "full groom", "brush out"),
        sections=(
            "Hero - happy pet photo, 'Book a groom'",
            "Services + pricing by size",
            "Meet the groomers",
            "Before / after gallery",
            "Reviews",
            "Booking + hours + map",
            "Footer",
        ),
        cta="Book a visit",
    ),
    Profile(
        label="Retail / boutique",
        keywords=("boutique", "shop", "store", "gift", "florist", "flower", "jewel",
                  "furniture", "book", "thrift", "vintage", "antique", "market", "butcher",
                  "grocer", "deli", "candy", "toy", "bike", "hardware"),
        palette="Warm sand #E6DCCF, ink #1B1B1B, terracotta #B85C38, sage #7D8C6E",
        fonts="Headings 'Fraunces', body 'Inter' - boutique editorial",
        mood="curated, independent, worth the trip, personal service",
        imagery="Shelf styling, product close-ups, the shopfront, owner portrait",
        catalog_label="What we stock",
        catalog_terms=("handmade", "local", "custom", "gift", "delivery", "bouquet",
                       "arrangement", "wedding", "repair", "vintage", "one of a kind",
                       "special order", "consultation"),
        sections=(
            "Hero - shopfront or a styled product shot",
            "What we stock",
            "Our story - who's behind the counter",
            "Reviews",
            "Visit us - hours, map, parking",
            "Footer with Instagram",
        ),
        cta="Visit the shop",
    ),
    Profile(
        label="Professional services",
        keywords=("law", "attorney", "lawyer", "solicitor", "accountant", "accounting", "tax",
                  "bookkeep", "insurance", "real estate", "realtor", "mortgage", "financial",
                  "consult", "agency", "notary", "immigration", "photograph", "videograph",
                  "driving school", "tutor"),
        palette="Deep navy #14243B, warm grey #E8E6E1, brass #B08D57, white #FFFFFF",
        fonts="Headings 'Source Serif 4', body 'Inter' - established and serious",
        mood="experienced, discreet, straight-talking, in your corner",
        imagery="Office, handshake-free portraits, the practitioner at their desk, the local skyline",
        catalog_label="Practice areas",
        catalog_terms=("consultation", "free consultation", "case", "claim", "filing",
                       "tax return", "audit", "estate", "will", "divorce", "injury",
                       "closing", "listing", "valuation", "retainer", "no win no fee"),
        sections=(
            "Hero - clear statement of who they help + 'Free consultation'",
            "Practice areas",
            "About the practitioner - credentials as placeholders",
            "Process - what working together looks like",
            "Reviews",
            "Consultation request form + office details",
            "Footer",
        ),
        cta="Request a free consultation",
    ),
)


def pick_profile(*hints: str) -> Profile:
    """Match the strongest signal across business type and Google category."""
    blob = " ".join(h.lower() for h in hints if h)
    best, best_score = GENERIC, 0
    for profile in PROFILES:
        score = sum(len(kw) for kw in profile.keywords if kw in blob)
        if score > best_score:
            best, best_score = profile, score
    return best


# --------------------------------------------------------------- mining
PRAISE = (
    "best", "amazing", "incredible", "excellent", "outstanding", "fantastic",
    "favourite", "favorite", "love", "loved", "perfect", "friendly", "welcoming",
    "honest", "fair", "fast", "quick", "clean", "gem", "recommend", "professional",
    "attentive", "gentle", "patient", "helpful", "reasonable", "worth", "delicious",
)

VIBE_WORDS = {
    "cozy": "cosy and intimate", "cosy": "cosy and intimate",
    "modern": "modern and clean-lined", "trendy": "trendy",
    "rustic": "rustic and warm", "vintage": "vintage character",
    "family": "family-run and personal", "authentic": "authentic and traditional",
    "quaint": "quaint and charming", "charming": "charming",
    "quiet": "quiet and calm", "relaxing": "relaxing",
    "lively": "lively and busy", "bustling": "lively and busy",
    "friendly": "genuinely friendly service", "welcoming": "warm and welcoming",
    "professional": "professional and precise", "honest": "honest and straight-talking",
    "clean": "spotlessly clean", "spacious": "open and spacious",
    "hidden gem": "a local secret worth finding", "old school": "old-school and unpretentious",
    "hip": "hip and design-led", "chill": "laid back",
}

STAFF_RE = re.compile(
    r"(?:ask for|thanks to|shout ?out to|thank you|shoutout)\s+([A-Z][a-z]{2,15})",
)
SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


def mine_items(lead: Lead, profile: Profile, limit: int = 10) -> list[str]:
    """Which catalogue terms do reviewers actually name?"""
    if not profile.catalog_terms:
        return []
    blob = " ".join(r.text.lower() for r in lead.reviews)
    if not blob:
        return []
    hits = Counter()
    for term in profile.catalog_terms:
        count = blob.count(term)
        if count:
            hits[term] = count
    return [term for term, _ in hits.most_common(limit)]


def mine_highlights(lead: Lead, limit: int = 6) -> list[str]:
    """Short praise sentences worth quoting back on the site."""
    found: list[str] = []
    seen: set[str] = set()
    for review in sorted(lead.reviews, key=lambda r: -r.rating):
        for sentence in SENTENCE_RE.split(review.text):
            s = " ".join(sentence.split())
            if not 25 <= len(s) <= 165:
                continue
            low = s.lower()
            if not any(word in low for word in PRAISE):
                continue
            key = low[:40]
            if key in seen:
                continue
            seen.add(key)
            found.append(s.rstrip(".,!"))
            if len(found) >= limit:
                return found
    return found


def mine_vibe(lead: Lead, profile: Profile) -> str:
    blob = " ".join(r.text.lower() for r in lead.reviews)
    hits = [phrase for word, phrase in VIBE_WORDS.items() if word in blob]
    # de-dup while keeping order
    seen, ordered = set(), []
    for h in hits:
        if h not in seen:
            seen.add(h)
            ordered.append(h)
    if not ordered:
        return profile.mood
    return ", ".join(ordered[:5])


def mine_staff(lead: Lead, limit: int = 4) -> list[str]:
    names: list[str] = []
    for review in lead.reviews:
        for match in STAFF_RE.finditer(review.text):
            name = match.group(1)
            if name.lower() in {"you", "them", "the", "god", "everyone", "all"}:
                continue
            if name not in names:
                names.append(name)
            if len(names) >= limit:
                return names
    return names


# --------------------------------------------------------------- assembly
def _bullet(items: list[str]) -> str:
    return "\n".join(f"  - {i}" for i in items) if items else "  - (none found)"


def _facts_block(lead: Lead) -> str:
    lines = [
        f"Business name:   {lead.name}",
        f"Category:        {lead.category}",
        f"Address:         {lead.address}",
        f"Phone:           {lead.phone or '[NO PHONE FOUND - leave a placeholder]'}",
    ]
    if lead.email:
        lines.append(f"Email:           {lead.email}")
    lines.append(f"Google rating:   {lead.rating} stars from {lead.review_count} reviews")
    if lead.price_level:
        lines.append(f"Price level:     {lead.price_level}")
    if lead.maps_url:
        lines.append(f"Google Maps:     {lead.maps_url}")
    if lead.facebook:
        lines.append(f"Facebook:        {lead.facebook}")
    if lead.instagram:
        lines.append(f"Instagram:       {lead.instagram}")
    if lead.tiktok:
        lines.append(f"TikTok:          {lead.tiktok}")
    if lead.summary:
        lines.append(f"Google blurb:    {lead.summary}")
    if lead.attributes:
        lines.append(f"Known features:  {', '.join(lead.attributes)}")
    if lead.hours:
        lines.append("Opening hours:")
        lines.extend(f"  {h}" for h in lead.hours)
    return "\n".join(lines)


def _reviews_block(lead: Lead, limit: int = 5) -> str:
    if not lead.reviews:
        return "  (No review text available - write neutral copy and leave a testimonials placeholder.)"
    out = []
    for review in lead.reviews[:limit]:
        text = " ".join(review.text.split())
        if len(text) > 420:
            text = text[:417] + "..."
        stars = "*" * int(round(review.rating))
        out.append(f'  [{stars} {review.rating}] "{text}"\n      - {review.author}, {review.relative_time}')
    return "\n".join(out)


RULES = """RULES - follow these exactly:
  1. Use ONLY the facts given above. Do not invent awards, years in business,
     staff names, certifications, or prices.
  2. Anything you would need to guess, render as a clearly visible placeholder
     like [ADD YOUR PRICES HERE] so the owner can fill it in.
  3. Quote the real reviews verbatim in the testimonials section, with the
     reviewer's first name and "via Google".
  4. The phone number must be a tap-to-call link on mobile, and visible without
     scrolling on every screen size.
  5. Ship a single self-contained index.html: inline CSS, no build step, no
     external JS libraries. Google Fonts via <link> is fine.
  6. Mobile-first. Most of this business's customers will open it on a phone.
  7. Accessible: real semantic HTML, alt text on every image, AA contrast,
     visible focus states.
  8. Use CSS gradients, shapes, or solid colour blocks as image placeholders,
     each labelled with what photo belongs there.
  9. Include <title>, meta description, and LocalBusiness JSON-LD schema built
     from the facts above.
 10. No lorem ipsum anywhere."""


def build_prompt(lead: Lead, style: str = "Full build brief", extra_notes: str = "") -> str:
    profile = pick_profile(lead.category, lead.name)
    items = mine_items(lead, profile)
    highlights = mine_highlights(lead)
    vibe = mine_vibe(lead, profile)
    staff = mine_staff(lead)

    lead.vibe = vibe
    lead.menu_items = items
    lead.highlights = highlights

    if style == "Quick prompt":
        bits = [
            f"Build a modern, mobile-first one-page website for {lead.name}, "
            f"a {lead.category.lower()} at {lead.address}.",
            f"They rate {lead.rating} stars from {lead.review_count} Google reviews and currently have NO website.",
            f"Phone: {lead.phone or '[PHONE]'}. Google Maps: {lead.maps_url}",
            f"Vibe to hit: {vibe}.",
            f"Palette: {profile.palette}. Fonts: {profile.fonts}.",
        ]
        if items:
            bits.append(f"{profile.catalog_label} customers actually mention: {', '.join(items)}.")
        if highlights:
            bits.append(f'Use these real review quotes as testimonials: "{highlights[0]}"'
                        + (f' / "{highlights[1]}"' if len(highlights) > 1 else ""))
        bits.append(
            f"Sections: hero with a '{profile.cta}' button, {profile.catalog_label.lower()}, "
            "about, testimonials from the real reviews, hours, map, contact."
        )
        bits.append(
            "Single self-contained index.html, inline CSS, no frameworks. Use only these facts - "
            "mark anything unknown as a [PLACEHOLDER]. No lorem ipsum."
        )
        if extra_notes:
            bits.append(f"Also: {extra_notes}")
        return " ".join(bits)

    scope = (
        "a single-screen landing page focused entirely on getting the visitor to call"
        if style == "Landing page only"
        else "a complete one-page website"
    )
    sections = (
        (
            "Hero with the business name, a one-line promise, the rating badge, "
            f"and a large '{profile.cta}' button",
            "A short trust strip (rating, review count, years/placeholder, key features)",
            f"{profile.catalog_label} - condensed to the highlights only",
            "Three real review quotes",
            "Map, hours, and a sticky tap-to-call bar",
        )
        if style == "Landing page only"
        else profile.sections
    )

    parts = [
        f"You are a senior web designer and front-end developer. Build {scope} for the "
        "local business described below.",
        "",
        "This business has a strong reputation on Google but NO website at all. The site "
        "you build is the first impression they will ever have online, so it has to look "
        "like it was designed for them specifically - not like a template.",
        "",
        "=" * 72,
        "THE BUSINESS",
        "=" * 72,
        _facts_block(lead),
        "",
        "=" * 72,
        "WHAT REAL CUSTOMERS SAY (verbatim Google reviews)",
        "=" * 72,
        _reviews_block(lead),
        "",
        "=" * 72,
        "DESIGN DIRECTION",
        "=" * 72,
        f"Read of the place:  {vibe}",
        f"Business archetype: {profile.label}",
        f"Colour palette:     {profile.palette}",
        f"Typography:         {profile.fonts}",
        f"Photography brief:  {profile.imagery}",
        f"Primary action:     {profile.cta}",
        "",
        f"{profile.catalog_label} items customers name in reviews (feature these):",
        _bullet(items),
        "",
        "Pull-quotes worth putting on the page:",
        _bullet(highlights),
    ]

    if staff:
        parts += ["", f"Staff named positively in reviews: {', '.join(staff)}"]

    parts += [
        "",
        "=" * 72,
        "PAGE STRUCTURE",
        "=" * 72,
    ]
    parts += [f"  {i}. {s}" for i, s in enumerate(sections, 1)]

    if extra_notes:
        parts += ["", "=" * 72, "EXTRA REQUIREMENTS FROM THE CLIENT", "=" * 72, extra_notes]

    parts += ["", "=" * 72, RULES]
    return "\n".join(parts)


def build_pitch(lead: Lead) -> str:
    """A short cold-call opener for the person dialling."""
    profile = pick_profile(lead.category, lead.name)
    hook = f"{lead.rating} stars from {lead.review_count} reviews"
    where = lead.city or "your area"
    lines = [
        f"Hi, is this {lead.name}? My name's [YOUR NAME].",
        "",
        f"I was looking for a {profile.label.split('/')[0].strip().lower()} in {where} "
        f"and yours came up with {hook} - one of the best-rated I found.",
        "",
        "The reason I'm calling: you don't have a website, so when people search "
        "for you they only get the Maps listing. I build sites for businesses like "
        "yours and I've already put together a version for you based on your reviews.",
        "",
        "Can I send it over so you can look at it? If you don't like it, no cost, "
        "no hard feelings.",
        "",
        "--- if they push back ---",
        f'"We get enough business already"  ->  "Totally - this is about the people '
        f'who search {lead.category.lower()} near me and pick whoever looks most '
        f'established. You already have the reviews; you just have nowhere to send them."',
        '"How much?"  ->  "Let me show you the site first - then price makes sense in context."',
        '"Send me an email"  ->  "Happy to. What is the best address?" (then actually send it)',
    ]
    return "\n".join(lines)
