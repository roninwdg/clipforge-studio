"""
Shorts Studio - Meme Discovery & Pinterest Integration Engine.

Provides:
- Direct Pinterest Pin & Image URL resolution (pinterest.com/pin/..., pin.it/..., i.pinimg.com/...)
- Live Pinterest & Animated GIF meme search with suggestions (Roblox, Reactions, Cat, Anime, Gaming, Animated GIFs)
- 1-Click download and import of Pinterest images and animated GIFs into the local Meme Sticker library
- Preservation of animated GIF frames and transparency for FFmpeg video overlays
"""

from __future__ import annotations

import html as html_lib
import json
import logging
import re
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config import APP_SETTINGS

logger = logging.getLogger("shorts_studio.meme_discovery")

# Default search suggestions for the frontend UI
POPULAR_MEME_QUERIES = [
    "For You",
    "Memes",
    "Roblox Memes",
    "Reaction Memes",
    "Cat Memes",
    "Anime Memes",
    "Gaming Memes",
    "Animated GIFs",
]

# Verified fallback meme assets (all URLs tested & confirmed live)
VERIFIED_FALLBACK_CATALOG: List[Dict[str, Any]] = [
    {
        "id": "fb_pepe_jam",
        "title": "Pepe Jamming Animated GIF",
        "query": "animated gifs memes",
        "image_url": "https://media.tenor.com/kF37_y53KhUAAAAM/pepe-pepejam.gif",
        "thumbnail_url": "https://media.tenor.com/kF37_y53KhUAAAAM/pepe-pepejam.gif",
        "source": "animated_gif",
        "is_gif": True,
    },
    {
        "id": "fb_headphones_cat",
        "title": "Headphones Vibing Meme GIF",
        "query": "animated gifs cat memes gaming memes",
        "image_url": "https://media1.tenor.com/m/Js8cC97mF7wAAAAC/headphones-meme.gif",
        "thumbnail_url": "https://media1.tenor.com/m/Js8cC97mF7wAAAAC/headphones-meme.gif",
        "source": "animated_gif",
        "is_gif": True,
    },
    {
        "id": "fb_pin_guilty",
        "title": "Guilty Cat Pinterest Meme",
        "query": "cat memes reaction memes pinterest",
        "image_url": "https://i.pinimg.com/736x/83/0e/c8/830ec8aa9304c847ea1648a98a316044.jpg",
        "thumbnail_url": "https://i.pinimg.com/736x/83/0e/c8/830ec8aa9304c847ea1648a98a316044.jpg",
        "source": "pinterest",
        "is_gif": False,
    },
    {
        "id": "fb_drake",
        "title": "Drake Hotline Bling Meme",
        "query": "memes reaction memes",
        "image_url": "https://i.imgflip.com/30b1gx.jpg",
        "thumbnail_url": "https://i.imgflip.com/30b1gx.jpg",
        "source": "imgflip",
        "is_gif": False,
    },
    {
        "id": "fb_two_buttons",
        "title": "Daily Struggle Two Buttons",
        "query": "memes gaming memes",
        "image_url": "https://i.imgflip.com/1g8my4.jpg",
        "thumbnail_url": "https://i.imgflip.com/1g8my4.jpg",
        "source": "imgflip",
        "is_gif": False,
    },
]

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)

# Pinterest webapp UI icons / logos that appear in page headers and must NEVER be imported as pins
PINTEREST_BOILERPLATE_SUBSTRINGS = (
    "d53b014d86a6b6761bf649a0ed813c2b",
    "logo_transparent",
    "pinterest_favicon",
    "favicon_",
    "s.pinimg.com/webapp",
    "default_profile",
    "/75x75",
    "/30x30",
    "/60x60",
)


def _is_boilerplate_pinterest_url(url: str) -> bool:
    low = url.lower()
    return any(tok in low for tok in PINTEREST_BOILERPLATE_SUBSTRINGS)


def _extract_html_meta_map(html: str) -> Dict[str, str]:
    """Extract meta tags regardless of attribute ordering (e.g. content before data-app before property)."""
    meta: Dict[str, str] = {}
    for tag_body in re.findall(r'<meta\s+([^>]+)>', html, flags=re.IGNORECASE):
        content_m = re.search(r'content\s*=\s*["\']([^"\']*)["\']', tag_body, flags=re.IGNORECASE)
        if not content_m:
            continue
        val = html_lib.unescape(content_m.group(1).strip())
        for attr in ("property", "name"):
            key_m = re.search(rf'{attr}\s*=\s*["\']([^"\']+)["\']', tag_body, flags=re.IGNORECASE)
            if key_m:
                meta[key_m.group(1).strip().lower()] = val
    return meta


def _extract_preload_pin_image(html: str) -> str:
    """Extract <link id='pin-image-preload' href='...'> or high fetchPriority preload image."""
    for tag_body in re.findall(r'<link\s+([^>]+)>', html, flags=re.IGNORECASE):
        if "pinimg.com" not in tag_body:
            continue
        if "pin-image-preload" in tag_body or 'fetchpriority="high"' in tag_body.lower() or 'as="image"' in tag_body.lower():
            href_m = re.search(r'href\s*=\s*["\']([^"\']+)["\']', tag_body, flags=re.IGNORECASE)
            if href_m:
                candidate = html_lib.unescape(href_m.group(1).strip())
                if not _is_boilerplate_pinterest_url(candidate):
                    return candidate
    return ""


def resolve_pinterest_image(url_or_pin: str) -> Dict[str, Any]:
    """
    Resolve direct high-res image URL from any Pinterest link or Pin URL.
    Supports:
    - https://i.pinimg.com/... (Direct CDN link)
    - https://www.pinterest.com/pin/123456789/
    - https://pin.it/abcXYZ (shortlinks, followed via HTTP redirect)
    """
    cleaned_url = url_or_pin.strip()
    if not cleaned_url:
        return {"success": False, "error": "URL cannot be empty"}

    if not cleaned_url.startswith(("http://", "https://")):
        return {"success": False, "error": "Please enter a full URL starting with https:// (e.g. https://www.pinterest.com/pin/... or https://pin.it/...)."}

    # 1. Direct CDN link
    if "i.pinimg.com" in cleaned_url:
        if _is_boilerplate_pinterest_url(cleaned_url):
            return {"success": False, "error": "This URL points to a Pinterest UI icon rather than a Pin image."}
        high_res = re.sub(r'/(?:236x|474x|564x|736x)/', '/originals/', cleaned_url)
        return {
            "success": True,
            "image_url": high_res,
            "fallback_url": cleaned_url,
            "title": Path(urllib.parse.urlparse(cleaned_url).path).stem.replace("_", " "),
            "is_gif": high_res.lower().endswith(".gif"),
            "source": "pinterest_direct",
        }

    # 2. Pinterest Web Page (pin.it or pinterest.com/pin/...) or generic direct image link
    parsed_host = urllib.parse.urlparse(cleaned_url).netloc.lower()
    is_pinterest_page = "pinterest." in parsed_host or "pin.it" in parsed_host

    if not is_pinterest_page and Path(urllib.parse.urlparse(cleaned_url).path).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        return {
            "success": True,
            "image_url": cleaned_url,
            "fallback_url": cleaned_url,
            "title": Path(urllib.parse.urlparse(cleaned_url).path).stem.replace("_", " "),
            "is_gif": cleaned_url.lower().endswith(".gif"),
            "source": "direct_image",
        }

    req = urllib.request.Request(
        cleaned_url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            ctype = resp.headers.get("Content-Type", "").lower()
            final_url = resp.geturl()
            if ctype.startswith("image/"):
                return {
                    "success": True,
                    "image_url": final_url,
                    "fallback_url": final_url,
                    "title": Path(urllib.parse.urlparse(final_url).path).stem.replace("_", " ") or "Imported Image",
                    "is_gif": "gif" in ctype or final_url.lower().endswith(".gif"),
                    "source": "direct_image",
                }

            html = resp.read().decode("utf-8", errors="ignore")
            meta_map = _extract_html_meta_map(html)

            title = meta_map.get("og:title") or meta_map.get("twitter:title") or ""
            if not title:
                t_tag = re.search(r'<title>([^<]+)</title>', html, flags=re.IGNORECASE)
                if t_tag:
                    title = html_lib.unescape(t_tag.group(1)).replace(" | Pinterest", "").strip()
            if title.lower() in ("pinterest", "discover recipes, home ideas, style inspiration and other ideas to try."):
                title = ""

            # Priority 1: og:image / twitter:image:src / preload pin image
            candidates: List[str] = []
            for key in ("og:image", "twitter:image:src", "twitter:image"):
                val = meta_map.get(key, "")
                if val and not _is_boilerplate_pinterest_url(val):
                    candidates.append(val)

            preload_url = _extract_preload_pin_image(html)
            if preload_url:
                candidates.append(preload_url)

            # Priority 2: Embedded Pin JSON ("orig": {"url": "https://i.pinimg.com/originals/..."})
            json_orig_matches = re.findall(
                r'"orig"\s*:\s*\{\s*[^}]*"url"\s*:\s*"(https?:\\?/\\?/i\.pinimg\.com[^"]+)"',
                html.replace("\\/", "/"),
            )
            for m in json_orig_matches:
                clean_m = m.replace("\\/", "/")
                if not _is_boilerplate_pinterest_url(clean_m):
                    candidates.append(clean_m)

            # Priority 3: Real non-boilerplate pinimg image URLs in HTML
            raw_pinimg = re.findall(
                r'https://i\.pinimg\.com/(?:originals|736x|564x)/[a-f0-9]{2}/[a-f0-9]{2}/[a-f0-9]{2}/[a-f0-9]+\.(?:jpg|jpeg|png|webp|gif)',
                html.replace("\\/", "/"),
            )
            for m in raw_pinimg:
                if not _is_boilerplate_pinterest_url(m):
                    candidates.append(m)

            # Deduplicate while preserving priority
            valid_candidates = list(dict.fromkeys(candidates))
            if valid_candidates:
                primary_found = valid_candidates[0]
                # Try /originals/ first, keeping exact found resolution (e.g. 736x) as safe fallback
                high_res = re.sub(r'/(?:236x|474x|564x|736x)/', '/originals/', primary_found)
                return {
                    "success": True,
                    "image_url": high_res,
                    "fallback_url": primary_found,
                    "title": title or "Pinterest Meme",
                    "is_gif": primary_found.lower().endswith(".gif"),
                    "source": "pinterest",
                }

            return {
                "success": False,
                "error": (
                    "Could not extract an image from that Pinterest link. "
                    "The pin may be private, deleted, require login, or be a board instead of a single Pin."
                ),
            }
    except Exception as e:
        logger.error("Failed to resolve Pinterest URL '%s': %s", url_or_pin, e)
        return {"success": False, "error": f"Failed to access Pinterest URL: {str(e)}"}


def _fetch_bing_image_results(search_term: str, animated_only: bool = False, limit: int = 18) -> List[Dict[str, Any]]:
    """Fetch live meme images or animated GIFs by parsing Bing iusc JSON metadata."""
    results: List[Dict[str, Any]] = []
    extra_filter = "&qft=+filterui:photo-animatedgif" if animated_only else ""
    url = f"https://www.bing.com/images/search?q={urllib.parse.quote(search_term)}{extra_filter}&form=HDRSC2"

    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Language": "en-US,en;q=0.9",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw_html = resp.read().decode("utf-8", errors="ignore")
            seen_urls = set()

            # Primary: parse structured m="{...}" JSON blobs on Bing image cards
            raw_blobs = re.findall(r'class=["\']iusc["\'][^>]*\sm=["\']([^"\']+)["\']', raw_html)
            parsed_cards: List[tuple[str, str, str]] = []
            for blob in raw_blobs:
                try:
                    data = json.loads(html_lib.unescape(blob))
                    murl = data.get("murl") or ""
                    turl = data.get("turl") or murl
                    title = data.get("t") or ""
                    if murl.startswith("http"):
                        parsed_cards.append((murl, turl, title))
                except Exception:
                    continue

            # Fallback regex if Bing markup changes
            if not parsed_cards:
                unescaped = html_lib.unescape(raw_html)
                parsed_cards = re.findall(
                    r'"murl":"(https?://[^"]+)".*?"turl":"(https?://[^"]+)".*?"t":"([^"]*)"',
                    unescaped,
                )

            for idx, (murl, turl, title) in enumerate(parsed_cards):
                if murl in seen_urls or _is_boilerplate_pinterest_url(murl):
                    continue
                seen_urls.add(murl)

                lower_url = murl.lower()
                is_gif = animated_only or ".gif" in lower_url or "tenor.com" in lower_url or "giphy.com" in lower_url
                is_pinterest = "pinimg.com" in lower_url or "pinterest" in lower_url or "pinterest" in title.lower()
                clean_title = re.sub(r'\s+', ' ', title).strip()
                if len(clean_title) > 55:
                    clean_title = clean_title[:52] + "..."

                results.append({
                    "id": f"live_{idx}_{abs(hash(murl)) % 100000}",
                    "title": clean_title or ("Animated Meme GIF" if is_gif else "Pinterest Meme"),
                    "image_url": murl,
                    "thumbnail_url": murl if is_gif else turl,
                    "fallback_thumbnail_url": turl,
                    "source": "pinterest" if is_pinterest else ("animated_gif" if is_gif else "web_meme"),
                    "is_gif": is_gif,
                })
                if len(results) >= limit:
                    break
    except Exception as e:
        logger.warning("Live image search failed for '%s': %s", search_term, e)

    return results


def _parse_pinterest_cookie_string(raw_cookie: str) -> Dict[str, str]:
    """Parse either a raw _pinterest_sess value (which may contain base64 '=') or a full Cookie header string."""
    cleaned = (raw_cookie or "").strip().strip('"')
    if cleaned.lower().startswith("cookie:"):
        cleaned = cleaned[7:].strip()
    if not cleaned:
        return {}
    cookies: Dict[str, str] = {}
    if "_pinterest_sess=" in cleaned or (";" in cleaned and "=" in cleaned):
        for part in cleaned.split(";"):
            part = part.strip()
            if "=" in part:
                k, v = part.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"')
                if k and v:
                    cookies[k] = v
    if "_pinterest_sess" not in cookies:
        cookies["_pinterest_sess"] = cleaned
    return cookies


def _build_pinterest_session(raw_cookie: str):
    """Create a requests.Session authenticated with the user's Pinterest cookie + fresh csrftoken."""
    import requests
    cookies = _parse_pinterest_cookie_string(raw_cookie)
    if not cookies.get("_pinterest_sess"):
        return None, ""
    sess = requests.Session()
    sess.headers.update({
        "User-Agent": USER_AGENT,
        "Accept-Language": "en-US,en;q=0.9",
    })
    for k, v in cookies.items():
        sess.cookies.set(k, v, domain=".pinterest.com")
    csrf = cookies.get("csrftoken", "")
    if not csrf:
        try:
            sess.get("https://www.pinterest.com/", timeout=8)
            csrf = sess.cookies.get("csrftoken", "")
        except Exception:
            pass
    return sess, csrf


def _extract_pins_from_resource(items: List[Dict[str, Any]], limit: int = 24) -> List[Dict[str, Any]]:
    """Normalize Pinterest BaseSearchResource / UserHomefeedResource pin objects."""
    results: List[Dict[str, Any]] = []
    seen = set()
    for idx, pin in enumerate(items or []):
        if not isinstance(pin, dict):
            continue
        images = pin.get("images") or {}
        if not isinstance(images, dict):
            continue
        orig = (images.get("orig") or images.get("736x") or images.get("564x") or {})
        thumb = (images.get("474x") or images.get("236x") or orig or {})
        murl = orig.get("url") or ""
        turl = thumb.get("url") or murl
        if not murl or murl in seen or _is_boilerplate_pinterest_url(murl):
            continue
        seen.add(murl)

        title = (
            pin.get("grid_title")
            or pin.get("title")
            or pin.get("auto_alt_text")
            or pin.get("description")
            or "Pinterest Pin"
        )
        title = re.sub(r"\s+", " ", str(title)).strip()
        if len(title) > 55:
            title = title[:52] + "..."

        is_gif = ".gif" in murl.lower()
        results.append({
            "id": f"pin_{pin.get('id') or idx}",
            "title": title or "Pinterest Pin",
            "image_url": murl,
            "thumbnail_url": murl if is_gif else turl,
            "fallback_thumbnail_url": turl,
            "source": "pinterest_account",
            "is_gif": is_gif,
        })
        if len(results) >= limit:
            break
    return results


def search_pinterest_authenticated(
    query: str,
    raw_cookie: str,
    limit: int = 24,
    homefeed: bool = False,
) -> List[Dict[str, Any]]:
    """Query Pinterest's real personalized Search or Home Feed API using the user's session cookie."""
    sess, csrf = _build_pinterest_session(raw_cookie)
    if not sess:
        return []

    try:
        if homefeed:
            source_url = "/"
            endpoint = "https://www.pinterest.com/resource/UserHomefeedResource/get/"
            payload = {
                "options": {"page_size": min(50, max(12, limit)), "field_set_key": "hf_grid_partner"},
                "context": {},
            }
            pws_handler = "www/index.js"
        else:
            source_url = f"/search/pins/?q={urllib.parse.quote(query)}"
            endpoint = "https://www.pinterest.com/resource/BaseSearchResource/get/"
            payload = {
                "options": {
                    "query": query,
                    "scope": "pins",
                    "page_size": min(50, max(12, limit)),
                    "rs": "typed",
                },
                "context": {},
            }
            pws_handler = "www/search/[scope].js"

        headers = {
            "Accept": "application/json, text/javascript, */*, q=0.01",
            "X-Requested-With": "XMLHttpRequest",
            "X-Pinterest-AppState": "active",
            "X-Pinterest-Source-Url": source_url,
            "X-Pinterest-PWS-Handler": pws_handler,
            "Referer": "https://www.pinterest.com/",
        }
        if csrf:
            headers["X-CSRFToken"] = csrf

        resp = sess.get(
            endpoint,
            params={"source_url": source_url, "data": json.dumps(payload)},
            headers=headers,
            timeout=10,
        )
        if resp.status_code != 200:
            logger.warning("Authenticated Pinterest API returned HTTP %s", resp.status_code)
            return []

        data_obj = resp.json().get("resource_response", {}).get("data")
        if isinstance(data_obj, dict):
            items = data_obj.get("results") or []
        elif isinstance(data_obj, list):
            items = data_obj
        else:
            items = []

        return _extract_pins_from_resource(items, limit=limit)
    except Exception as e:
        logger.warning("Authenticated Pinterest search failed: %s", e)
        return []


def verify_pinterest_session(raw_cookie: str) -> Dict[str, Any]:
    """Verify that a pasted Pinterest session cookie can fetch personalized pins."""
    cookies = _parse_pinterest_cookie_string(raw_cookie)
    if not cookies.get("_pinterest_sess"):
        return {
            "success": False,
            "error": "Missing _pinterest_sess cookie value. Copy the value of _pinterest_sess from pinterest.com cookies.",
        }
    pins = search_pinterest_authenticated("memes", raw_cookie, limit=6, homefeed=False)
    if pins:
        return {
            "success": True,
            "message": f"Connected to Pinterest! Verified {len(pins)} live personalized search results.",
        }
    return {
        "success": False,
        "error": "Could not authenticate with that cookie. Make sure you are logged into pinterest.com and copied the full _pinterest_sess value.",
    }


def search_pinterest_memes(
    query: str = "Memes",
    limit: int = 24,
    pinterest_cookie: str = "",
) -> List[Dict[str, Any]]:
    """
    Search Pinterest memes and animated GIFs live with suggestions.
    When pinterest_cookie is connected, queries Pinterest's real personalized Search & Home Feed API first.
    """
    raw_query = query.strip() if query else "Memes"
    clean_lower = raw_query.lower()

    # 1. If user connected their Pinterest account, use real Pinterest personalized search / For You feed
    if pinterest_cookie and pinterest_cookie.strip():
        is_homefeed = clean_lower in ("for you", "recommended", "home", "home feed", "my feed")
        auth_results = search_pinterest_authenticated(
            query=raw_query,
            raw_cookie=pinterest_cookie,
            limit=limit,
            homefeed=is_homefeed,
        )
        if auth_results:
            return auth_results[:limit]

    want_gifs = any(t in clean_lower for t in ("gif", "animated", "moving", "dance", "pepe"))

    results: List[Dict[str, Any]] = []

    if want_gifs:
        gif_term = raw_query if "meme" in clean_lower else f"{raw_query} meme"
        results.extend(_fetch_bing_image_results(gif_term, animated_only=True, limit=limit))
    else:
        base_q = re.sub(r'\bpinterest\b', '', raw_query, flags=re.IGNORECASE).strip() or "memes"
        site_term = f"site:pinterest.com {base_q}"
        pin_results = _fetch_bing_image_results(site_term, animated_only=False, limit=max(14, limit - 6))
        if len(pin_results) < 6:
            pin_results.extend(_fetch_bing_image_results(f"pinterest {base_q} meme", animated_only=False, limit=12))
        gif_results = _fetch_bing_image_results(f"{base_q} meme gif", animated_only=True, limit=6)

        # Sort Pinterest CDN images first within pin_results
        pin_results.sort(key=lambda x: 0 if x.get("source") == "pinterest" else 1)

        results.extend(pin_results[:6])
        results.extend(gif_results[:3])
        results.extend(pin_results[6:])
        results.extend(gif_results[3:])

    # If live search returned nothing (e.g. offline), use verified fallback catalog
    if not results:
        query_tokens = [t for t in re.split(r'\W+', clean_lower) if t]
        for item in VERIFIED_FALLBACK_CATALOG:
            c_query = item.get("query", "").lower()
            c_title = item.get("title", "").lower()
            if any(tok in c_query or tok in c_title for tok in query_tokens) or clean_lower in ("memes", "all", ""):
                results.append(dict(item))
        if not results:
            results = [dict(item) for item in VERIFIED_FALLBACK_CATALOG]

    # Deduplicate by image_url
    deduped: List[Dict[str, Any]] = []
    seen = set()
    for item in results:
        u = item.get("image_url")
        if u and u not in seen:
            seen.add(u)
            deduped.append(item)

    return deduped[:limit]


def _download_bytes(url: str) -> tuple[bytes, str]:
    """Download image bytes with browser-compatible headers."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=12) as resp:
        return resp.read(), resp.headers.get("Content-Type", "").lower()


def download_and_save_sticker(
    image_url: str,
    custom_name: Optional[str] = None,
    fallback_url: Optional[str] = None,
) -> Path:
    """
    Download an image or animated GIF from a direct URL and save it into user meme stickers.
    Preserves animated GIF frames and transparency.
    """
    APP_SETTINGS.user_stickers_dir.mkdir(parents=True, exist_ok=True)

    # Resolve if this is a Pinterest web page URL (supports pinterest.com, uk.pinterest.com, pin.it, etc.)
    parsed_host = urllib.parse.urlparse(image_url).netloc.lower()
    if "pinterest." in parsed_host or "pin.it" in parsed_host:
        res = resolve_pinterest_image(image_url)
        if not res.get("success"):
            raise ValueError(res.get("error", "Failed to resolve Pinterest image"))
        image_url = res["image_url"]
        fallback_url = res.get("fallback_url") or fallback_url
        if not custom_name and res.get("title"):
            custom_name = res["title"]

    if _is_boilerplate_pinterest_url(image_url):
        raise ValueError("Cannot import Pinterest boilerplate UI icon. Please provide a valid Pin URL or image link.")

    def _is_valid_image_bytes(raw: bytes, ctype: str) -> bool:
        if not raw or len(raw) < 100:
            return False
        if "text/html" in ctype or raw[:32].lstrip().lower().startswith((b"<!doctype", b"<html", b"<?xml")):
            return False
        return (
            raw.startswith((b"GIF87a", b"GIF89a", b"\x89PNG", b"\xff\xd8\xff"))
            or (raw.startswith(b"RIFF") and b"WEBP" in raw[:16])
        )

    content = b""
    content_type = ""
    used_url = image_url

    try:
        content, content_type = _download_bytes(image_url)
        if not _is_valid_image_bytes(content, content_type):
            raise ValueError(f"Response from {image_url} is not a valid image ({content_type or 'unknown content'})")
    except Exception as primary_err:
        if fallback_url and fallback_url != image_url and not _is_boilerplate_pinterest_url(fallback_url):
            logger.warning("Primary meme download failed (%s), trying fallback URL.", primary_err)
            try:
                content, content_type = _download_bytes(fallback_url)
                used_url = fallback_url
                if not _is_valid_image_bytes(content, content_type):
                    raise ValueError(f"Fallback response from {fallback_url} is not a valid image.")
            except Exception as fb_err:
                raise RuntimeError(f"Failed to download image from {image_url}: {primary_err} (Fallback failed: {fb_err})")
        else:
            raise RuntimeError(f"Failed to download image from {image_url}: {primary_err}")

    # Determine extension from magic bytes, content-type, or URL
    ext = ""
    parsed_path = urllib.parse.urlparse(used_url).path
    url_ext = Path(parsed_path).suffix.lower()

    if content.startswith((b"GIF87a", b"GIF89a")):
        ext = ".gif"
    elif content.startswith(b"RIFF") and b"WEBP" in content[:16]:
        ext = ".webp"
    elif content.startswith(b"\xff\xd8\xff"):
        ext = ".jpg"
    elif content.startswith(b"\x89PNG"):
        ext = ".png"
    elif "gif" in content_type or url_ext == ".gif":
        ext = ".gif"
    elif "webp" in content_type or url_ext == ".webp":
        ext = ".webp"
    elif "jpeg" in content_type or "jpg" in content_type or url_ext in (".jpg", ".jpeg"):
        ext = ".jpg"
    elif "png" in content_type or url_ext == ".png":
        ext = ".png"
    else:
        ext = ".png"

    # Determine filename
    base_name = custom_name or Path(parsed_path).stem or "meme_sticker"
    clean_stem = re.sub(r'[^a-zA-Z0-9_-]', '_', base_name).strip("_")[:48]
    if not clean_stem:
        clean_stem = "imported_meme"

    target_name = f"{clean_stem}{ext}"
    target_path = APP_SETTINGS.user_stickers_dir / target_name

    counter = 1
    while target_path.exists():
        target_path = APP_SETTINGS.user_stickers_dir / f"{clean_stem}_{counter}{ext}"
        counter += 1

    with open(target_path, "wb") as f:
        f.write(content)

    logger.info("Successfully imported meme sticker (%d bytes, is_gif=%s) -> %s", len(content), ext == ".gif", target_path.name)
    return target_path
