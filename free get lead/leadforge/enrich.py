"""Find the contact details Google Places does not expose.

Places gives us the phone Google has on file, but never an email or a
social profile. For a business with no website, its Facebook page usually
IS its website - so that link is often the most valuable field on the row.

Everything here is best-effort: public search results only, no logins, and
a miss just leaves the field blank rather than failing the run.
"""

from __future__ import annotations

import random
import re
import threading
import time
import urllib.parse
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

from .models import Lead
from .receptionist import mine_web_pain, opportunity_score, owner_from_text

DDG_URL = "https://html.duckduckgo.com/html/"
BING_URL = "https://www.bing.com/search"

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:123.0) Gecko/20100101 Firefox/123.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.3 Safari/605.1.15",
]

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
FB_RE = re.compile(r"facebook\.com/(?:pg/)?([A-Za-z0-9.\-]{3,60})", re.I)
IG_RE = re.compile(r"instagram\.com/([A-Za-z0-9._]{2,40})", re.I)
TIKTOK_RE = re.compile(r"tiktok\.com/@([A-Za-z0-9._]{2,40})", re.I)
YELP_RE = re.compile(r"yelp\.com/biz/([A-Za-z0-9\-]{3,80})", re.I)
LINKEDIN_RE = re.compile(r"linkedin\.com/company/([A-Za-z0-9\-]{2,80})", re.I)
PHONE_RE = re.compile(
    r"(?:\+?\d{1,3}[\s.\-]?)?(?:\(\d{2,4}\)|\d{2,4})[\s.\-]\d{3,4}[\s.\-]\d{3,4}"
)
DDG_REDIRECT_RE = re.compile(r"uddg=([^&\"']+)")
TAG_RE = re.compile(r"<[^>]+>")

# Handles on these paths are never a business profile.
FB_STOPWORDS = {
    "sharer", "plugins", "tr", "events", "groups", "pages", "profile", "people",
    "photo", "watch", "login", "help", "policies", "privacy", "marketplace",
    "public", "search", "hashtag", "story.php", "permalink.php", "home.php",
}
IG_STOPWORDS = {
    "p", "reel", "reels", "explore", "accounts", "stories", "tv", "about",
    "developer", "legal", "directory", "privacy", "terms",
}
EMAIL_JUNK = (
    "example.com", "sentry.io", "wixpress.com", "godaddy.com", "noreply",
    "no-reply", "donotreply", "yourdomain", "domain.com", "email.com",
    "squarespace.com", "wordpress.com", "sentry-next", "cloudflare",
    "facebook.com", "google.com", "schema.org", "w3.org", "gstatic",
)
EMAIL_BAD_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".css", ".js")


def _slug_tokens(name: str) -> set[str]:
    """Meaningful lowercase word-stems from a business name."""
    generic = {
        "the", "and", "cafe", "coffee", "shop", "store", "llc", "inc", "ltd",
        "co", "company", "restaurant", "bar", "grill", "salon", "auto", "repair",
        "service", "services", "center", "centre", "of", "for", "your",
    }
    words = re.findall(r"[a-z0-9]+", name.lower())
    return {w for w in words if len(w) >= 4 and w not in generic}


def _plausible(handle: str, name: str) -> bool:
    """Does this social handle look like it belongs to this business?"""
    handle_flat = re.sub(r"[^a-z0-9]", "", handle.lower())
    if not handle_flat:
        return False
    tokens = _slug_tokens(name)
    if not tokens:
        # Nothing distinctive in the name -> accept, the operator can eyeball it
        return True
    return any(tok in handle_flat for tok in tokens)


def _clean_email(candidate: str) -> str:
    low = candidate.lower().strip(".,;:")
    if any(junk in low for junk in EMAIL_JUNK):
        return ""
    if low.endswith(EMAIL_BAD_EXT):
        return ""
    if len(low) > 70 or low.count("@") != 1:
        return ""
    local, _, domain = low.partition("@")
    if not local or "." not in domain or len(domain) < 4:
        return ""
    if re.fullmatch(r"[0-9a-f]{16,}", local):  # hashed/tracking addresses
        return ""
    return low


class Enricher:
    """Public-search lookups for email + socials, one business at a time."""

    def __init__(self, timeout: int = 15, delay: float = 1.1):
        self.timeout = timeout
        self.delay = delay
        self._local = threading.local()

    @property
    def session(self) -> requests.Session:
        """One Session per worker thread - Session is not thread-safe."""
        existing = getattr(self._local, "session", None)
        if existing is None:
            existing = requests.Session()
            self._local.session = existing
        return existing

    # ---------------------------------------------------------------- fetch
    def _headers(self) -> dict[str, str]:
        return {
            "User-Agent": random.choice(USER_AGENTS),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }

    def _search(self, query: str) -> str:
        """Return raw result HTML from DuckDuckGo, falling back to Bing."""
        time.sleep(self.delay + random.uniform(0, 0.5))
        try:
            resp = self.session.post(
                DDG_URL,
                data={"q": query, "kl": "us-en"},
                headers=self._headers(),
                timeout=self.timeout,
            )
            if resp.status_code == 200 and len(resp.text) > 500:
                return self._unwrap(resp.text)
        except requests.RequestException:
            pass

        try:
            resp = self.session.get(
                BING_URL,
                params={"q": query, "count": "20"},
                headers=self._headers(),
                timeout=self.timeout,
            )
            if resp.status_code == 200:
                return self._unwrap(resp.text)
        except requests.RequestException:
            pass

        return ""

    @staticmethod
    def _unwrap(html: str) -> str:
        """Expand DuckDuckGo redirect links so the real URLs are visible."""
        decoded = []
        for match in DDG_REDIRECT_RE.finditer(html):
            try:
                decoded.append(urllib.parse.unquote(match.group(1)))
            except Exception:
                continue
        return html + "\n" + "\n".join(decoded)

    # ----------------------------------------------------------- extractors
    @staticmethod
    def _first_handle(pattern: re.Pattern[str], html: str, name: str, stop: set[str]) -> str:
        for match in pattern.finditer(html):
            handle = match.group(1).rstrip(".-").strip()
            if not handle or handle.lower() in stop:
                continue
            if handle.lower().endswith((".php", ".html")):
                continue
            if _plausible(handle, name):
                return handle
        return ""

    def _find_socials(self, lead: Lead, html: str) -> None:
        name = lead.name

        if not lead.facebook:
            handle = self._first_handle(FB_RE, html, name, FB_STOPWORDS)
            if handle:
                lead.facebook = f"https://facebook.com/{handle}"

        if not lead.instagram:
            handle = self._first_handle(IG_RE, html, name, IG_STOPWORDS)
            if handle:
                lead.instagram = f"https://instagram.com/{handle}"

        if not lead.tiktok:
            handle = self._first_handle(TIKTOK_RE, html, name, set())
            if handle:
                lead.tiktok = f"https://tiktok.com/@{handle}"

        if not lead.yelp:
            for match in YELP_RE.finditer(html):
                slug = match.group(1)
                if _plausible(slug, name):
                    lead.yelp = f"https://yelp.com/biz/{slug}"
                    break

        if not lead.linkedin:
            for match in LINKEDIN_RE.finditer(html):
                slug = match.group(1)
                if _plausible(slug, name):
                    lead.linkedin = f"https://linkedin.com/company/{slug}"
                    break

    def _find_email(self, lead: Lead, html: str) -> None:
        if lead.email:
            return
        text = TAG_RE.sub(" ", html)
        tokens = _slug_tokens(lead.name)
        best = ""
        for raw in EMAIL_RE.findall(text):
            email = _clean_email(raw)
            if not email:
                continue
            # An address on the business's own name-domain beats a generic one
            if any(tok in email for tok in tokens):
                lead.email = email
                return
            if not best:
                best = email
        if best:
            lead.email = best

    def _find_phone(self, lead: Lead, html: str) -> None:
        """Only used when Google had no phone number on file."""
        if lead.phone:
            return
        text = TAG_RE.sub(" ", html)
        counts: dict[str, int] = {}
        for raw in PHONE_RE.findall(text):
            digits = re.sub(r"\D", "", raw)
            if not 7 <= len(digits) <= 15:
                continue
            if len(set(digits)) <= 2:  # 000-000-0000 style filler
                continue
            counts[raw.strip()] = counts.get(raw.strip(), 0) + 1
        if counts:
            lead.phone = max(counts.items(), key=lambda kv: kv[1])[0]
            lead.phone_source = "web"

    def _find_receptionist_signals(self, lead: Lead, base: str) -> None:
        """Who owns the practice, and do people complain about the phones online?"""
        if not lead.owner_name:
            html = self._search(f"{base} DDS OR DMD dentist owner")
            name = owner_from_text(TAG_RE.sub(" ", html)) if html else ""
            if name:
                lead.owner_name, lead.owner_source = name, "web"

        html = self._search(f'{base} reviews "voicemail" OR "never answer" OR "on hold" OR "call back"')
        if html:
            lead.web_pain = mine_web_pain(TAG_RE.sub(" ", html))
        lead.opportunity = opportunity_score(lead)

    # ------------------------------------------------------------- per-lead
    def enrich(self, lead: Lead, receptionist: bool = False) -> Lead:
        parts = [x.strip() for x in lead.address.split(",") if x.strip()]
        where = lead.city or (parts[-2] if len(parts) >= 2 else "")
        base = f'"{lead.name}" {where}'.strip()

        if receptionist:
            try:
                self._find_receptionist_signals(lead, base)
            except Exception:
                pass  # same rule as below - a miss just leaves the fields blank

        try:
            html = self._search(f"{base} facebook instagram")
            if html:
                self._find_socials(lead, html)
                self._find_email(lead, html)
                if not lead.phone:
                    self._find_phone(lead, html)

            # Second pass only if the first left the valuable fields empty
            needs_more = not lead.email or (not lead.facebook and not lead.instagram)
            if needs_more:
                html2 = self._search(f"{base} contact email phone")
                if html2:
                    self._find_socials(lead, html2)
                    self._find_email(lead, html2)
                    if not lead.phone:
                        self._find_phone(lead, html2)
        except Exception:
            pass  # enrichment is a bonus; never let it sink a lead

        return lead

    # ---------------------------------------------------------------- batch
    def enrich_all(
        self,
        leads: list[Lead],
        workers: int = 3,
        progress: Callable[[str, float], None] | None = None,
        should_stop: Callable[[], bool] | None = None,
        receptionist: bool = False,
    ) -> None:
        total = len(leads)
        if not total:
            return
        done = 0

        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futures = {pool.submit(self.enrich, lead, receptionist): lead for lead in leads}
            for future in as_completed(futures):
                done += 1
                lead = futures[future]
                try:
                    future.result()
                except Exception:
                    pass
                if progress:
                    progress(f"Looking up contacts ({done}/{total}) - {lead.name}", done / total)
                if should_stop and should_stop():
                    for pending in futures:
                        pending.cancel()
                    break
