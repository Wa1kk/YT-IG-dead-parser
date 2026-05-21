from __future__ import annotations

import argparse
import asyncio
import json
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from playwright.async_api import Page, TimeoutError as PlaywrightTimeoutError, async_playwright

DEFAULT_INPUT_FILE = "input.txt"
DEFAULT_OUTPUT_FILE = "output.txt"
DEFAULT_COOKIES_FILE = "ig_cookies.json"
DEFAULT_TWITTER_OUTPUT_FILE = "twitter_output.txt"
DEFAULT_TWITTER_COOKIES_FILE = "tw_cookies.json"
DEFAULT_WORKERS = 3

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

INSTAGRAM_LINK_SELECTOR = "a[href*='instagram.com']"
PROFILE_UNAVAILABLE_MARKERS = (
    "sorry, this page isn't available",
    "страница недоступна",
    "page not found",
    "this account doesn't exist",
)

TWITTER_LINK_SELECTOR = "a[href*='twitter.com'], a[href*='x.com']"
TWITTER_UNAVAILABLE_MARKERS = (
    "this account doesn't exist",
    "hmm...this page doesn't exist",
    "sorry, that page doesn't exist",
    "this page doesn't exist",
    "user not found",
    "страница не существует",
    "account suspended",
    "this account has been suspended",
)

YT_URL_RE = re.compile(
    r"https?://(?:www\.)?youtube\.com/(?:channel/|@|c/|user/)[\w\-]+"
)

SAMESITE_MAP = {
    "no_restriction": "None",
    "unspecified": "None",
    "lax": "Lax",
    "strict": "Strict",
    "none": "None",
}


@dataclass
class FoundInstagram:
    youtube_url: str
    instagram_url: str
    instagram_username: str


@dataclass
class FoundTwitter:
    youtube_url: str
    twitter_url: str
    twitter_handle: str


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Find YouTube channels with dead Instagram/Twitter profiles."
    )
    parser.add_argument("--input", default=DEFAULT_INPUT_FILE)
    parser.add_argument("--output", default=DEFAULT_OUTPUT_FILE)
    parser.add_argument("--cookies", default=DEFAULT_COOKIES_FILE)
    parser.add_argument("--headful", action="store_true")
    parser.add_argument("--max", type=int, default=0)
    parser.add_argument("--skip-twitter", action="store_true")
    parser.add_argument("--twitter-output", default=DEFAULT_TWITTER_OUTPUT_FILE)
    parser.add_argument("--tw-cookies", default=DEFAULT_TWITTER_COOKIES_FILE)
    parser.add_argument(
        "--workers",
        type=int,
        default=DEFAULT_WORKERS,
        help="Number of parallel browser pages (default: 3).",
    )
    parser.add_argument(
        "--pause-every",
        type=int,
        default=200,
        help="Pause after every N links to avoid rate limiting (default: 200, 0 = disabled).",
    )
    parser.add_argument(
        "--pause-seconds",
        type=int,
        default=30,
        help="Seconds to pause between batches (default: 30).",
    )
    parser.add_argument(
        "--proxy-enabled",
        action="store_true",
        help="Enable SOCKS5 proxy for browser.",
    )
    parser.add_argument(
        "--proxy-host",
        default="",
        help="SOCKS5 proxy host (e.g., 127.0.0.1).",
    )
    parser.add_argument(
        "--proxy-port",
        type=int,
        default=1080,
        help="SOCKS5 proxy port (default: 1080).",
    )
    parser.add_argument(
        "--proxy-user",
        default="",
        help="SOCKS5 proxy username (optional).",
    )
    parser.add_argument(
        "--proxy-pass",
        default="",
        help="SOCKS5 proxy password (optional).",
    )
    return parser.parse_args()


def build_proxy_config(args: argparse.Namespace) -> dict | None:
    """Build SOCKS5 proxy config dict for Playwright if proxy is enabled."""
    if not args.proxy_enabled or not args.proxy_host:
        return None
    
    # Build SOCKS5 URL with optional authentication
    proxy_server = f"socks5://{args.proxy_host}:{args.proxy_port}"
    
    proxy_config = {"server": proxy_server}
    
    # Add authentication if provided
    if args.proxy_user:
        proxy_config["username"] = args.proxy_user
    if args.proxy_pass:
        proxy_config["password"] = args.proxy_pass
    
    return proxy_config


def read_links(input_file: Path) -> list[str]:
    if not input_file.exists():
        raise FileNotFoundError(f"Input file does not exist: {input_file}")
    links: list[str] = []
    with input_file.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            found = YT_URL_RE.findall(line)
            if found:
                links.extend(found)
    return list(dict.fromkeys(links))


def append_result(output_file: Path, record: FoundInstagram) -> None:
    with output_file.open("a", encoding="utf-8") as f:
        f.write(f"{record.youtube_url} | @{record.instagram_username} | {record.instagram_url}\n")


def append_twitter_result(output_file: Path, record: FoundTwitter) -> None:
    with output_file.open("a", encoding="utf-8") as f:
        f.write(f"{record.youtube_url} | @{record.twitter_handle} | {record.twitter_url}\n")


def extract_real_ig_link(url: str) -> str:
    if not url:
        return ""
    if "youtube.com/redirect" in url:
        parsed = urlparse(url)
        query = parse_qs(parsed.query)
        return query.get("q", [""])[0].strip()
    return url.strip()


def normalize_cookie(raw: dict) -> dict:
    cookie: dict = {
        "name": raw["name"],
        "value": raw["value"],
        "domain": raw.get("domain", ""),
        "path": raw.get("path", "/"),
        "secure": raw.get("secure", False),
        "httpOnly": raw.get("httpOnly", False),
    }
    expires = raw.get("expirationDate") or raw.get("expires")
    if expires is not None:
        cookie["expires"] = float(expires)
    raw_same_site = (raw.get("sameSite") or "").lower()
    if raw_same_site:
        cookie["sameSite"] = SAMESITE_MAP.get(raw_same_site, "None")
    return cookie


async def load_cookies(context, cookies_file: Path) -> bool:
    if not cookies_file.exists():
        return False
    with cookies_file.open("r", encoding="utf-8") as f:
        cookies = json.load(f)
    if not isinstance(cookies, list):
        return False
    await context.add_cookies([normalize_cookie(c) for c in cookies])
    return True


def normalize_instagram_url(raw_url: str) -> str:
    parsed = urlparse(raw_url)
    if "instagram.com" not in parsed.netloc.lower():
        return ""
    clean_path = re.sub(r"/+", "/", parsed.path).strip("/")
    if not clean_path:
        return ""
    first_segment = clean_path.split("/")[0]
    if first_segment.lower() in {"p", "reel", "tv", "stories", "explore"}:
        return ""
    return f"https://www.instagram.com/{first_segment}/"


def extract_instagram_username(instagram_url: str) -> str:
    return urlparse(instagram_url).path.strip("/").split("/")[0]


def normalize_twitter_url(raw_url: str) -> str:
    parsed = urlparse(raw_url)
    netloc = parsed.netloc.lower()
    if netloc not in {"twitter.com", "www.twitter.com", "x.com", "www.x.com"}:
        return ""
    clean_path = re.sub(r"/+", "/", parsed.path).strip("/")
    if not clean_path:
        return ""
    first_segment = clean_path.split("/")[0]
    if first_segment.lower() in {
        "i", "intent", "share", "hashtag", "search",
        "explore", "home", "notifications", "messages",
    }:
        return ""
    parts = clean_path.split("/")
    if len(parts) >= 2 and parts[1].lower() == "status":
        return ""
    return f"https://x.com/{first_segment}"


def extract_twitter_handle(twitter_url: str) -> str:
    return urlparse(twitter_url).path.strip("/").split("/")[0]


async def page_has_any_selector(page: Page, selectors: tuple) -> bool:
    for selector in selectors:
        if await page.locator(selector).count() > 0:
            return True
    return False


async def wait_for_links(page: Page, selector: str, timeout: int = 6000) -> None:
    try:
        await page.wait_for_selector(selector, timeout=timeout)
    except PlaywrightTimeoutError:
        pass


ALL_EXTERNAL_SELECTOR = f"{INSTAGRAM_LINK_SELECTOR}, {TWITTER_LINK_SELECTOR}"


async def get_instagram_link_from_about(page: Page) -> str:
    for link in await page.locator(INSTAGRAM_LINK_SELECTOR).all():
        href = await link.get_attribute("href") or ""
        resolved = normalize_instagram_url(extract_real_ig_link(href))
        if resolved:
            return resolved
    return ""


async def get_twitter_link_from_about(page: Page) -> str:
    for link in await page.locator(TWITTER_LINK_SELECTOR).all():
        href = await link.get_attribute("href") or ""
        resolved = normalize_twitter_url(extract_real_ig_link(href))
        if resolved:
            return resolved
    return ""


async def is_profile_dead(page: Page, instagram_url: str) -> tuple[bool, str]:
    try:
        response = await page.goto(instagram_url, timeout=20000, wait_until="domcontentloaded")
    except PlaywrightTimeoutError:
        return False, "instagram timeout"
    except Exception as exc:
        return False, f"instagram error: {exc}"

    if response is not None and response.status == 404:
        return True, "http 404"

    if "accounts/login" in page.url or "/login/" in page.url:
        return False, "instagram login wall"

    await page.wait_for_timeout(1000)
    lower_content = (await page.content()).lower()
    if any(marker in lower_content for marker in PROFILE_UNAVAILABLE_MARKERS):
        return True, "unavailable marker in html"

    live_selectors = (
        "header section",
        "header h2",
        "header h1",
        "article",
        "a[href*='/followers/']",
        "a[href*='/following/']",
        "button:has-text('Follow')",
        "button:has-text('Message')",
    )
    if await page_has_any_selector(page, live_selectors):
        return False, "profile elements found"

    return False, "no strong dead signal"


async def is_twitter_profile_dead(page: Page, twitter_url: str) -> tuple[bool, str]:
    try:
        response = await page.goto(twitter_url, timeout=20000, wait_until="domcontentloaded")
    except PlaywrightTimeoutError:
        return False, "twitter timeout"
    except Exception as exc:
        return False, f"twitter error: {exc}"

    if response is not None and response.status == 404:
        return True, "http 404"

    if "/i/flow/login" in page.url or "login" in page.url:
        return False, "twitter login wall"

    # primaryColumn exists on ALL x.com pages including error pages — not a live signal
    live_selectors = (
        "[data-testid='UserName']",
        "[data-testid='UserDescription']",
        "[data-testid='followButton']",
        "[data-testid='userFollowIndicator']",
        "[data-testid='UserProfileHeader_Items']",
    )
    error_selectors = (
        "[data-testid='empty_state_body_text']",
        "[data-testid='error-detail']",
    )
    wait_selectors = " , ".join(list(live_selectors) + list(error_selectors))
    try:
        await page.wait_for_selector(wait_selectors, timeout=10000)
    except PlaywrightTimeoutError:
        pass

    lower_content = (await page.content()).lower()

    # Twitter rate-limit / "something went wrong" pages have no live selectors —
    # treat as uncertain rather than dead to avoid false positives.
    if "something went wrong" in lower_content or "try again later" in lower_content:
        return False, "twitter rate limit or error page"

    if any(marker in lower_content for marker in TWITTER_UNAVAILABLE_MARKERS):
        return True, "unavailable marker in html"

    # error_selectors appear on deleted/suspended/non-existent profile pages
    if await page_has_any_selector(page, error_selectors):
        return True, "error state element found"

    if await page_has_any_selector(page, live_selectors):
        return False, "profile elements found"

    return False, "no strong dead signal"


async def process_channel(
    page: Page, youtube_url: str, check_twitter: bool = True
) -> tuple[FoundInstagram | None, FoundTwitter | None]:
    about_url = youtube_url.rstrip("/") + "/about"
    try:
        await page.goto(about_url, timeout=20000, wait_until="domcontentloaded")
    except PlaywrightTimeoutError:
        print("  - timeout on youtube /about")
        return None, None
    except Exception as exc:
        print(f"  - youtube error: {exc}")
        return None, None

    # One combined wait for any external link instead of two separate 6s waits
    await wait_for_links(page, ALL_EXTERNAL_SELECTOR, timeout=6000)

    instagram_url = await get_instagram_link_from_about(page)
    twitter_url = await get_twitter_link_from_about(page) if check_twitter else ""

    ig_result: FoundInstagram | None = None
    tw_result: FoundTwitter | None = None

    if not instagram_url:
        print("  - instagram not found")
    else:
        username = extract_instagram_username(instagram_url)
        if username:
            dead, reason = await is_profile_dead(page, instagram_url)
            if dead:
                print(f"  + dead instagram: @{username} ({reason})")
                ig_result = FoundInstagram(youtube_url, instagram_url, username)
            else:
                print(f"  - alive instagram: @{username} ({reason})")

    if not twitter_url:
        if check_twitter:
            print("  - twitter not found")
    else:
        handle = extract_twitter_handle(twitter_url)
        if handle:
            dead, reason = await is_twitter_profile_dead(page, twitter_url)
            if dead:
                print(f"  + dead twitter: @{handle} ({reason})")
                tw_result = FoundTwitter(youtube_url, twitter_url, handle)
            else:
                print(f"  - alive twitter: @{handle} ({reason})")

    return ig_result, tw_result


async def run() -> None:
    args = parse_args()
    input_file = Path(args.input)
    output_file = Path(args.output)
    cookies_file = Path(args.cookies)
    twitter_output_file = Path(args.twitter_output)
    tw_cookies_file = Path(args.tw_cookies)

    yt_links = read_links(input_file)
    if args.max > 0:
        yt_links = yt_links[: args.max]

    n_workers = max(1, args.workers)
    print(f"Loaded channels: {len(yt_links)}")
    print(f"Workers: {n_workers}")
    print(f"Output (Instagram): {output_file.resolve()}")
    if not args.skip_twitter:
        print(f"Output (Twitter): {twitter_output_file.resolve()}")

    async with async_playwright() as p:
        proxy_config = build_proxy_config(args)
        launch_args = {"headless": not args.headful}
        if proxy_config:
            launch_args["proxy"] = proxy_config
        
        browser = await p.chromium.launch(**launch_args)
        context_args = {
            "viewport": {"width": 1366, "height": 900},
            "user_agent": USER_AGENT,
        }
        if proxy_config:
            context_args["proxy"] = proxy_config
        
        context = await browser.new_context(**context_args)

        ig_loaded = await load_cookies(context, cookies_file)
        print(f"Instagram cookies loaded: {'yes' if ig_loaded else 'no'}")
        if not args.skip_twitter:
            tw_loaded = await load_cookies(context, tw_cookies_file)
            print(f"Twitter cookies loaded: {'yes' if tw_loaded else 'no'}")

        semaphore = asyncio.Semaphore(n_workers)
        saved = {"ig": 0, "tw": 0}

        async def handle(youtube_url: str, index: int) -> None:
            async with semaphore:
                page = await context.new_page()
                await page.route(
                    "**/*",
                    lambda route, _r=None: (
                        asyncio.ensure_future(route.abort())
                        if route.request.resource_type in {"image", "media", "font", "stylesheet"}
                        else asyncio.ensure_future(route.continue_())
                    ),
                )
                print(f"\n[{index}/{len(yt_links)}] {youtube_url}")
                try:
                    ig_result, tw_result = await process_channel(page, youtube_url, not args.skip_twitter)
                    # Write immediately on find — don't wait for all 433 to finish
                    if ig_result:
                        append_result(output_file, ig_result)
                        saved["ig"] += 1
                    if tw_result:
                        append_twitter_result(twitter_output_file, tw_result)
                        saved["tw"] += 1
                finally:
                    await page.close()

        pause_every = args.pause_every if args.pause_every > 0 else len(yt_links)
        for batch_start in range(0, len(yt_links), pause_every):
            batch = yt_links[batch_start:batch_start + pause_every]
            tasks = [handle(url, batch_start + i + 1) for i, url in enumerate(batch)]
            await asyncio.gather(*tasks)
            if batch_start + pause_every < len(yt_links):
                print(f"\nPausing {args.pause_seconds}s after {batch_start + len(batch)} links...")
                await asyncio.sleep(args.pause_seconds)

        await browser.close()

    print(f"\nDone. Dead Instagram profiles found: {saved['ig']}")
    if not args.skip_twitter:
        print(f"Done. Dead Twitter/X profiles found: {saved['tw']}")


if __name__ == "__main__":
    asyncio.run(run())
