"""Web search service using DuckDuckGo Lite search.

Phase 6.8 — Performs real-time web searches to augment Q&A context.
"""

import asyncio
import ipaddress
import logging
import socket
from urllib.parse import parse_qs, quote, urljoin, urlparse

import httpx
from lxml import html

logger = logging.getLogger(__name__)

MAX_REDIRECTS = 3
MAX_SEARCH_RESPONSE_BYTES = 1 * 1024 * 1024  # 1 MB cap for DDG response
MAX_VALIDATE_BODY_BYTES = 64 * 1024  # 64 KB cap when falling back to GET


def _is_public_ip(ip_str: str) -> bool:
    """Return True only if ip_str is a globally routable public IP address."""
    try:
        ip_obj = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return not (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_reserved
        or ip_obj.is_multicast
        or ip_obj.is_unspecified
    )


def _is_safe_public_https_url(url: str) -> bool:
    """Ensure URL uses HTTPS and resolves exclusively to public IP addresses."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False

    if parsed.scheme.lower() != "https" or not parsed.hostname:
        return False

    hostname = parsed.hostname.strip().lower()
    if hostname in {"localhost", "localhost.localdomain"}:
        return False

    # If hostname is a literal IP, validate directly
    try:
        ipaddress.ip_address(hostname)
        return _is_public_ip(hostname)
    except ValueError:
        pass

    try:
        addr_info = socket.getaddrinfo(hostname, None)
    except socket.gaierror:
        return False

    ips = {info[4][0].split("%")[0] for info in addr_info if info[4]}
    return bool(ips) and all(_is_public_ip(ip) for ip in ips)

# Highly trusted, reliable domains preferred for Q&A citations
TRUSTED_DOMAINS = [
    "lawinsider.com", "nolo.com", "findlaw.com", "legalmatch.com", "justia.com",
    "law.cornell.edu", "wikipedia.org", "investopedia.org", "thehindu.com",
    "theprint.in", "reuters.com", "bloomberg.com", "nytimes.com", "forbes.com",
    "economist.com", "bbc.com", "indianexpress.com"
]


def generate_chrome_text_fragment(snippet: str) -> str:
    """Generate a Chrome Scroll-To-Text fragment URL query from a snippet."""
    # Clean the snippet: remove ellipsis and split to words
    clean_snippet = snippet.replace("...", " ").replace("..", " ").strip()
    words = [w.strip() for w in clean_snippet.split() if w.strip()]
    if not words:
        return ""

    # Choose up to 6 continuous words
    num_words = min(6, len(words))
    phrase_words = words[:num_words]
    phrase = " ".join(phrase_words)

    # Clean characters that might cause matching issues in Text Fragments
    phrase = "".join(c for c in phrase if c.isalnum() or c.isspace())
    return quote(phrase.strip())


async def validate_result(result: dict) -> dict | None:
    """Verify that a search result URL is active, working, and not returning 404/errors.

    Appends Chrome Scroll-To-Text fragment query if valid.
    """
    url = result["url"]
    snippet = result["snippet"]
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        ),
        "Accept": (
            "text/html,application/xhtml+xml,"
            "application/xml;q=0.9,image/webp,*/*;q=0.8"
        ),
        "Accept-Language": "en-US,en;q=0.5",
        "Cache-Control": "no-cache",
    }

    if not _is_safe_public_https_url(url):
        logger.warning("Blocked unsafe URL during validation: %s", url)
        return None

    try:
        async with httpx.AsyncClient(timeout=4.0, follow_redirects=False) as client:
            current_url = url
            for _ in range(MAX_REDIRECTS + 1):
                response = await client.head(current_url, headers=headers)
                if response.status_code in (403, 405, 501):
                    async with client.stream("GET", current_url, headers=headers) as get_resp:
                        read_bytes = 0
                        async for chunk in get_resp.aiter_bytes():
                            read_bytes += len(chunk)
                            if read_bytes >= MAX_VALIDATE_BODY_BYTES:
                                break
                        response = get_resp

                if response.status_code in (301, 302, 303, 307, 308):
                    location = response.headers.get("location", "").strip()
                    if not location:
                        return None
                    next_url = urljoin(current_url, location)
                    if not _is_safe_public_https_url(next_url):
                        logger.warning("Blocked unsafe redirect target: %s", next_url)
                        return None
                    current_url = next_url
                    continue

                if response.status_code == 200:
                    fragment = generate_chrome_text_fragment(snippet)
                    if fragment:
                        if "#" in current_url:
                            result["url"] = f"{current_url}&:~:text={fragment}"
                        else:
                            result["url"] = f"{current_url}#:~:text={fragment}"
                    else:
                        result["url"] = current_url
                    return result

                logger.warning(
                    "URL %s returned status %d — filtering out",
                    current_url, response.status_code,
                )
                return None

            logger.warning("URL %s exceeded max redirects (%d)", url, MAX_REDIRECTS)
            return None
    except Exception as e:
        logger.warning(
            "URL validation failed for %s: %s — filtering out",
            url, e,
        )

    return None


def score_result(result: dict) -> int:
    """Assign higher score to highly trusted domains to prioritize them in sorting."""
    url = result["url"].lower()
    for domain in TRUSTED_DOMAINS:
        if domain in url:
            return 1
    return 0


async def search_ddg(query: str, max_results: int = 4) -> list[dict[str, str]]:
    """Perform an async web search on DuckDuckGo Lite.

    Uses POST to prioritize and validate results.

    Args:
        query: The search query string.
        max_results: Maximum number of results to return.

    Returns:
        List of dicts with 'title', 'url', and 'snippet'
        containing verified active URLs.
    """
    url = "https://lite.duckduckgo.com/lite/"
    data = {"q": query}
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        ),
        "Accept": (
            "text/html,application/xhtml+xml,"
            "application/xml;q=0.9,image/webp,"
            "image/apng,*/*;q=0.8,"
            "application/signed-exchange;v=b3;q=0.7"
        ),
        "Accept-Language": "en-US,en;q=0.9",
        "Content-Type": "application/x-www-form-urlencoded",
        "Origin": "https://lite.duckduckgo.com",
        "Referer": "https://lite.duckduckgo.com/",
    }

    try:
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=False) as client:
            async with client.stream("POST", url, data=data, headers=headers) as response:
                if response.status_code != 200:
                    logger.warning(
                        "DuckDuckGo Lite search returned status code %d", response.status_code
                    )
                    return []

                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) >= MAX_SEARCH_RESPONSE_BYTES:
                        break

        tree = html.fromstring(bytes(body))
        raw_results = []
        links = tree.xpath('//a[@class="result-link"]')

        for link in links:
            title = "".join(link.itertext()).strip()
            href = link.get("href", "")

            if not href:
                continue

            # Parse out snippet
            tr_parent = link.xpath('./ancestor::tr')
            snippet = ""
            if tr_parent:
                snippet_xpath = (
                    './following-sibling::tr'
                    '//td[@class="result-snippet"]'
                )
                snippet_tds = tr_parent[0].xpath(snippet_xpath)
                if snippet_tds:
                    snippet = "".join(snippet_tds[0].itertext()).strip()

            if href.startswith("//"):
                href = "https:" + href
            elif href.startswith("/"):
                href = "https://duckduckgo.com" + href

            if "uddg=" in href:
                parsed = urlparse(href)
                qs = parse_qs(parsed.query)
                if "uddg" in qs and qs["uddg"]:
                    href = qs["uddg"][0]

            raw_results.append({
                "title": title,
                "url": href,
                "snippet": snippet,
            })

        # 1. Prioritize trusted domains by sorting them first
        raw_results.sort(key=score_result, reverse=True)

        # 2. Asynchronously validate raw results in parallel
        validation_tasks = [
            validate_result(r) for r in raw_results[:8]
        ]
        validated_results = await asyncio.gather(
            *validation_tasks, return_exceptions=True
        )

        # 3. Filter out non-working links and exceptions
        final_results = [
            r for r in validated_results
            if r is not None and not isinstance(r, BaseException)
        ]
        return final_results[:max_results]

    except Exception:
        logger.exception("Failed to perform web search for query: %s", query)
        return []


