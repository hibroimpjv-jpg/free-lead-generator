"""Google Places API (v1) client.

Two-phase on purpose:
  phase 1  text search with the cheaper field set, filter out anyone below
           the rating bar (and, in website mode, anyone who has a website)
  phase 2  place details (the expensive Atmosphere tier: reviews, vibe
           attributes) for ONLY the leads that survived phase 1

That keeps the bill proportional to leads kept, not places looked at.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Iterator
from typing import Any

import requests

from .models import Lead, Review

SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
DETAILS_URL = "https://places.googleapis.com/v1/places/{place_id}"
GEOCODE_URL = "https://maps.googleapis.com/maps/api/geocode/json"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"

USER_AGENT = "LeadForge/1.0 (local business lead tool)"

# Phase 1: everything we need to qualify or reject a lead.
SEARCH_MASK = ",".join(
    [
        "places.id",
        "places.displayName",
        "places.formattedAddress",
        "places.shortFormattedAddress",
        "places.nationalPhoneNumber",
        "places.internationalPhoneNumber",
        "places.websiteUri",
        "places.rating",
        "places.userRatingCount",
        "places.googleMapsUri",
        "places.businessStatus",
        "places.primaryTypeDisplayName",
        "places.types",
        "places.location",
        "places.priceLevel",
        "nextPageToken",
    ]
)

# Phase 2: the atmosphere/vibe payload that makes the AI prompt good.
DETAILS_MASK_FULL = ",".join(
    [
        "id",
        "displayName",
        "editorialSummary",
        "reviews",
        "regularOpeningHours",
        "priceLevel",
        "rating",
        "userRatingCount",
        "nationalPhoneNumber",
        "internationalPhoneNumber",
        "websiteUri",
        "outdoorSeating",
        "liveMusic",
        "servesVegetarianFood",
        "servesBeer",
        "servesWine",
        "servesCocktails",
        "servesCoffee",
        "servesBreakfast",
        "servesBrunch",
        "servesLunch",
        "servesDinner",
        "servesDessert",
        "takeout",
        "delivery",
        "dineIn",
        "curbsidePickup",
        "reservable",
        "goodForChildren",
        "goodForGroups",
        "goodForWatchingSports",
        "allowsDogs",
        "restroom",
        "paymentOptions",
        "parkingOptions",
        "accessibilityOptions",
    ]
)

# Used if the full mask is rejected (field availability shifts over time).
DETAILS_MASK_SAFE = "id,displayName,editorialSummary,reviews,regularOpeningHours,priceLevel"

ATTRIBUTE_LABELS = {
    "outdoorSeating": "outdoor seating",
    "liveMusic": "live music",
    "servesVegetarianFood": "vegetarian options",
    "servesBeer": "serves beer",
    "servesWine": "serves wine",
    "servesCocktails": "cocktails",
    "servesCoffee": "serves coffee",
    "servesBreakfast": "breakfast",
    "servesBrunch": "brunch",
    "servesLunch": "lunch",
    "servesDinner": "dinner",
    "servesDessert": "dessert",
    "takeout": "takeout",
    "delivery": "delivery",
    "dineIn": "dine-in",
    "curbsidePickup": "curbside pickup",
    "reservable": "takes reservations",
    "goodForChildren": "kid friendly",
    "goodForGroups": "good for groups",
    "goodForWatchingSports": "sports on TV",
    "allowsDogs": "dog friendly",
    "restroom": "restroom",
}

PRICE_LABELS = {
    "PRICE_LEVEL_FREE": "Free",
    "PRICE_LEVEL_INEXPENSIVE": "$",
    "PRICE_LEVEL_MODERATE": "$$",
    "PRICE_LEVEL_EXPENSIVE": "$$$",
    "PRICE_LEVEL_VERY_EXPENSIVE": "$$$$",
}


class PlacesError(RuntimeError):
    """API failure with a message worth showing the user."""


def _friendly_error(resp: requests.Response) -> str:
    try:
        payload = resp.json()
        err = payload.get("error", {})
        msg = err.get("message", "") or resp.text[:300]
        status = err.get("status", "")
    except ValueError:
        msg, status = resp.text[:300], ""

    if resp.status_code in (401, 403) or status == "PERMISSION_DENIED":
        return (
            "Google rejected the API key (403).\n\n"
            "Check all three:\n"
            "  1. 'Places API (New)' is ENABLED in your Google Cloud project\n"
            "  2. Billing is enabled on that project (the free tier still needs a card)\n"
            "  3. The key has no HTTP-referrer restriction (use 'None' or an IP restriction)\n\n"
            f"Google said: {msg}"
        )
    if resp.status_code == 429 or status == "RESOURCE_EXHAUSTED":
        return f"Rate limit / quota exceeded. Wait a minute or raise your quota.\n\nGoogle said: {msg}"
    if resp.status_code == 400:
        return f"Google rejected the request (400).\n\nGoogle said: {msg}"
    return f"Places API error {resp.status_code}: {msg}"


class PlacesClient:
    def __init__(self, api_key: str, timeout: int = 30):
        self.api_key = (api_key or "").strip()
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})
        self.requests_made = 0
        self.skipped_known = 0  # results dropped because the tracker marks them finished

    # ------------------------------------------------------------------ geo
    def geocode(self, location: str) -> tuple[float, float, str]:
        """'Austin, TX' -> (lat, lng, resolved label). Google first, OSM fallback."""
        location = location.strip()
        if not location:
            raise PlacesError("Enter a location to search around.")

        # Raw "30.26,-97.74" typed straight in
        if "," in location:
            parts = [p.strip() for p in location.split(",")]
            if len(parts) == 2:
                try:
                    lat, lng = float(parts[0]), float(parts[1])
                    if -90 <= lat <= 90 and -180 <= lng <= 180:
                        return lat, lng, f"{lat:.4f}, {lng:.4f}"
                except ValueError:
                    pass

        try:
            resp = self.session.get(
                GEOCODE_URL,
                params={"address": location, "key": self.api_key},
                timeout=self.timeout,
            )
            data = resp.json()
            if data.get("status") == "OK" and data.get("results"):
                top = data["results"][0]
                loc = top["geometry"]["location"]
                return float(loc["lat"]), float(loc["lng"]), top.get("formatted_address", location)
        except (requests.RequestException, ValueError, KeyError):
            pass  # fall through to the keyless geocoder

        try:
            resp = self.session.get(
                NOMINATIM_URL,
                params={"q": location, "format": "json", "limit": 1},
                headers={"User-Agent": USER_AGENT},
                timeout=self.timeout,
            )
            results = resp.json()
            if results:
                top = results[0]
                return float(top["lat"]), float(top["lon"]), top.get("display_name", location)
        except (requests.RequestException, ValueError, KeyError, IndexError):
            pass

        raise PlacesError(
            f"Could not find '{location}' on the map.\n\n"
            "Try a plainer form like 'Austin, TX', 'Manchester UK', a postal code, "
            "or paste raw coordinates as 'lat,lng'."
        )

    # --------------------------------------------------------------- search
    def text_search(
        self,
        query: str,
        center: tuple[float, float] | None = None,
        radius_km: float = 15.0,
        min_rating: float = 0.0,
        page_token: str = "",
    ) -> tuple[list[dict[str, Any]], str]:
        body: dict[str, Any] = {"textQuery": query, "pageSize": 20}

        if page_token:
            body["pageToken"] = page_token

        if center:
            # Text Search only accepts a rectangle here - a circle is valid for
            # Nearby Search and for locationBias, but this endpoint rejects it.
            # We box the tile circle and re-check true distance client-side.
            body["locationRestriction"] = {
                "rectangle": self._rect_from_circle(center[0], center[1], radius_km)
            }

        # The API rounds minRating UP to the nearest 0.5, which would silently
        # drop valid leads. Floor it here and filter exactly on our side.
        if min_rating > 0:
            floored = math.floor(min_rating * 2) / 2
            if floored >= 1.0:
                body["minRating"] = floored

        resp = self.session.post(
            SEARCH_URL,
            json=body,
            headers={
                "Content-Type": "application/json",
                "X-Goog-Api-Key": self.api_key,
                "X-Goog-FieldMask": SEARCH_MASK,
            },
            timeout=self.timeout,
        )
        self.requests_made += 1

        if resp.status_code != 200:
            raise PlacesError(_friendly_error(resp))

        data = resp.json()
        return data.get("places", []) or [], data.get("nextPageToken", "") or ""

    def place_details(self, place_id: str) -> dict[str, Any]:
        url = DETAILS_URL.format(place_id=place_id)
        for mask in (DETAILS_MASK_FULL, DETAILS_MASK_SAFE):
            resp = self.session.get(
                url,
                headers={"X-Goog-Api-Key": self.api_key, "X-Goog-FieldMask": mask},
                timeout=self.timeout,
            )
            self.requests_made += 1
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code != 400:
                raise PlacesError(_friendly_error(resp))
            # a 400 on the full mask -> retry once with the conservative one
        return {}

    # ---------------------------------------------------------------- tiles
    @staticmethod
    def _rect_from_circle(lat: float, lng: float, radius_km: float) -> dict[str, dict[str, float]]:
        """Smallest lat/lng box containing the circle, clamped to valid ranges."""
        radius_km = max(0.1, min(radius_km, 50.0))
        dlat = radius_km / 111.32
        cos_lat = math.cos(math.radians(lat))
        dlng = radius_km / (111.32 * cos_lat) if abs(cos_lat) > 1e-6 else 180.0

        return {
            "low": {
                "latitude": max(lat - dlat, -90.0),
                "longitude": max(lng - dlng, -180.0),
            },
            "high": {
                "latitude": min(lat + dlat, 90.0),
                "longitude": min(lng + dlng, 180.0),
            },
        }

    @staticmethod
    def _distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
        """Great-circle distance between two points."""
        r = 6371.0
        p1, p2 = math.radians(lat1), math.radians(lat2)
        dp = math.radians(lat2 - lat1)
        dl = math.radians(lng2 - lng1)
        a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        return 2 * r * math.asin(min(1.0, math.sqrt(a)))

    @staticmethod
    def _tiles(lat: float, lng: float, radius_km: float) -> Iterator[tuple[float, float, float]]:
        """Centre first, then rings of smaller circles covering the same area.

        One text query tops out at 60 results, so a wider search needs more
        circles rather than a bigger one.
        """
        yield lat, lng, radius_km

        for ring_frac, count, sub_frac in ((0.60, 6, 0.45), (0.88, 12, 0.32)):
            dist = radius_km * ring_frac
            for i in range(count):
                angle = 2 * math.pi * i / count
                dy = dist * math.cos(angle)
                dx = dist * math.sin(angle)
                dlat = dy / 111.32
                cos_lat = math.cos(math.radians(lat))
                dlng = dx / (111.32 * cos_lat) if abs(cos_lat) > 1e-6 else 0.0
                yield lat + dlat, lng + dlng, max(radius_km * sub_frac, 0.5)

    # ----------------------------------------------------------- lead build
    @staticmethod
    def _lead_from_place(place: dict[str, Any]) -> Lead:
        name = (place.get("displayName") or {}).get("text", "") or ""
        loc = place.get("location") or {}
        address = place.get("formattedAddress", "") or ""
        short_addr = place.get("shortFormattedAddress", "") or ""

        # City = third chunk from the end, which holds for most address formats
        city = ""
        parts = [p.strip() for p in address.split(",") if p.strip()]
        if len(parts) >= 3:
            city = parts[-3]
        elif len(parts) == 2:
            city = parts[0]
        if not city and short_addr:
            sp = [p.strip() for p in short_addr.split(",")]
            city = sp[-1] if sp else ""

        category = (place.get("primaryTypeDisplayName") or {}).get("text", "") or ""
        if not category:
            types = place.get("types") or []
            category = types[0].replace("_", " ").title() if types else "Local Business"

        phone = place.get("nationalPhoneNumber", "") or place.get("internationalPhoneNumber", "") or ""

        return Lead(
            place_id=place.get("id", "") or "",
            name=name,
            category=category,
            address=address,
            city=city,
            phone=phone,
            phone_source="google" if phone else "",
            website=place.get("websiteUri", "") or "",
            rating=float(place.get("rating", 0) or 0),
            review_count=int(place.get("userRatingCount", 0) or 0),
            price_level=PRICE_LABELS.get(place.get("priceLevel", ""), ""),
            maps_url=place.get("googleMapsUri", "") or "",
            lat=float(loc.get("latitude", 0) or 0),
            lng=float(loc.get("longitude", 0) or 0),
            business_status=place.get("businessStatus", "") or "",
        )

    @staticmethod
    def _apply_details(lead: Lead, details: dict[str, Any]) -> None:
        if not details:
            return

        summary = (details.get("editorialSummary") or {}).get("text", "")
        if summary:
            lead.summary = summary

        for raw in details.get("reviews", []) or []:
            text = (raw.get("text") or raw.get("originalText") or {}).get("text", "")
            if not text:
                continue
            lead.reviews.append(
                Review(
                    author=(raw.get("authorAttribution") or {}).get("displayName", "A customer"),
                    rating=float(raw.get("rating", 0) or 0),
                    text=text.strip(),
                    relative_time=raw.get("relativePublishTimeDescription", ""),
                )
            )

        opening = details.get("regularOpeningHours") or {}
        hours = opening.get("weekdayDescriptions", []) or []
        if hours:
            lead.hours = list(hours)
        lead.hours_periods = list(opening.get("periods", []) or [])

        if not lead.price_level:
            lead.price_level = PRICE_LABELS.get(details.get("priceLevel", ""), "")

        attrs: list[str] = []
        for key, label in ATTRIBUTE_LABELS.items():
            if details.get(key) is True:
                attrs.append(label)

        payment = details.get("paymentOptions") or {}
        if payment.get("acceptsCashOnly") is True:
            attrs.append("cash only")
        parking = details.get("parkingOptions") or {}
        if parking.get("freeParkingLot") or parking.get("freeStreetParking"):
            attrs.append("free parking")
        access = details.get("accessibilityOptions") or {}
        if access.get("wheelchairAccessibleEntrance"):
            attrs.append("wheelchair accessible")

        lead.attributes = attrs

    # ------------------------------------------------------------ main loop
    def find_leads(
        self,
        business_type: str,
        location: str,
        radius_km: float = 15.0,
        min_rating: float = 4.0,
        min_reviews: int = 10,
        max_leads: int = 25,
        only_without_website: bool = True,
        skip_closed: bool = True,
        skip_ids: set[str] | None = None,
        progress: Callable[[str, float], None] | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> list[Lead]:
        """Search, qualify, then enrich only the keepers with detail data."""

        def report(msg: str, frac: float) -> None:
            if progress:
                progress(msg, max(0.0, min(1.0, frac)))

        def stopped() -> bool:
            return bool(should_stop and should_stop())

        report("Locating search area...", 0.02)
        lat, lng, label = self.geocode(location)
        report(f"Searching around {label}", 0.05)

        # The rectangle does the locating, so the query stays purely categorical.
        # Naming the city here would fight the restriction on outer tiles, which
        # sit in neighbouring suburbs rather than the city we geocoded.
        query = business_type
        seen: set[str] = set()
        qualified: list[Lead] = []
        scanned = 0
        barren_tiles = 0  # consecutive tiles that turned up nothing new

        for tile_lat, tile_lng, tile_radius in self._tiles(lat, lng, radius_km):
            if stopped() or len(qualified) >= max_leads:
                break
            if barren_tiles >= 4:
                # The area is tapped out - every extra tile is a paid call for
                # places we have already seen.
                break

            tile_new = 0
            page_token = ""
            for _page in range(3):  # the API hard-caps at 3 pages per query
                if stopped() or len(qualified) >= max_leads:
                    break

                places, page_token = self.text_search(
                    query=query,
                    center=(tile_lat, tile_lng),
                    radius_km=tile_radius,
                    min_rating=min_rating,
                    page_token=page_token,
                )

                for place in places:
                    pid = place.get("id", "")
                    if not pid or pid in seen:
                        continue
                    seen.add(pid)
                    scanned += 1
                    tile_new += 1
                    if skip_ids and pid in skip_ids:
                        self.skipped_known += 1
                        continue  # already worked in the tracker - don't pay for it again

                    lead = self._lead_from_place(place)

                    # Bounding boxes overshoot the circle at the corners, and
                    # outer tiles reach past the edge, so enforce the radius here.
                    if lead.lat or lead.lng:
                        if self._distance_km(lat, lng, lead.lat, lead.lng) > radius_km:
                            continue

                    if skip_closed and lead.business_status in (
                        "CLOSED_PERMANENTLY",
                        "CLOSED_TEMPORARILY",
                    ):
                        continue
                    if only_without_website and lead.has_website:
                        continue
                    if lead.rating < min_rating:
                        continue
                    if lead.review_count < min_reviews:
                        continue

                    qualified.append(lead)
                    report(
                        f"Scanned {scanned} businesses - {len(qualified)}/{max_leads} qualified",
                        0.05 + 0.55 * (len(qualified) / max(max_leads, 1)),
                    )
                    if len(qualified) >= max_leads:
                        break

                if not page_token:
                    break
                time.sleep(0.6)  # next-page tokens need a moment to activate

            barren_tiles = barren_tiles + 1 if tile_new == 0 else 0

        qualified.sort(key=lambda x: x.score, reverse=True)
        qualified = qualified[:max_leads]

        # Phase 2: reviews + vibe, only for the leads we are keeping.
        total = len(qualified)
        for i, lead in enumerate(qualified, 1):
            if stopped():
                break
            report(
                f"Pulling reviews & details ({i}/{total}) - {lead.name}",
                0.6 + 0.35 * (i / max(total, 1)),
            )
            try:
                self._apply_details(lead, self.place_details(lead.place_id))
            except PlacesError:
                continue  # a single detail miss shouldn't kill the run

        report(f"Found {len(qualified)} leads", 1.0)
        return qualified
