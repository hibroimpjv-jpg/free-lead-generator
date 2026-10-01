"""Data structures for a single lead."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Review:
    author: str = ""
    rating: float = 0.0
    text: str = ""
    relative_time: str = ""

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclass
class Lead:
    """One business we might sell a website or an AI receptionist to."""

    place_id: str = ""
    name: str = ""
    category: str = ""
    address: str = ""
    city: str = ""
    phone: str = ""
    phone_source: str = ""          # "google" | "web" | ""
    website: str = ""               # empty == the whole point
    rating: float = 0.0
    review_count: int = 0
    price_level: str = ""
    maps_url: str = ""
    lat: float = 0.0
    lng: float = 0.0
    business_status: str = ""
    hours: list[str] = field(default_factory=list)
    hours_periods: list[dict[str, Any]] = field(default_factory=list)  # raw Places periods
    attributes: list[str] = field(default_factory=list)
    summary: str = ""               # Google editorial summary
    reviews: list[Review] = field(default_factory=list)

    # enrichment
    email: str = ""
    facebook: str = ""
    instagram: str = ""
    tiktok: str = ""
    linkedin: str = ""
    yelp: str = ""
    other_links: list[str] = field(default_factory=list)

    # generated
    vibe: str = ""
    menu_items: list[str] = field(default_factory=list)
    highlights: list[str] = field(default_factory=list)
    prompt: str = ""
    notes: str = ""

    # AI receptionist mode
    owner_name: str = ""            # "Dr. Patel" - who to ask for on the call
    owner_source: str = ""          # "reviews" | "business name" | "web" | ""
    phone_pain: list[str] = field(default_factory=list)      # review lines about missed calls
    web_pain: list[str] = field(default_factory=list)        # same, from web search snippets
    hours_gaps: list[str] = field(default_factory=list)      # "closed Saturday & Sunday", ...
    closed_hours_week: int = 0      # hours a week nobody is in the office
    opportunity: int = 0            # 0-100 AI receptionist fit
    receptionist_prompt: str = ""

    @property
    def has_website(self) -> bool:
        return bool(self.website.strip())

    @property
    def socials(self) -> str:
        bits = []
        if self.facebook:
            bits.append("FB")
        if self.instagram:
            bits.append("IG")
        if self.email:
            bits.append("Email")
        if self.tiktok:
            bits.append("TikTok")
        if self.yelp:
            bits.append("Yelp")
        return " / ".join(bits)

    @property
    def score(self) -> float:
        """Rough lead quality: popular + well-liked ranks higher."""
        import math

        return round(self.rating * math.log10(max(self.review_count, 1) + 1), 3)

    def as_dict(self) -> dict[str, Any]:
        d = dataclasses.asdict(self)
        d["reviews"] = [r.as_dict() for r in self.reviews]
        d["score"] = self.score
        return d

    def flat_dict(self) -> dict[str, Any]:
        """One flat row, for CSV."""
        return {
            "Name": self.name,
            "Category": self.category,
            "Rating": self.rating,
            "Reviews": self.review_count,
            "Lead Score": self.score,
            "Phone": self.phone,
            "Phone Source": self.phone_source,
            "Email": self.email,
            "Address": self.address,
            "City": self.city,
            "Website": self.website,
            "Facebook": self.facebook,
            "Instagram": self.instagram,
            "TikTok": self.tiktok,
            "Yelp": self.yelp,
            "Google Maps": self.maps_url,
            "Price": self.price_level,
            "Status": self.business_status,
            "Hours": " | ".join(self.hours),
            "Attributes": ", ".join(self.attributes),
            "Vibe": self.vibe,
            "Popular Items": ", ".join(self.menu_items),
            "Highlights": " | ".join(self.highlights),
            "Notes": self.notes,
            "Owner / Doctor": self.owner_name,
            "Owner Source": self.owner_source,
            "Opportunity": self.opportunity,
            "Phone Complaints": " | ".join(self.phone_pain + self.web_pain),
            "After-hours Gaps": " | ".join(self.hours_gaps),
            "Closed Hours / Week": self.closed_hours_week,
            "AI Website Prompt": self.prompt,
            "AI Receptionist Prompt": self.receptionist_prompt,
        }
