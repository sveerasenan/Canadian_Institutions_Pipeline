"""
processing/enrichment.py – Website crawling for contact enrichment.

For each institution with a website URL, this module:
1. Checks robots.txt compliance.
2. Crawls up to 3 pages: the homepage, a "contact" page, and an "about/team" page.
3. Extracts: contact person name, designation, direct email, phone, Facebook URL.
4. Normalises phone numbers, separates extension.
5. Respects CRAWL_DELAY between requests to the same domain.
"""
from __future__ import annotations

import logging
import re
import sys
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

from api.cache import get_cached, set_cached
from config import (
    CRAWL_DELAY,
    CRAWL_MAX_RETRIES,
    CRAWL_MAX_WORKERS,
    CRAWL_TIMEOUT,
    USER_AGENT,
    WIKIPEDIA_API_URL,
)
from models import Institution

logger = logging.getLogger(__name__)

_WIKIDATA_API_URL = "https://www.wikidata.org/w/api.php"

# ─────────────────────────────────────────────────────────────────────────────
# Regex patterns
# ─────────────────────────────────────────────────────────────────────────────

_EMAIL_RE = re.compile(
    r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}"
)

# Space-obfuscated email (e.g. "info @ bccns.com" with spaces around @)
_SPACED_EMAIL_RE = re.compile(
    r"[a-zA-Z0-9._%+\-]+\s+@\s+[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}"
)

_PHONE_RE = re.compile(
    r"(\+?1[\s.\-]?)?(\(?\d{3}\)?[\s.\-]?\d{3}[\s.\-]?\d{4})"
    r"(?:[\s,]*(?:ext\.|ext|x\.?)\s*(\d{1,5}))?"
    , re.IGNORECASE,
)

_FACEBOOK_RE = re.compile(
    r"(?:https?://|//)?(?:www\.)?facebook\.com(?:/[A-Za-z0-9._\-/]*)?",
    re.IGNORECASE,
)

# Designation keywords to search for in surrounding text
_DESIGNATION_KEYWORDS = [
    "Executive Director & CEO",
    "Co-Executive Director",
    "Executive Director",
    "Executive Vice President",
    "President & CEO",
    "Vice-President & CEO",
    "Vice President",
    "Vice-President",
    "Vice Chair",
    "Vice-Chair",
    "Board Chair",
    "Board Member",
    "Board Director",
    "General Manager",
    "Director",
    "Curator",
    "President",
    "CEO",
    "CFO",
    "COO",
    "Manager",
    "Archivist",
    "Librarian",
    "Coordinator",
    "Administrator",
    "Treasurer",
    "Secretary",
    "Chair",
    "Head of",
    "Chief",
]

# Generic/departmental email prefixes that are NOT personal contact addresses
_GENERIC_EMAIL_RE = re.compile(
    r"^(info|contact|hello|admin|mail|team|office|reception|general|"
    r"enquiries?|inquiries?|webmaster|support|service|noreply|no-reply|"
    r"museum|gallery|archives?|curator|archivist|volunteer|events?|tours?|tickets?|"
    r"education|membership|donate|donations?|media|press|booking|bookings?|help)\b",
    re.IGNORECASE,
)


def _is_generic_email(email: str) -> bool:
    """Return True if the email local-part looks like a generic/dept address."""
    local = email.split("@")[0]
    return bool(_GENERIC_EMAIL_RE.match(local))

# Page URL fragments that indicate contact / about / team pages
_CONTACT_HINTS = ["contact", "contactus", "contact-us", "contact_us"]
_ABOUT_HINTS = ["about", "team", "staff", "people", "leadership", "who-we-are"]

# ── Social media patterns ──────────────────────────────────────────────────
_INSTAGRAM_RE = re.compile(
    r"instagram\.com/([A-Za-z0-9._]+(?:/[A-Za-z0-9._]+)?)", re.IGNORECASE
)
_TWITTER_RE = re.compile(
    r"(?:twitter|x)\.com/([A-Za-z0-9_]+)", re.IGNORECASE
)
_YOUTUBE_RE = re.compile(
    r"youtube\.com/(?:c/|channel/|user/|@)?([A-Za-z0-9_\-]+)", re.IGNORECASE
)

# Canadian postal code in context → used for address extraction
_CA_POSTAL_RE = re.compile(
    r"[A-Z]\d[A-Z]\s?\d[A-Z]\d", re.IGNORECASE
)

# Exclude generic YouTube URL path segments that are not channel names
_YT_IGNORES = {"watch", "results", "embed", "shorts", "playlist", "feed"}

# ─────────────────────────────────────────────────────────────────────────────
# Per-domain rate limiting state
# ─────────────────────────────────────────────────────────────────────────────

_last_request: dict[str, float] = defaultdict(float)
_throttle_lock = threading.Lock()


def _throttle(url: str) -> None:
    domain = urlparse(url).netloc
    domain_delay = CRAWL_DELAY
    if domain.endswith("newfoundlandlabrador.com"):
        domain_delay = max(CRAWL_DELAY, 3.0)
    with _throttle_lock:
        elapsed = time.time() - _last_request[domain]
        if elapsed < domain_delay:
            time.sleep(domain_delay - elapsed)
        _last_request[domain] = time.time()


# ─────────────────────────────────────────────────────────────────────────────
# robots.txt
# ─────────────────────────────────────────────────────────────────────────────

_robots_cache: dict[str, RobotFileParser] = {}
_robots_lock = threading.Lock()
_travel_mb_index_lock = threading.Lock()
_travel_mb_museum_index: dict[str, str] | None = None


def _can_fetch(url: str, client: httpx.Client | None = None) -> bool:
    """Return True if robots.txt permits crawling *url*.
    
    Note: Uses manual fetch + parse() instead of RobotFileParser.read() 
    to avoid parsing bugs in urllib.robotparser.
    """
    parsed = urlparse(url)
    base = f"{parsed.scheme}://{parsed.netloc}"
    robots_url = urljoin(base, "/robots.txt")

    with _robots_lock:
        if base not in _robots_cache:
            rp = RobotFileParser()
            try:
                # Fetch robots.txt manually using httpx (avoids bugs in rp.read())
                _client = client if client else httpx.Client(timeout=10)
                try:
                    response = _client.get(robots_url, follow_redirects=True)
                    if response.status_code == 200:
                        # Use parse() with splitlines() for correct parsing
                        rp.parse(response.text.splitlines())
                    else:
                        # No robots.txt or error = allow all
                        rp.parse([])
                finally:
                    if client is None:
                        _client.close()
            except Exception:  # noqa: BLE001
                # If robots.txt can't be fetched, assume allowed (empty rules = allow all)
                rp.parse([])
            _robots_cache[base] = rp
        rp_cached = _robots_cache[base]

    return rp_cached.can_fetch(USER_AGENT, url)


class _RenderedSession:
    """Reusable Playwright browser session for rendered fetches."""

    def __init__(self) -> None:
        self._available = False
        self._playwright = None
        self._browser = None
        self._TimeoutError = Exception

        try:
            from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
            from playwright.sync_api import sync_playwright

            self._sync_playwright = sync_playwright
            self._TimeoutError = PlaywrightTimeoutError
            self._available = True
        except Exception:  # noqa: BLE001
            self._available = False

    def _ensure_started(self) -> bool:
        if not self._available:
            return False
        if self._browser is not None and self._playwright is not None:
            return True
        try:
            self._playwright = self._sync_playwright().start()
            self._browser = self._playwright.chromium.launch(headless=True)
            return True
        except NotImplementedError:
            # Known issue: Python 3.13 on Windows has Playwright asyncio subprocess limitations
            logger.warning(
                "Playwright rendering unavailable (Python 3.13 Windows limitation). "
                "Enrichment will continue with HTTP-only fetching."
            )
            self._available = False
            self.close()
            return False
        except Exception as e:  # noqa: BLE001
            logger.debug(f"Playwright browser failed to start: {type(e).__name__}: {e}")
            self.close()
            return False

    def fetch(self, url: str) -> str | None:
        if not self._ensure_started():
            return None

        if not _can_fetch(url):
            logger.debug("robots.txt disallows rendered fetch: %s", url)
            return None

        _throttle(url)
        timeout_ms = max(10_000, int(CRAWL_TIMEOUT * 1_000))
        page = None
        try:
            page = self._browser.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            try:
                page.wait_for_load_state("networkidle", timeout=timeout_ms)
            except self._TimeoutError:
                logger.debug("networkidle timeout for %s; using current DOM snapshot", url)
            return page.content()
        except Exception as exc:  # noqa: BLE001
            logger.debug("Rendered fetch failed for %s: %s", url, exc)
            return None
        finally:
            if page is not None:
                try:
                    page.close()
                except Exception:  # noqa: BLE001
                    pass

    def fetch_click_views(self, base_url: str) -> list[str]:
        if not self._ensure_started():
            return []
        if not _can_fetch(base_url):
            return []

        _throttle(base_url)
        timeout_ms = max(10_000, int(CRAWL_TIMEOUT * 1_000))
        snapshots: list[str] = []
        seen_signals: set[tuple[int, int]] = set()
        click_labels = ["Contact Us", "Contact", "About", "Team", "Staff", "Leadership"]

        page = None
        try:
            page = self._browser.new_page()
            page.goto(base_url, wait_until="domcontentloaded", timeout=timeout_ms)
            try:
                page.wait_for_load_state("networkidle", timeout=timeout_ms)
            except self._TimeoutError:
                pass

            home_html = page.content()
            sig = _html_signal(home_html)
            seen_signals.add(sig)
            snapshots.append(home_html)

            for label in click_labels:
                clicked = False
                for selector in (
                    f"a:has-text('{label}')",
                    f"button:has-text('{label}')",
                    f"text={label}",
                ):
                    try:
                        locator = page.locator(selector).first
                        if locator.count() == 0:
                            continue
                        locator.click(timeout=4_000, force=True)
                        page.wait_for_timeout(1_200)
                        try:
                            page.wait_for_load_state("networkidle", timeout=5_000)
                        except self._TimeoutError:
                            pass
                        html = page.content()
                        sig = _html_signal(html)
                        if sig not in seen_signals:
                            seen_signals.add(sig)
                            snapshots.append(html)
                        clicked = True
                        break
                    except Exception:  # noqa: BLE001
                        continue

                if not clicked:
                    try:
                        js_clicked = page.evaluate(
                            r"""
                            (needle) => {
                              const norm = (s) => (s || '').toLowerCase().replace(/\s+/g, ' ').trim();
                              const target = norm(needle);
                              const nodes = Array.from(document.querySelectorAll('a,button,div,span,li'));
                              for (const node of nodes) {
                                const txt = norm(node.innerText || node.textContent || '');
                                if (!txt || !txt.includes(target)) continue;
                                const evt = new MouseEvent('click', { bubbles: true, cancelable: true, view: window });
                                node.dispatchEvent(evt);
                                return true;
                              }
                              return false;
                            }
                            """,
                            label,
                        )
                        if js_clicked:
                            page.wait_for_timeout(1_500)
                            try:
                                page.wait_for_load_state("networkidle", timeout=5_000)
                            except self._TimeoutError:
                                pass
                            html = page.content()
                            sig = _html_signal(html)
                            if sig not in seen_signals:
                                seen_signals.add(sig)
                                snapshots.append(html)
                            clicked = True
                    except Exception:  # noqa: BLE001
                        pass

                if clicked:
                    try:
                        page.goto(base_url, wait_until="domcontentloaded", timeout=timeout_ms)
                        try:
                            page.wait_for_load_state("networkidle", timeout=timeout_ms)
                        except self._TimeoutError:
                            pass
                        page.wait_for_timeout(600)
                    except Exception:  # noqa: BLE001
                        pass

        except Exception as exc:  # noqa: BLE001
            logger.debug("Rendered click-view fetch failed for %s: %s", base_url, exc)
            return []
        finally:
            if page is not None:
                try:
                    page.close()
                except Exception:  # noqa: BLE001
                    pass

        return snapshots

    def close(self) -> None:
        if self._browser is not None:
            try:
                self._browser.close()
            except Exception:  # noqa: BLE001
                pass
            self._browser = None
        if self._playwright is not None:
            try:
                self._playwright.stop()
            except Exception:  # noqa: BLE001
                pass
            self._playwright = None


# ─────────────────────────────────────────────────────────────────────────────
# HTTP fetch helper
# ─────────────────────────────────────────────────────────────────────────────

def _fetch(url: str, client: httpx.Client) -> str | None:
    """Fetch *url* and return HTML text; retries transient failures."""
    if not _can_fetch(url):
        logger.debug("robots.txt disallows: %s", url)
        return None

    transient_statuses = {429, 500, 502, 503, 504}
    attempts = max(1, CRAWL_MAX_RETRIES)

    for attempt in range(1, attempts + 1):
        _throttle(url)
        try:
            resp = client.get(url, follow_redirects=True, timeout=CRAWL_TIMEOUT)
            status = resp.status_code

            if status in transient_statuses:
                if attempt < attempts:
                    backoff = min(10, 2 * attempt)
                    logger.debug(
                        "Transient HTTP %s for %s (attempt %d/%d), retrying in %ss",
                        status,
                        url,
                        attempt,
                        attempts,
                        backoff,
                    )
                    time.sleep(backoff)
                    continue
                logger.debug("Transient HTTP %s for %s (exhausted retries)", status, url)
                return None

            if 400 <= status < 500:
                logger.debug("Non-retriable HTTP %s for %s", status, url)
                return None

            return resp.text

        except (httpx.TimeoutException, httpx.TransportError) as exc:
            if attempt < attempts:
                backoff = min(10, 2 * attempt)
                logger.debug(
                    "Network error for %s (%s) attempt %d/%d, retrying in %ss",
                    url,
                    exc,
                    attempt,
                    attempts,
                    backoff,
                )
                time.sleep(backoff)
                continue
            logger.debug("Fetch failed for %s after %d attempts: %s", url, attempts, exc)
            return None
        except Exception as exc:  # noqa: BLE001
            logger.debug("Fetch failed for %s: %s", url, exc)
            return None

    return None


def _html_signal(html: str) -> tuple[int, int]:
    """Return rough (text_length, anchor_count) signal for HTML richness."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    text_len = len(soup.get_text(separator=" ", strip=True))
    anchor_count = len(soup.find_all("a", href=True))
    return text_len, anchor_count


def _needs_js_render_fallback(html: str) -> bool:
    """Heuristic for SPA shells: tiny visible text or no links."""
    text_len, anchor_count = _html_signal(html)
    return text_len < 200 or anchor_count == 0


def _fetch_rendered(url: str, rendered_session: _RenderedSession | None = None) -> str | None:
    """Best-effort JS-rendered fetch via Playwright (optional dependency).
    
    If rendered_session is None, Playwright is disabled - return None immediately.
    """
    if rendered_session is None:
        return None
    return rendered_session.fetch(url)


def _fetch_rendered_click_views(
    base_url: str,
    rendered_session: _RenderedSession | None = None,
) -> list[str]:
    """Capture SPA subviews by clicking common nav labels (Contact/About/Team).
    
    If rendered_session is None, Playwright is disabled - return empty list.
    """
    if rendered_session is None:
        return []
    return rendered_session.fetch_click_views(base_url)


def _fetch_best_effort(
    url: str,
    client: httpx.Client,
    rendered_session: _RenderedSession | None = None,
) -> str | None:
    """Fetch URL via normal HTTP, with optional JS-rendered fallback for SPA pages."""
    html = _fetch(url, client)
    if html is None:
        return _fetch_rendered(url, rendered_session)

    if not _needs_js_render_fallback(html):
        return html

    rendered = _fetch_rendered(url, rendered_session)
    if not rendered:
        return html

    rendered_text_len, rendered_anchors = _html_signal(rendered)
    html_text_len, html_anchors = _html_signal(html)
    if (rendered_text_len > html_text_len + 100) or (rendered_anchors > html_anchors):
        return rendered
    return html


# ─────────────────────────────────────────────────────────────────────────────
# Extraction helpers
# ─────────────────────────────────────────────────────────────────────────────

def _decode_rot13_enc_email(encoded: str) -> str | None:
    """Decode a WordPress Email Encoder plugin email from a data-enc-email attribute.

    The plugin ROT13-encodes the address and replaces '@' with '[at]'.
    Example: 'vasb[at]rknzcyr.pn' → 'info@example.ca'
    """
    import codecs
    try:
        decoded = codecs.decode(encoded.replace("[at]", "@"), "rot_13")
        return decoded if _EMAIL_RE.fullmatch(decoded) else None
    except Exception:  # noqa: BLE001
        return None


_URI_ENC_SCRIPT_RE = re.compile(
    r'decodeURIComponent\("([0-9A-Fa-f%]+)"\)',
    re.IGNORECASE,
)


def _extract_uri_encoded_emails(html: str) -> list[str]:
    """Extract emails hidden inside inline <script> decodeURIComponent('...') calls.

    WordPress Email Encoder embeds the real address as a percent-encoded string
    evaluated at runtime, e.g.:
        eval(decodeURIComponent("%27info%40example.ca%27"))
    """
    from urllib.parse import unquote
    results: list[str] = []
    for m in _URI_ENC_SCRIPT_RE.finditer(html):
        try:
            decoded = unquote(m.group(1)).strip("'\"")
            if _EMAIL_RE.fullmatch(decoded):
                results.append(decoded)
        except Exception:  # noqa: BLE001
            pass
    return results


def _decode_cloudflare_email(encoded: str) -> str | None:
    """Decode CloudFlare-protected email from data-cfemail attribute.
    
    CloudFlare uses a simple XOR cipher where the first byte is the key.
    """
    try:
        # Convert hex string to bytes
        encoded_bytes = bytes.fromhex(encoded)
        if len(encoded_bytes) < 2:
            return None
        
        # First byte is the XOR key
        key = encoded_bytes[0]
        
        # Decode each subsequent byte by XORing with the key
        decoded = ''.join(chr(byte ^ key) for byte in encoded_bytes[1:])
        
        # Validate it looks like an email
        if '@' in decoded and '.' in decoded:
            return decoded
        return None
    except Exception:  # noqa: BLE001
        return None


def _extract_emails(text: str) -> list[str]:
    return list(dict.fromkeys(_EMAIL_RE.findall(text)))


def _extract_emails_from_pages(pages_html: list[str]) -> list[str]:
    """Extract emails from plain text, mailto hrefs, CloudFlare data-cfemail,
    WordPress Email Encoder data-enc-email, and inline decodeURIComponent scripts."""
    seen: dict[str, None] = {}
    for html in pages_html:
        soup = BeautifulSoup(html, "html.parser")
        # 1. plain text scan
        for e in _EMAIL_RE.findall(soup.get_text(separator="\n")):
            seen[e] = None
        # 2. mailto href scan
        for a in soup.find_all("a", href=True):
            href = str(a["href"]).strip()
            if href.lower().startswith("mailto:"):
                email = href[7:].split("?")[0].strip()
                if email and _EMAIL_RE.fullmatch(email):
                    seen[email] = None
        # 3. CloudFlare-protected emails (data-cfemail XOR cipher)
        for tag in soup.find_all(attrs={"data-cfemail": True}):
            encoded = tag["data-cfemail"]
            decoded = _decode_cloudflare_email(encoded)
            if decoded and _EMAIL_RE.fullmatch(decoded):
                seen[decoded] = None
        # 4. WordPress Email Encoder plugin (data-enc-email, ROT13+[at])
        for tag in soup.find_all(attrs={"data-enc-email": True}):
            decoded = _decode_rot13_enc_email(str(tag["data-enc-email"]))
            if decoded:
                seen[decoded] = None
        # 5. WordPress Email Encoder inline script (decodeURIComponent percent-encoding)
        for decoded in _extract_uri_encoded_emails(html):
            seen[decoded] = None
        # 6. Space-obfuscated email (e.g. "info @ bccns.com")
        page_text = soup.get_text(separator="\n")
        for m in _SPACED_EMAIL_RE.finditer(page_text):
            email = re.sub(r"\s+", "", m.group(0))
            if _EMAIL_RE.fullmatch(email):
                seen[email] = None
    return list(seen)


def _extract_phones(text: str) -> list[tuple[str, str]]:
    """Return list of (number, extension) tuples."""
    results = []
    for m in _PHONE_RE.finditer(text):
        full = m.group(2)
        ext = m.group(3) or ""
        # Normalise: digits only, then format as (XXX) XXX-XXXX
        digits = re.sub(r"\D", "", full)
        if len(digits) == 10:
            formatted = f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
        elif len(digits) == 11 and digits[0] == "1":
            formatted = f"({digits[1:4]}) {digits[4:7]}-{digits[7:]}"
        else:
            formatted = full
        results.append((formatted, ext.strip()))
    return results


def _extract_phones_with_names(text: str) -> list[tuple[str, str, str, str]]:
    """
    Extract phone numbers with associated person names.
    Returns list of (first_name, last_name, phone, extension) tuples.
    
    Looks for patterns like:
    - "John Smith (204) 555-1234"
    - "Jane Doe - (204) 555-1234"  
    - "(204) 555-1234 - John Smith"
    """
    results = []
    lines = text.splitlines()
    
    # Pattern: Name followed by phone on same line or next line
    # Try each line and look ahead one line
    for i, line in enumerate(lines):
        line_text = line.strip()
        if not line_text:
            continue
            
        # Check if this line has a phone number
        phone_matches = list(_PHONE_RE.finditer(line_text))
        if phone_matches:
            # Extract phone from this line
            for m in phone_matches:
                full = m.group(2)
                ext = m.group(3) or ""
                digits = re.sub(r"\D", "", full)
                if len(digits) == 10:
                    formatted = f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
                elif len(digits) == 11 and digits[0] == "1":
                    formatted = f"({digits[1:4]}) {digits[4:7]}-{digits[7:]}"
                else:
                    formatted = full
                
                # Look for name before phone on same line
                before_phone = line_text[:m.start()].strip()
                # Remove common prefixes
                before_phone = re.sub(r'^(phone|tel|call|contact)[\s:]*', '', before_phone, flags=re.IGNORECASE)
                name_match = re.search(r'([A-Z][a-z]+(?:-[A-Z][a-z]+)?)\s+([A-Z][A-Za-z\-\']+)(?:\s+[-–—:])?$', before_phone)
                
                if name_match:
                    first = name_match.group(1).strip()
                    last = name_match.group(2).strip()
                    results.append((first, last, formatted, ext.strip()))
                    continue
                
                # Look for name after phone on same line
                after_phone = line_text[m.end():].strip()
                after_phone = re.sub(r'^[-–—:]\s*', '', after_phone)
                name_match = re.search(r'^([A-Z][a-z]+(?:-[A-Z][a-z]+)?)\s+([A-Z][A-Za-z\-\']+)', after_phone)
                
                if name_match:
                    first = name_match.group(1).strip()
                    last = name_match.group(2).strip()
                    results.append((first, last, formatted, ext.strip()))
                    continue
                
                # Look at previous line for name
                if i > 0:
                    prev_line = lines[i-1].strip()
                    name_match = re.search(r'([A-Z][a-z]+(?:-[A-Z][a-z]+)?)\s+([A-Z][A-Za-z\-\']+)\s*$', prev_line)
                    if name_match:
                        first = name_match.group(1).strip()
                        last = name_match.group(2).strip()
                        results.append((first, last, formatted, ext.strip()))
    
    # Deduplicate by phone number (keep first occurrence)
    seen_phones = set()
    unique_results = []
    for first, last, phone, ext in results:
        if phone not in seen_phones:
            seen_phones.add(phone)
            unique_results.append((first, last, phone, ext))
    
    return unique_results


def _extract_facebook(text: str) -> str:
    """Extract museum-specific Facebook URL, filtering out generic/directory pages."""
    # Find all Facebook URLs
    all_matches = _FACEBOOK_RE.findall(text)
    if not all_matches:
        return ""
    
    # Filter out generic pages (Travel Manitoba, facebook.com/sharer, etc.)
    generic_patterns = [
        "/travelmanitoba",
        "/sharer/",
        "/dialog/",
        "/plugins/",
        "facebook.com/$",
        "facebook.com$",
    ]
    
    candidates = []
    for match in all_matches:
        normalized = _normalize_facebook_url(match)
        if not normalized:
            continue
        low = normalized.lower()
        # Skip if it matches generic patterns
        if any(pattern in low for pattern in generic_patterns):
            continue
        candidates.append(normalized)
    
    # Return first non-generic match, or empty if none found
    return candidates[0] if candidates else ""


def _normalize_facebook_url(value: str) -> str:
    """Normalize facebook URL variants (protocol-relative / no scheme)."""
    if not value:
        return ""
    url = value.strip().strip("\"'()[]{}<>")
    low = url.lower()
    if "facebook.com/" not in low:
        return ""
    if low.startswith("//"):
        url = "https:" + url
    elif low.startswith("www.facebook.com") or low.startswith("facebook.com"):
        url = "https://" + url
    return url.rstrip("/ ")


def _find_hash_routes(base_url: str, html: str, *, max_routes: int = 4) -> list[str]:
    """Extract likely SPA hash-route URLs (RecordPlace) and rank by contact-ish context."""
    if not html:
        return []

    source = html.replace("\\/", "/") if "\\/" in html else html
    matches = list(re.finditer(r"RecordPlace:record:\d{8,}", source, re.IGNORECASE))
    if not matches:
        return []

    ranked: list[tuple[int, int, str]] = []
    seen: set[str] = set()
    for idx, m in enumerate(matches):
        token = m.group(0)
        if token.lower() in seen:
            continue
        seen.add(token.lower())
        lo = max(0, m.start() - 180)
        hi = min(len(source), m.end() + 180)
        ctx = source[lo:hi].lower()

        score = 0
        if "contact" in ctx:
            score += 5
        if any(w in ctx for w in ("about", "team", "staff", "people", "leadership")):
            score += 3
        if any(w in ctx for w in ("email", "officer", "board", "facebook")):
            score += 1

        ranked.append((score, idx, token))

    ranked.sort(key=lambda x: (-x[0], x[1]))
    routes: list[str] = []
    for _score, _idx, token in ranked[:max_routes]:
        routes.append(f"{base_url}#{token}")
    return routes


def _candidate_website_urls(url: str) -> list[str]:
    """Return prioritized homepage candidates for legacy/parameterized URLs."""
    if not url:
        return []

    parsed = urlparse(url)
    base = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else ""
    candidates: list[str] = [url]

    # Old CMS deep links (query/index.php) often point to stale pages.
    # Try cleaner domain variants that may host the current site.
    if base and (parsed.query or "index.php" in parsed.path.lower()):
        candidates.extend([
            urljoin(base, "/wp/"),
            urljoin(base, "/"),
        ])
        
        # Also try www variant if not already present (or without www if present)
        if parsed.netloc:
            if parsed.netloc.startswith("www."):
                # Try without www
                alt_netloc = parsed.netloc[4:]
                alt_base = f"{parsed.scheme}://{alt_netloc}"
                candidates.extend([
                    urljoin(alt_base, "/wp/"),
                    urljoin(alt_base, "/"),
                ])
            else:
                # Try with www
                alt_netloc = f"www.{parsed.netloc}"
                alt_base = f"{parsed.scheme}://{alt_netloc}"
                candidates.extend([
                    urljoin(alt_base, "/wp/"),
                    urljoin(alt_base, "/"),
                ])

    # De-duplicate preserving order
    seen: set[str] = set()
    deduped: list[str] = []
    for candidate in candidates:
        key = candidate.rstrip("/")
        if key in seen:
            continue
        seen.add(key)
        deduped.append(candidate)
    return deduped


def _slugify_name(value: str) -> str:
    """Convert museum name to URL slug format used by Travel Manitoba.
    
    Special handling for initials: "J.A.V. David" -> "jav-david" not "j-a-v-david"
    """
    # First, collapse initials with periods: "J.A.V." -> "JAV"
    value = re.sub(r"([A-Z])\.(?=[A-Z]\.)", r"\1", value)  # J.A.V. -> JAV.
    value = re.sub(r"([A-Z])\.$", r"\1", value)            # Remove trailing period from JAV.
    
    # Now slugify normally
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return re.sub(r"-+", "-", slug)


def _travel_manitoba_slug_variations(museum_name: str) -> list[str]:
    """Generate slug candidates for Travel Manitoba directory URLs."""
    slug_variations: list[str] = []

    # Full name slug
    slug = _slugify_name(museum_name)
    if slug:
        slug_variations.append(slug)

        # Try common organizational suffixes (Travel Manitoba often adds these)
        for suffix in ["-inc", "-museum", "-foundation", "-society", "-centre", "-center", "-association"]:
            slug_variations.append(slug + suffix)

    # Try removing first word (often a location)
    words = museum_name.strip().split()
    if len(words) > 1:
        slug_variations.append(_slugify_name(" ".join(words[1:])))

    # Try removing location-like prefixes and collapsing spaces in compound words
    if len(words) >= 2:
        for skip in [1, 2]:
            if len(words) > skip + 1:
                remaining_words = words[skip:]
                if len(remaining_words) >= 3:
                    collapsed_first_two = remaining_words[0] + remaining_words[1]
                    rest = " ".join(remaining_words[2:])
                    slug_variations.append(_slugify_name(f"{collapsed_first_two} {rest}"))

                remaining = " ".join(remaining_words)
                collapsed = re.sub(r"\s+", "", remaining)
                slug_variations.append(_slugify_name(collapsed))

    # De-duplicate preserving order
    deduped: list[str] = []
    seen: set[str] = set()
    for s in slug_variations:
        if not s or s in seen:
            continue
        seen.add(s)
        deduped.append(s)
    return deduped


def _build_travel_manitoba_museum_index(
    client: httpx.Client,
    rendered_session: _RenderedSession | None = None,
) -> dict[str, str]:
    """Build slug->directory URL index from paginated Travel Manitoba museums list."""
    start_url = "https://www.travelmanitoba.com/things-to-do/arts-culture/museums/"
    queue: list[str] = [start_url]
    seen_pages: set[str] = set()
    index: dict[str, str] = {}
    max_pages = 30

    while queue and len(seen_pages) < max_pages:
        page_url = queue.pop(0)
        if page_url in seen_pages:
            continue
        seen_pages.add(page_url)

        html = _fetch_best_effort(page_url, client, rendered_session)
        if not html:
            continue

        soup = BeautifulSoup(html, "html.parser")

        for a in soup.find_all("a", href=True):
            href = urljoin(page_url, str(a["href"]).strip())
            parsed = urlparse(href)
            path = parsed.path or ""

            m = re.search(r"/directory/([^/?#]+)/?", path)
            if m:
                slug = m.group(1).strip().lower()
                if slug:
                    canonical = href.split("#", 1)[0].split("?", 1)[0]
                    if not canonical.endswith("/"):
                        canonical = canonical + "/"
                    index[slug] = canonical
                continue

            is_museum_listing_page = (
                "travelmanitoba.com" in (parsed.netloc or "").lower()
                and "/things-to-do/arts-culture/museums" in path
            )
            if is_museum_listing_page:
                canonical_page = href.split("#", 1)[0].split("?", 1)[0]
                if canonical_page not in seen_pages and canonical_page not in queue:
                    queue.append(canonical_page)

    logger.debug("Travel Manitoba museum index built: %d entries from %d pages", len(index), len(seen_pages))
    return index


def _get_travel_manitoba_museum_index(
    client: httpx.Client,
    rendered_session: _RenderedSession | None = None,
) -> dict[str, str]:
    global _travel_mb_museum_index
    with _travel_mb_index_lock:
        if _travel_mb_museum_index is None:
            _travel_mb_museum_index = _build_travel_manitoba_museum_index(client, rendered_session)
        return _travel_mb_museum_index


def _travel_manitoba_cache_key(museum_name: str) -> str:
    normalized = re.sub(r"\s+", " ", museum_name.strip().lower())
    return f"travel_manitoba::{normalized}"


def _get_cached_travel_manitoba_discovery(
    museum_name: str,
) -> tuple[str, str | None, str] | None:
    cached = get_cached(_travel_manitoba_cache_key(museum_name))
    if not cached or not isinstance(cached, list) or not cached:
        return None

    first = cached[0]
    if not isinstance(first, dict):
        return None

    return (
        str(first.get("best_url") or ""),
        first.get("cached_html"),
        str(first.get("facebook_url") or ""),
    )


def _set_cached_travel_manitoba_discovery(
    museum_name: str,
    best_url: str,
    cached_html: str | None,
    facebook_url: str,
) -> None:
    set_cached(
        _travel_manitoba_cache_key(museum_name),
        [
            {
                "best_url": best_url,
                "cached_html": cached_html,
                "facebook_url": facebook_url,
            }
        ],
    )


def _discover_from_travel_manitoba(
    museum_name: str,
    client: httpx.Client,
    rendered_session: _RenderedSession | None = None,
) -> tuple[str, str | None, str]:
    """Return (best_url, cached_html, facebook_url) from Travel Manitoba directory.
    
    Returns:
        best_url: External website URL if found, or directory URL as fallback
        cached_html: HTML of Travel Manitoba page (for fallback enrichment)
        facebook_url: Museum's Facebook URL if found on the directory page
    """
    cached_result = _get_cached_travel_manitoba_discovery(museum_name)
    if cached_result is not None:
        logger.debug("Travel Manitoba cache hit for '%s'", museum_name)
        return cached_result

    # Generate multiple slug variations to handle inconsistent naming
    slug_variations = _travel_manitoba_slug_variations(museum_name)
    
    # Debug: log all slug variations
    logger.debug("Travel Manitoba slug variations for '%s': %s", museum_name, slug_variations)
    
    # Try indexed discovery from paginated museums list first.
    indexed_url = ""
    try:
        index = _get_travel_manitoba_museum_index(client, rendered_session)
        compact_index: dict[str, str] = {
            re.sub(r"-", "", slug): url for slug, url in index.items()
        }
        for slug_try in slug_variations:
            indexed_url = index.get(slug_try, "")
            if indexed_url:
                break
            indexed_url = compact_index.get(re.sub(r"-", "", slug_try), "")
            if indexed_url:
                break
        if not indexed_url:
            logger.debug("Travel Manitoba index miss for '%s'; skipping brute-force 404 probes", museum_name)
            _set_cached_travel_manitoba_discovery(museum_name, "", None, "")
            return "", None, ""
    except Exception as exc:  # noqa: BLE001
        logger.debug("Travel Manitoba index unavailable (%s); falling back to slug probes", exc)

    # Try searching Travel Manitoba directory with indexed URL or slug fallback
    directory_url = ""
    html = None

    if indexed_url:
        logger.debug("Trying Travel Manitoba indexed URL for '%s': %s", museum_name, indexed_url)
        html = _fetch_best_effort(indexed_url, client, rendered_session)
        if html:
            directory_url = indexed_url
        else:
            logger.debug("Indexed Travel Manitoba URL fetch failed: %s", indexed_url)

    if not html:
        for slug_try in slug_variations:
            if not slug_try:
                continue
            url_try = f"https://www.travelmanitoba.com/directory/{slug_try}/"
            logger.debug("Trying Travel Manitoba URL for '%s': %s", museum_name, url_try)
            html_try = _fetch_best_effort(url_try, client, rendered_session)
            if html_try:
                directory_url = url_try
                html = html_try
                logger.debug("Travel Manitoba found with slug '%s' for '%s'", slug_try, museum_name)
                break
            else:
                logger.debug("Travel Manitoba URL not found: %s", url_try)
    
    if not html:
        logger.debug("No Travel Manitoba page found for '%s' after trying %d slug variations", museum_name, len(slug_variations))
        _set_cached_travel_manitoba_discovery(museum_name, "", None, "")
        return "", None, ""

    # Extract Facebook URL from directory page (filter out Travel Manitoba's generic page)
    facebook_url = _extract_facebook(html)

    soup = BeautifulSoup(html, "html.parser")
    # Score external links, preferring ones labeled as website/visit.
    ranked: list[tuple[int, str]] = []
    for a in soup.find_all("a", href=True):
        href_raw = str(a["href"]).strip()
        href = urljoin(directory_url, href_raw)
        low = href.lower()
        if not low.startswith(("http://", "https://")):
            continue
        if "travelmanitoba.com" in low:
            continue
        if "manito.ba" in low:
            continue
        if any(s in low for s in ("facebook.com", "instagram.com", "twitter.com", "x.com", "youtube.com")):
            continue

        text = a.get_text(separator=" ", strip=True).lower()
        if not any(k in text for k in ("website", "visit website", "official website", "visit site")):
            continue
        score = 5
        if any(k in low for k in ("museum", "archives", "heritage")):
            score += 1
        ranked.append((score, href))

    if ranked:
        ranked.sort(key=lambda x: x[0], reverse=True)
        best_url = ranked[0][1]
        _set_cached_travel_manitoba_discovery(museum_name, best_url, None, facebook_url)
        return best_url, None, facebook_url

    # Fallback to directory page itself when no external website link is exposed.
    _set_cached_travel_manitoba_discovery(museum_name, directory_url, html, facebook_url)
    return directory_url, html, facebook_url


def _discover_from_wikipedia(
    museum_name: str,
    province: str,
    client: httpx.Client,
) -> str:
    """Best-effort official website discovery via Wikipedia + Wikidata (P856)."""
    def _is_official_candidate(url: str) -> bool:
        low = url.lower()
        if not low.startswith(("http://", "https://")):
            return False

        parsed = urlparse(low)
        path = parsed.path or ""

        # Exclude known reference/data portals that are not institution websites.
        # Example false positive observed: Statistics Canada census table URLs.
        if any(s in low for s in (
            "statcan.gc.ca",
            "statisticscanada",
            "/t1/tbl1/",
            "tv.action?pid=",
            "&geocode=",
        )):
            return False

        # Exclude direct document links and government bulletin pages that often
        # contain generic ministry contacts rather than institution contacts.
        if path.endswith((".pdf", ".doc", ".docx", ".xls", ".xlsx")):
            return False
        if any(s in path for s in ("/department-update", "/department-update/", "/files/")):
            return False
        if parsed.netloc.endswith("gov.nl.ca") and any(s in path for s in ("/department", "/news", "/updates")):
            return False

        skip_domains_local = (
            "wikipedia.org",
            "wikimedia.org",
            "wikidata.org",
            "toolforge.org",
            "geohack",
            "web.archive.org",
            "facebook.com",
            "instagram.com",
            "twitter.com",
            "x.com",
            "youtube.com",
            "tiktok.com",
            "travelmanitoba.com",
            "pinterest.com",
            "wa.me",
        )
        return not any(d in low for d in skip_domains_local)

    search_query = f'"{museum_name}" {province} museum'

    try:
        resp = client.get(
            WIKIPEDIA_API_URL,
            params={
                "action": "query",
                "list": "search",
                "srsearch": search_query,
                "srlimit": "5",
                "format": "json",
            },
            timeout=20,
        )
        resp.raise_for_status()
        search_items = resp.json().get("query", {}).get("search", [])
    except Exception:  # noqa: BLE001
        return ""

    def _from_wikidata(item_id: str) -> str:
        try:
            wd_resp = client.get(
                _WIKIDATA_API_URL,
                params={
                    "action": "wbgetentities",
                    "ids": item_id,
                    "props": "claims",
                    "format": "json",
                },
                timeout=20,
            )
            wd_resp.raise_for_status()
            claims = (
                wd_resp.json()
                .get("entities", {})
                .get(item_id, {})
                .get("claims", {})
            )
            p856 = claims.get("P856", [])
            for claim in p856:
                value = (
                    claim.get("mainsnak", {})
                    .get("datavalue", {})
                    .get("value")
                )
                if isinstance(value, str) and _is_official_candidate(value):
                    return value
        except Exception:  # noqa: BLE001
            return ""
        return ""

    for item in search_items:
        title = item.get("title", "")
        if not title:
            continue
        try:
            detail_resp = client.get(
                WIKIPEDIA_API_URL,
                params={
                    "action": "query",
                    "titles": title,
                    "prop": "extlinks|pageprops",
                    "ellimit": "50",
                    "redirects": "1",
                    "format": "json",
                },
                timeout=20,
            )
            detail_resp.raise_for_status()
            pages = detail_resp.json().get("query", {}).get("pages", {})
            page = next(iter(pages.values()), {}) if pages else {}

            for ext in page.get("extlinks", []):
                href = ext.get("*", "")
                if _is_official_candidate(href):
                    return href

            wikibase_item = page.get("pageprops", {}).get("wikibase_item", "")
            if wikibase_item:
                candidate = _from_wikidata(wikibase_item)
                if candidate:
                    return candidate
        except Exception:  # noqa: BLE001
            continue

    return ""


def _extract_social_links(pages_html: list[str]) -> dict[str, str]:
    """Return {facebook, instagram, twitter, youtube} from crawled pages."""
    result = {"facebook": "", "instagram": "", "twitter": "", "youtube": ""}
    for html in pages_html:
        soup = BeautifulSoup(html, "html.parser")
        for a in soup.find_all("a", href=True):
            href: str = a["href"]
            if not result["facebook"]:
                m = _FACEBOOK_RE.search(href)
                if m:
                    result["facebook"] = _normalize_facebook_url(m.group(0))
            if not result["instagram"]:
                m = _INSTAGRAM_RE.search(href)
                if m and m.group(1).lower() not in ("p", "explore", "reel", "reels"):
                    result["instagram"] = m.group(1)
            if not result["twitter"]:
                m = _TWITTER_RE.search(href)
                if m and m.group(1).lower() not in ("share", "intent", "home", "i"):
                    result["twitter"] = "@" + m.group(1)
            if not result["youtube"]:
                m = _YOUTUBE_RE.search(href)
                if m and m.group(1).lower() not in _YT_IGNORES:
                    result["youtube"] = m.group(1)

        if not result["facebook"]:
            m = _FACEBOOK_RE.search(html)
            if m:
                result["facebook"] = _normalize_facebook_url(m.group(0))
        if all(result.values()):
            break
    return result


def _extract_address(text: str) -> str:
    """Return the first line containing a Canadian postal code, stripped."""
    for line in text.splitlines():
        stripped = line.strip()
        if _CA_POSTAL_RE.search(stripped) and len(stripped) > 6:
            # Remove leading/trailing punctuation clutter
            return re.sub(r"^[,\s]+|[,\s]+$", "", stripped)
    return ""


def _extract_about(pages_html: list[str]) -> str:
    """Return the meta description, or the first substantial <p> text."""
    # 1. Prefer meta description
    for html in pages_html:
        soup = BeautifulSoup(html, "html.parser")
        meta = soup.find("meta", attrs={"name": "description"})
        if meta:
            content = (meta.get("content") or "").strip()
            if len(content) >= 40:
                return content[:400]
    # 2. Fallback: first paragraph with enough text
    for html in pages_html:
        soup = BeautifulSoup(html, "html.parser")
        for p in soup.find_all("p"):
            txt = p.get_text(separator=" ", strip=True)
            if len(txt) >= 60:
                return txt[:400]
    return ""


def _extract_keywords(pages_html: list[str], inst_name: str, category: str) -> str:
    """Return meta keywords if present, otherwise derive from name + category."""
    for html in pages_html:
        soup = BeautifulSoup(html, "html.parser")
        meta = soup.find("meta", attrs={"name": "keywords"})
        if meta:
            content = (meta.get("content") or "").strip()
            if content:
                return content[:300]
    # Fallback: meaningful words from the institution name + category
    words = [w for w in re.split(r"[\s,]+", inst_name) if len(w) > 3]
    if category:
        words.append(category.lower())
    return ", ".join(dict.fromkeys(words))[:200]


def _hint_matches_segment(hint: str, href_low: str) -> bool:
    """True if *hint* appears as a complete URL path segment.

    Examples:
        hint='team', href='...discovery-centre/team/'  → True
        hint='team', href='...events/team-building/'   → False  (compound word)
        hint='about', href='...about-us/'              → False  (but text fallback catches it)
    """
    return bool(re.search(rf"(?:^|/){re.escape(hint)}(?:/|[?#]|$)", href_low))


def _find_subpage_url(
    soup: BeautifulSoup,
    base_url: str,
    hints: list[str],
    raw_html: str = "",
) -> str | None:
    """Find likely contact/about page links from anchors or raw HTML route strings.

    Scoring (higher wins):
      2 — hint is an exact URL path segment (e.g. /team/ for hint 'team')
      1 — hint appears in the visible anchor text
      0 — hint is a substring anywhere in the href (legacy fallback)
    """
    # 1) Standard anchor scan with priority scoring
    best_score = -1
    best_url: str | None = None

    for a in soup.find_all("a", href=True):
        href_raw = str(a["href"]).strip()
        href_low = href_raw.lower()
        text_low = a.get_text(separator=" ", strip=True).lower()

        for h in hints:
            if _hint_matches_segment(h, href_low):
                score = 2
            elif h in text_low:
                score = 1
            elif h in href_low:
                score = 0
            else:
                continue

            if score > best_score:
                best_score = score
                best_url = urljoin(base_url, href_raw)
            break  # this anchor matched a hint; don't check remaining hints

        if best_score == 2:
            break  # perfect match found; no need to scan more anchors

    if best_score >= 0:
        return best_url

    # 2) Framework fallback: scan raw HTML for URL-like route strings
    #    Handles routes embedded in scripts, JSON blobs, and hash fragments.
    html_sources = [raw_html] if raw_html else []
    if raw_html and "\\/" in raw_html:
        html_sources.append(raw_html.replace("\\/", "/"))

    route_re = re.compile(r"[\"']((?:https?://|/|#)[^\"'<>\s]{1,500})[\"']", re.IGNORECASE)
    for source in html_sources:
        for m in route_re.finditer(source):
            route = m.group(1).strip()
            route_low = route.lower()
            if any(h in route_low for h in hints):
                if route.startswith("#"):
                    return f"{base_url}{route}"
                return urljoin(base_url, route)
    return None


def _extract_all_contacts(text: str) -> list[tuple[str, str, str]]:
    """
    Extract ALL (first_name, last_name, designation) tuples found in *text*.

    Handles four common profile card layouts:
      1. "Designation: First Last"  /  "Designation – First Last"
      2. "First Last, Designation"  /  "First Last – Designation"
      3. "Designation First Last"   (no separator; last name NOT followed by
                                     another Title-case word to avoid role-title
                                     phrases like "Manager Youth Climate Action")
      4. "First Last [words] Designation"  (name-before-designation, no
                                     separator — common on team profile cards)

    Also normalises ALL-CAPS name lines (e.g. "RUSSELL GROSSE") to Title Case
    before matching, and generates candidate pairs by skipping up to 5 blank
    lines so that card layouts like:
        Dov Bercovici
        <blank lines>
        President & CEO
    are correctly joined.
    """
    found: list[tuple[str, str, str]] = []
    seen_pairs: set[tuple[str, str]] = set()

    raw_lines = [
        # Normalise ALL-CAPS lines that look like a 2-4-word person name
        l.title() if (
            l.strip()
            and l.strip() == l.strip().upper()
            and 2 <= len(l.strip().split()) <= 4
            and all(re.match(r'^[A-Z]+$', w) for w in l.strip().split())
        ) else l
        for l in (ll.strip() for ll in text.splitlines())
    ]

    # Build candidate segments:
    #   a) each individual non-blank line
    #   b) pairs of consecutive non-blank lines (even if blank lines sit between
    #      them, up to a gap of MAX_GAP positions)
    MAX_GAP = 8  # allow up to 8 blank lines between name-line and designation-line
    non_blank_idx = [i for i, l in enumerate(raw_lines) if l]

    candidates: list[str] = []
    for i, line in enumerate(raw_lines):
        if line:
            candidates.append(line)

    for pos in range(len(non_blank_idx) - 1):
        i = non_blank_idx[pos]
        j = non_blank_idx[pos + 1]
        if j - i <= MAX_GAP + 1:  # within tolerated gap
            combined = raw_lines[i] + " " + raw_lines[j]
            candidates.append(combined)

    for candidate in candidates:
        for desig in sorted(_DESIGNATION_KEYWORDS, key=len, reverse=True):
            # Pattern 1: Designation: First Last  /  Designation – First Last
            pattern1 = re.compile(
                rf"{re.escape(desig)}\s*[:\-\u2013]\s*([A-Z][a-z]+)\s+([A-Z][A-Za-z\-']+)",
                re.IGNORECASE,
            )
            # Pattern 2: First Last, Designation  /  First Last – Designation
            pattern2 = re.compile(
                rf"([A-Z][a-z]+)\s+([A-Z][A-Za-z\-']+)\s*[,\-\u2013]\s*{re.escape(desig)}",
                re.IGNORECASE,
            )
            # Pattern 3: Designation First Last  (no separator).
            # Stricter negative lookahead: do NOT match when the extracted
            # "last name" is immediately followed by another Title-case word
            # (which would indicate it is part of a multi-word role phrase,
            # e.g. "Manager Youth Climate Action").
            pattern3 = re.compile(
                rf"(?<![A-Za-z]){re.escape(desig)}\s+([A-Z][a-z]+(?:-[A-Z][a-z]+)?)\s+([A-Z][A-Za-z\-']+)(?![ \t][A-Z][a-z]|[A-Za-z])",
                re.IGNORECASE,
            )
            # Pattern 4: First Last [0-2 extra words] Designation  (no separator).
            # Handles profile-card layout where the name appears BEFORE the
            # designation on the same or an adjacent line.
            pattern4 = re.compile(
                rf"([A-Z][a-z]+(?:-[A-Z][a-z]+)?)\s+([A-Z][A-Za-z\-']+)(?:\s+\S+){{0,2}}\s+(?:&\s*)?{re.escape(desig)}(?![A-Za-z])",
                re.IGNORECASE,
            )
            for pat in (pattern1, pattern2, pattern3, pattern4):
                m = pat.search(candidate)
                if m:
                    first = m.group(1).strip()
                    last  = m.group(2).strip()
                    key   = (first.lower(), last.lower())
                    if key not in seen_pairs:
                        seen_pairs.add(key)
                        found.append((first, last, desig))
                    break  # matched a pattern for this designation — stop
            else:
                continue
            break  # matched a designation on this candidate — stop scanning others
    return found


# Words that are not valid person name components — used to filter false positives
# from Pattern 3/4 matches and phone-label name fallbacks.
_INVALID_NAME_WORDS: frozenset[str] = frozenset({
    # common English words
    "of", "the", "a", "an", "and", "or", "for", "to", "in", "on", "at",
    "by", "with", "from", "as", "is", "was", "are", "be", "has", "have",
    "had", "do", "does", "did", "will", "would", "could", "should", "may",
    "might", "must", "can", "this", "that", "these", "those", "it", "its",
    # phone/contact label words (prevent "Toll Free" being used as a name)
    "toll", "free", "phone", "fax", "mobile", "cell", "local", "direct",
    "main", "office", "work", "home", "ext",
    # generic role/topic words that might follow a designation keyword
    "youth", "climate", "action", "project", "human", "science",
    "exhibits", "partnerships", "customer", "international", "relations",
    "resources", "education", "facilities", "development", "services",
    # web/tech infrastructure words (prevent "Google Tag Manager" → Google/Tag)
    "google", "tag", "navigation", "javascript", "analytics", "widget",
    "plugin", "module", "jquery", "bootstrap", "wordpress", "drupal",
    "facebook", "twitter", "instagram", "youtube", "linkedin", "pinterest",
    "search", "menu", "header", "footer", "sidebar", "cookie", "privacy",
    "submit", "form", "button", "input", "label", "select", "option",
    "share", "comment", "reply", "subscribe", "newsletter",
    # verb/instruction words that appear before an email address in prose
    # e.g. "please email us at: curator@...", "contact Christine Hines"
    "please", "email", "contact", "information", "more", "use", "leave",
    "message", "send", "visit", "call", "click", "here", "read", "see",
    "note", "learn", "find", "get", "go", "reach", "questions",
})


def _extract_contact_person(text: str) -> tuple[str, str, str]:
    """
    Return the first valid (first_name, last_name, designation) found, or ("", "", "").
    Filters out common English words and phone-label words that are not actual names.
    """
    contacts = _extract_all_contacts(text)
    for first, last, desig in contacts:
        if first.lower() in _INVALID_NAME_WORDS or last.lower() in _INVALID_NAME_WORDS:
            continue
        return (first, last, desig)

    return ("", "", "")


# ─────────────────────────────────────────────────────────────────────────────
# Facebook email extraction
# ─────────────────────────────────────────────────────────────────────────────

# Email domains that belong to Facebook's own infrastructure — never valid
# contact emails for a museum.
_FB_INFRA_DOMAINS = frozenset({
    "facebook.com", "fb.com", "fbcdn.net", "facebookmail.com",
    "instagram.com", "oculus.com", "meta.com",
})


def _extract_email_from_facebook(
    facebook_url: str,
    client: httpx.Client,
    rendered_session: object | None = None,
) -> str | None:
    """
    Attempt to extract a contact email address from a public Facebook page.

    Facebook often stores partial page data (including emails listed in the
    "Contact Info" section) in the initial HTML payload even for logged-out
    visitors.  We do a best-effort fetch, scan for any email pattern, and
    return the first result that does NOT belong to a Facebook infrastructure
    domain.

    Returns None when no usable email is found or the page cannot be fetched.
    """
    try:
        html = _fetch_best_effort(facebook_url, client, rendered_session)
    except Exception:
        return None
    if not html:
        return None

    emails = _extract_emails_from_pages([html])
    for email in emails:
        domain = email.split("@", 1)[-1].lower().lstrip(".")
        if domain not in _FB_INFRA_DOMAINS:
            return email
    return None


# ─────────────────────────────────────────────────────────────────────────────# Comment helpers
# ────────────────────────────────────────────────────────────────────────────────

def _append_to_comments(inst, note: str) -> None:
    """Append *note* to inst.comments (semicolon-separated, no duplicates)."""
    if not note:
        return
    existing = [p.strip() for p in inst.comments.split(";") if p.strip()]
    if note not in existing:
        existing.append(note)
        inst.comments = "; ".join(existing)


# ────────────────────────────────────────────────────────────────────────────────# Public API
# ─────────────────────────────────────────────────────────────────────────────

def enrich_institution(
    inst: Institution,
    client: httpx.Client,
    province: str = "",
    rendered_session: _RenderedSession | None = None,
    skip_manitoba_travel_scan: bool = False,
) -> Institution:
    """
    Crawl the institution's website (if any) and fill in contact fields.
    Falls back to the Facebook page if no website URL is available.
    Mutates and returns *inst*.
    """
    logger.debug("enrich_institution called for '%s' (province='%s', website_url='%s')", 
                inst.museum_name, province, inst.website_url)
    original_website_url = inst.website_url or ""
    
    pages_html: list[str] = []
    scrape_url = inst.website_url or ""
    seed_homepage_html: str | None = None
    is_manitoba = province.strip().lower() == "manitoba"
    allow_manitoba_additional_url_enrichment = (
        is_manitoba
        and not skip_manitoba_travel_scan
        and not inst.website_url
        and not inst.facebook_url
    )

    if (
        not scrape_url
        and allow_manitoba_additional_url_enrichment
    ):
        logger.debug("No scrape_url for Manitoba institution '%s', calling Travel Manitoba discovery", inst.museum_name)
        discovered_url, discovered_html, discovered_fb = _discover_from_travel_manitoba(
            inst.museum_name,
            client,
            rendered_session,
        )
        if discovered_url:
            scrape_url = discovered_url
            if discovered_html:
                seed_homepage_html = discovered_html
            if not inst.website_url:
                inst.website_url = discovered_url
        if discovered_fb and not inst.facebook_url:
            inst.facebook_url = discovered_fb

    if (not scrape_url) or ("travelmanitoba.com" in scrape_url.lower()):
        wiki_url = _discover_from_wikipedia(inst.museum_name, province, client)
        if wiki_url:
            scrape_url = wiki_url
            seed_homepage_html = None
            if not inst.website_url:
                inst.website_url = wiki_url
            else:
                # Replace directory fallback with official site when discovered.
                if "travelmanitoba.com" in inst.website_url.lower():
                    inst.website_url = wiki_url

    # ── Fetch homepage ─────────────────────────────────────────────────────
    if scrape_url:
        # Only try URL canonicalization if there's a query string or index.php
        # (legacy CMS URLs that may need upgrade). Otherwise use URL as-is.
        from urllib.parse import urlparse
        parsed = urlparse(scrape_url)
        needs_canonicalization = bool(parsed.query or "index.php" in parsed.path.lower())
        
        if needs_canonicalization or seed_homepage_html:
            # Try candidate URLs and pick the best one by content richness
            best_url = ""
            best_html: str | None = seed_homepage_html
            best_score = -1
            if seed_homepage_html is not None:
                text_len, anchors = _html_signal(seed_homepage_html)
                best_score = text_len + (anchors * 30)
            for candidate_url in _candidate_website_urls(scrape_url):
                html = _fetch_best_effort(candidate_url, client, rendered_session)
                if not html:
                    continue
                text_len, anchors = _html_signal(html)
                score = text_len + (anchors * 30)
                if score > best_score:
                    best_score = score
                    best_url = candidate_url
                    best_html = html

            homepage_html = best_html
            if homepage_html is None:
                scrape_url = ""  # website failed, may fall through to Facebook
            else:
                scrape_url = best_url or scrape_url
        else:
            # Clean URL provided from source data - use it directly without scoring
            homepage_html = _fetch_best_effort(scrape_url, client, rendered_session)
            if homepage_html is None:
                scrape_url = ""  # website failed, may fall through to Facebook
        
        if scrape_url and homepage_html:
            pages_html.append(homepage_html)
            fetched_urls: set[str] = {scrape_url}
            soup_home = BeautifulSoup(homepage_html, "html.parser")

            # Extract Facebook URL from homepage links
            if not inst.facebook_url:
                inst.facebook_url = _extract_facebook(homepage_html)

            # ── Find and fetch contact page ────────────────────────────────
            contact_url = _find_subpage_url(soup_home, scrape_url, _CONTACT_HINTS, homepage_html)
            contact_html: str | None = None
            if contact_url:
                logger.debug("Discovered contact page for '%s': %s", inst.museum_name, contact_url)
                contact_html = _fetch_best_effort(contact_url, client, rendered_session)
                if contact_html:
                    pages_html.append(contact_html)
                    fetched_urls.add(contact_url)
                    logger.debug("Fetched contact page (%d chars)", len(contact_html))
                else:
                    logger.debug("Failed to fetch contact page: %s", contact_url)
            else:
                logger.debug("No contact page found for '%s'", inst.museum_name)

            # ── Find and fetch about/team page ─────────────────────────────
            # First try the homepage; if not found there also scan the contact page,
            # because some sites (e.g. Discovery Centre) only link to the team page
            # from their contact-us page rather than from the main nav.
            about_url = _find_subpage_url(soup_home, scrape_url, _ABOUT_HINTS, homepage_html)
            if not about_url and contact_html and contact_url:
                soup_contact = BeautifulSoup(contact_html, "html.parser")
                about_url = _find_subpage_url(soup_contact, contact_url, _ABOUT_HINTS, contact_html)
                if about_url:
                    logger.debug(
                        "Found about/team page for '%s' via contact page: %s",
                        inst.museum_name, about_url,
                    )
            if about_url and about_url not in fetched_urls:
                logger.debug("Discovered about page for '%s': %s", inst.museum_name, about_url)
                html = _fetch_best_effort(about_url, client, rendered_session)
                if html:
                    pages_html.append(html)
                    fetched_urls.add(about_url)
                    logger.debug("Fetched about page (%d chars)", len(html))

            # ── SPA hash-route fallback (e.g., #RecordPlace:record:...) ────
            # Pull a few likely route variants from rendered homepage HTML.
            for route_url in _find_hash_routes(scrape_url, homepage_html, max_routes=4):
                if route_url in fetched_urls:
                    continue
                html = _fetch_best_effort(route_url, client, rendered_session)
                if html:
                    pages_html.append(html)
                    fetched_urls.add(route_url)

            # ── SPA click-navigation fallback ───────────────────────────────
            # Some sites don't expose route IDs in HTML; capture rendered views
            # by clicking common nav labels (Contact/About/Team).
            for html in _fetch_rendered_click_views(scrape_url, rendered_session):
                if html and html not in pages_html:
                    pages_html.append(html)

    # If we only had a discovered fallback URL and it failed to fetch, clear it
    # so we don't persist dead/non-working URLs in output.
    if not scrape_url and not original_website_url and inst.website_url:
        inst.website_url = ""

    # ── Facebook fallback (if no website or website failed) ────────────────
    if not pages_html and inst.facebook_url:
        logger.debug("No website for '%s' – trying Facebook fallback", inst.museum_name)
        fb_html = _fetch(inst.facebook_url, client)
        if fb_html:
            pages_html.append(fb_html)

    # ── Supplemental Travel Manitoba/Wikidata discovery ────────────────────
    # For Manitoba institutions missing BOTH website and Facebook,
    # try Travel Manitoba and Wikidata as supplemental sources.
    if allow_manitoba_additional_url_enrichment:
        # Determine if we need supplemental discovery
        needs_supplemental = False
        if not pages_html:
            needs_supplemental = True
            logger.debug("No pages scraped for '%s', trying supplemental discovery", inst.museum_name)
        elif not inst.direct_email and not inst.facebook_url:
            needs_supplemental = True
            logger.debug("Missing contact info for '%s', trying supplemental discovery", inst.museum_name)
        
        if needs_supplemental:
            supp_url, supp_html, supp_fb = _discover_from_travel_manitoba(
                inst.museum_name,
                client,
                rendered_session,
            )
            if supp_html:
                pages_html.append(supp_html)
                logger.debug("Added Travel Manitoba page to scrape sources for '%s'", inst.museum_name)
            if supp_fb and not inst.facebook_url:
                inst.facebook_url = supp_fb
                logger.debug("Supplemental Facebook from Travel Manitoba: %s", supp_fb)
            
            # If still no pages, try Wikipedia/Wikidata
            if not pages_html:
                logger.debug("Still no pages, checking Wikipedia/Wikidata for '%s'", inst.museum_name)
                wiki_html_url = _discover_from_wikipedia(inst.museum_name, province, client)
                if wiki_html_url:
                    wiki_html = _fetch_best_effort(wiki_html_url, client, rendered_session)
                    if wiki_html:
                        pages_html.append(wiki_html)
                        logger.debug("Added Wikipedia page to scrape sources for '%s'", inst.museum_name)

    if not pages_html:
        return inst

    # ── Aggregate text from all fetched pages ─────────────────────────────
    combined_text = "\n".join(
        BeautifulSoup(h, "html.parser").get_text(separator="\n")
        for h in pages_html
    )

    # ── Gather enriched signals ───────────────────────────────────────
    all_contacts = _extract_all_contacts(combined_text)
    all_emails   = _extract_emails_from_pages(pages_html)
    generic_emails  = [e for e in all_emails if _is_generic_email(e)]
    personal_emails = [e for e in all_emails if not _is_generic_email(e)]
    all_phones   = _extract_phones(combined_text)
    phones_with_names = _extract_phones_with_names(combined_text)  # New: phone+name pairs
    address      = _extract_address(combined_text)
    social       = _extract_social_links(pages_html)
    # Facebook: prefer already-set value, then href-scan result, then text fallback
    facebook_url = inst.facebook_url or social["facebook"] or _extract_facebook(combined_text)
    
    # ── Supplemental Travel Manitoba/Wikidata discovery for missing contact info ───
    # For Manitoba additional URL enrichment mode only (missing BOTH website/Facebook),
    # allow one more supplemental pass after base extraction.
    if (
        allow_manitoba_additional_url_enrichment
        and (not all_emails or not facebook_url)
    ):
        logger.debug("Post-scrape: Missing contact info for '%s', checking supplemental sources", inst.museum_name)
        supp_url, supp_html, supp_fb = _discover_from_travel_manitoba(
            inst.museum_name,
            client,
            rendered_session,
        )
        if supp_html:
            # Extract additional emails/Facebook from Travel Manitoba page
            supp_emails = _extract_emails_from_pages([supp_html])
            if supp_emails and not all_emails:
                all_emails.extend(supp_emails)
                generic_emails = [e for e in all_emails if _is_generic_email(e)]
                personal_emails = [e for e in all_emails if not _is_generic_email(e)]
                logger.debug("Supplemental emails from Travel Manitoba: %s", supp_emails)
            if supp_fb and not facebook_url:
                facebook_url = supp_fb
                logger.debug("Supplemental Facebook from Travel Manitoba: %s", supp_fb)
        
        # If still missing after Travel Manitoba, try Wikipedia/Wikidata
        if not all_emails or not facebook_url:
            logger.debug("Still missing contact info after Travel Manitoba, trying Wikipedia/Wikidata")
            wiki_html_url = _discover_from_wikipedia(inst.museum_name, province, client)
            if wiki_html_url:
                wiki_html = _fetch_best_effort(wiki_html_url, client, rendered_session)
                if wiki_html:
                    wiki_emails = _extract_emails_from_pages([wiki_html])
                    if wiki_emails and not all_emails:
                        all_emails.extend(wiki_emails)
                        generic_emails = [e for e in all_emails if _is_generic_email(e)]
                        personal_emails = [e for e in all_emails if not _is_generic_email(e)]
                        logger.debug("Supplemental emails from Wikipedia: %s", wiki_emails)
                    if not facebook_url:
                        wiki_fb = _extract_facebook(wiki_html)
                        if wiki_fb:
                            facebook_url = wiki_fb
                            logger.debug("Supplemental Facebook from Wikipedia: %s", wiki_fb)
    
    # Debug logging for extracted contact information
    if all_emails:
        logger.debug("Emails extracted for '%s': %d personal (%s), %d generic (%s)", 
                    inst.museum_name, len(personal_emails), personal_emails[:2], 
                    len(generic_emails), generic_emails[:2])
    if facebook_url:
        logger.debug("Facebook extracted for '%s': %s", inst.museum_name, facebook_url)
    elif "facebook" in combined_text.lower():
        logger.debug("Facebook mentioned but URL not extracted for '%s'", inst.museum_name)
    if phones_with_names:
        logger.debug("Phones with names extracted for '%s': %d entries", inst.museum_name, len(phones_with_names))
    
    about        = _extract_about(pages_html)
    keywords     = _extract_keywords(pages_html, inst.museum_name, inst.category)

    # City from OSM tags if available
    city = inst.osm_tags.get("addr:city", inst.osm_tags.get("is_in:city", ""))
    province_city = ", ".join(filter(None, [city, province])) if (city or province) else ""

    # ── Build structured text for LLM ────────────────────────────────
    lines: list[str] = []

    lines.append(f"Institution: {inst.museum_name}")
    lines.append(f"Official website: {inst.website_url}" if inst.website_url else "Official website: (none)")
    if province_city:
        lines.append(f"Province/City: {province_city}")
    lines.append("")

    lines.append("Contact people found:")
    if all_contacts:
        for c_first, c_last, c_desig in all_contacts:
            lines.append(f"- {c_first} {c_last} \u2014 {c_desig}")
    else:
        lines.append("(none)")
    lines.append("")

    lines.append(f"Direct emails found: {', '.join(personal_emails) if personal_emails else '(none)'}")
    lines.append(f"Generic emails found: {', '.join(generic_emails) if generic_emails else '(none)'}")

    primary_phone = all_phones[0] if all_phones else None
    lines.append(f"Phone: {primary_phone[0] if primary_phone else '(none)'}")
    lines.append(f"Extension: {primary_phone[1] if primary_phone and primary_phone[1] else '(none)'}")
    lines.append(f"Address: {address if address else '(none)'}")
    lines.append("")

    lines.append("Social links:")
    if facebook_url:
        lines.append(f"- Facebook: {facebook_url}")
    else:
        fb_text = "Facebook" in combined_text or "facebook" in combined_text
        lines.append("- Facebook: (FOUND as text label only; URL not captured)" if fb_text else "- Facebook: (none)")
    lines.append(f"- Instagram: {social['instagram'] if social['instagram'] else '(none)'}")
    lines.append(f"- X: {social['twitter'] if social['twitter'] else '(none)'}")
    lines.append(f"- YouTube: {social['youtube'] if social['youtube'] else '(none)'}")
    lines.append("")

    if about:
        lines.append("About (short):")
        lines.append(about)
    if keywords:
        lines.append(f"Keywords: {keywords}")

    # Store structured text on the model (trimmed to 4 000 chars — it is now
    # dense and structured so much less raw text is needed)
    inst.website_text = "\n".join(lines)[:4_000]

    # ── Email (reuse variables already computed for website_text) ─────────
    if all_emails:
        if personal_emails:
            primary_email = personal_emails[0]
            alt_pool = personal_emails[1:] + generic_emails
        else:
            primary_email = generic_emails[0] if generic_emails else all_emails[0]
            alt_pool = (generic_emails[1:] if generic_emails else all_emails[1:])

        if not inst.direct_email:
            inst.direct_email = primary_email
        elif _is_generic_email(inst.direct_email) and not _is_generic_email(primary_email):
            # Swap: demote existing generic to alt and promote personal
            alt_pool = [inst.direct_email] + [e for e in alt_pool if e != primary_email]
            inst.direct_email = primary_email

        seen_primary = inst.direct_email
        extras = [e for e in alt_pool if e != seen_primary]
        if extras:
            _append_to_comments(inst, f"Alt emails: {', '.join(extras)}")

    # ── Facebook fallback: extract email when website pages had none ───────
    if not inst.direct_email and inst.facebook_url:
        fb_email = _extract_email_from_facebook(
            inst.facebook_url, client, rendered_session
        )
        if fb_email:
            inst.direct_email = fb_email
            logger.debug(
                "Facebook email found for '%s': %s",
                inst.museum_name, fb_email,
            )

    # ── Phone (with names when available) ──────────────────────────────────
    if all_phones:
        if not inst.phone_number:
            inst.phone_number, inst.phone_extension = all_phones[0]
        
        seen_primary = inst.phone_number
        
        # Build a map of phone -> name for phones_with_names
        phone_to_name = {}
        for first, last, phone, _ext in phones_with_names:
            if phone not in phone_to_name:
                phone_to_name[phone] = f"{first} {last}"
        
        # Create alt phones list with names when available
        alt_phone_entries = []
        for phone_num, _ext in all_phones:
            if phone_num != seen_primary:
                if phone_num in phone_to_name:
                    alt_phone_entries.append(f"{phone_to_name[phone_num]}: {phone_num}")
                else:
                    alt_phone_entries.append(phone_num)
        
        if alt_phone_entries:
            _append_to_comments(inst, f"Alt phones: {'; '.join(alt_phone_entries)}")


    # ── Facebook URL (persist if newly discovered) ─────────────────────────
    if not inst.facebook_url and facebook_url:
        inst.facebook_url = facebook_url

    # ── Contact person ─────────────────────────────────────────────────────
    if not inst.contact_first_name:
        # Try designation-based extraction first
        first, last, desig = _extract_contact_person(combined_text)
        if first:
            inst.contact_first_name = first
            inst.contact_last_name = last
            inst.designation = desig
        # Fallback: use first phone+name pair that doesn't look like a label
        elif phones_with_names:
            for first, last, phone, ext in phones_with_names:
                if first.lower() in _INVALID_NAME_WORDS or last.lower() in _INVALID_NAME_WORDS:
                    logger.debug(
                        "Skipping phone+name label '%s %s' for '%s'",
                        first, last, inst.museum_name,
                    )
                    continue
                inst.contact_first_name = first
                inst.contact_last_name = last
                # Update primary phone to match the contact person if different
                if not inst.phone_number:
                    inst.phone_number = phone
                    inst.phone_extension = ext
                logger.debug(
                    "Using phone+name pair as contact person for '%s': %s %s",
                    inst.museum_name, first, last,
                )
                break

    # ── Secondary contacts → comments (staff list, board members, etc.) ─────
    if all_contacts and inst.contact_first_name:
        primary_key = (inst.contact_first_name.lower(), inst.contact_last_name.lower())
        secondary = [
            f"{fn} {ln} ({dg})"
            for fn, ln, dg in all_contacts
            if (fn.lower(), ln.lower()) != primary_key
            and fn.lower() not in _INVALID_NAME_WORDS
            and ln.lower() not in _INVALID_NAME_WORDS
        ]
        if secondary:
            _append_to_comments(inst, f"Other staff: {'; '.join(secondary[:15])}")

    # ── Recompute derived fields ────────────────────────────────────────────
    inst.website_available = "Yes" if inst.website_url else "No"
    has_contact = bool(inst.contact_first_name or inst.contact_last_name)
    has_email = bool(inst.direct_email)
    has_facebook = bool(inst.facebook_url)
    if has_contact and has_email:
        inst.status = "Gold"
    elif has_facebook:
        inst.status = "Silver"
    else:
        inst.status = "Bronze"

    return inst


def enrich_all(
    institutions: list[Institution],
    *,
    province: str = "",
    disable_playwright: bool = False,
    skip_manitoba_travel_scan: bool = False,
    progress_callback=None,
) -> list[Institution]:
    """
    Enrich every institution in the list.
    If *progress_callback* is provided it is called with (current, total) ints.
    """
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "en-CA,en;q=0.9",
    }
    total = len(institutions)

    callback_enabled = progress_callback is not None

    def _safe_progress(current: int, total_count: int) -> None:
        nonlocal callback_enabled
        if not callback_enabled:
            return
        try:
            progress_callback(current, total_count)
        except Exception as exc:  # noqa: BLE001
            logger.debug("Progress callback disabled after error: %s", exc)
            callback_enabled = False

    if total == 0:
        return institutions

    workers = max(1, min(CRAWL_MAX_WORKERS, total))

    if workers == 1:
        with httpx.Client(headers=headers, follow_redirects=True) as client:
            rendered_session = None if disable_playwright else _RenderedSession()
            try:
                for i, inst in enumerate(institutions, 1):
                    try:
                        enrich_institution(
                            inst,
                            client,
                            province=province,
                            rendered_session=rendered_session,
                            skip_manitoba_travel_scan=skip_manitoba_travel_scan,
                        )
                    except Exception as exc:  # noqa: BLE001
                        logger.error("Enrichment failed for '%s': %s", inst.museum_name, exc)
                    _safe_progress(i, total)
            finally:
                if rendered_session:
                    rendered_session.close()
        return institutions

    chunks: list[list[Institution]] = [institutions[i::workers] for i in range(workers)]
    progress_lock = threading.Lock()
    progress_done = 0

    def _run_chunk(chunk: list[Institution]) -> None:
        nonlocal progress_done
        with httpx.Client(headers=headers, follow_redirects=True) as client:
            rendered_session = None if disable_playwright else _RenderedSession()
            try:
                for inst in chunk:
                    try:
                        enrich_institution(
                            inst,
                            client,
                            province=province,
                            rendered_session=rendered_session,
                            skip_manitoba_travel_scan=skip_manitoba_travel_scan,
                        )
                    except Exception as exc:  # noqa: BLE001
                        logger.error("Enrichment failed for '%s': %s", inst.museum_name, exc)
                    with progress_lock:
                        progress_done += 1
            finally:
                if rendered_session:
                    rendered_session.close()

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [executor.submit(_run_chunk, chunk) for chunk in chunks if chunk]
        last_reported = 0
        while True:
            with progress_lock:
                current = progress_done
            while last_reported < current:
                last_reported += 1
                _safe_progress(last_reported, total)

            if all(f.done() for f in futures):
                break
            time.sleep(0.1)

        for fut in futures:
            fut.result()

        if last_reported < total:
            _safe_progress(total, total)

    return institutions
