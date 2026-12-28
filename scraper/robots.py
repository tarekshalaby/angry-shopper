"""
What a site lets our bot read: its robots.txt (RFC 9309).

Every scraper calls check() before it reads a site. If the site keeps our bot out, or asks for a slower
pace than ours, that scraper stops and health.py reports the store once its prices are old. The page
about our bot (web/app/bot/page.tsx) promises this.
"""

import asyncio
import re
from collections.abc import Awaitable, Callable

import httpx

BOT = "angryshopper"
OPEN_TO_US = {"mcprod.seoudisupermarket.com"}   # closed to bots in general, but we may read it
ATTEMPTS = 3

Rule = tuple[str, bool]     # path pattern, whether it allows


def rules(text: str, general: bool = True) -> tuple[list[Rule], float]:
    """The rules and crawl delay that apply to us: those naming our bot, or else those for all bots ("*"),
    unless the general ones don't concern us."""
    groups: dict[str, tuple[list[Rule], list[float]]] = {}
    names: list[str] = []
    naming = False          # still in the lines that say whom the next rules are for
    for line in text.lstrip("\ufeff").splitlines():
        key, _, value = line.partition("#")[0].partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            names = (names if naming else []) + [value.partition("/")[0].strip().lower()]
            naming = True
            groups.setdefault(names[-1], ([], []))
        elif key in ("allow", "disallow", "crawl-delay"):
            naming = False
            for found, delays in (groups[name] for name in names):
                if key == "crawl-delay":
                    delays += [float(value)] if re.fullmatch(r"\d+(\.\d+)?", value) else []
                elif value:         # an empty Disallow closes nothing
                    found.append((value, key == "allow"))
    found, delays = groups.get(BOT) or (general and groups.get("*")) or ([], [])
    return found, max(delays, default=0)


def fits(pattern: str, path: str) -> bool:
    regex = ".*".join(re.escape(part) for part in pattern.removesuffix("$").split("*"))
    return bool((re.fullmatch if pattern.endswith("$") else re.match)(regex, path))


def allowed(found: list[Rule], path: str) -> bool:
    """The longest pattern that fits decides; between two equally long ones, the one that allows."""
    return max(((len(pattern), allows) for pattern, allows in found if fits(pattern, path)), default=(0, True))[1]


def refusal(answer: httpx.Response, urls: tuple[str, ...], pace: float) -> str | None:
    """Why we may not read these addresses, or None if we may."""
    if answer.is_client_error:
        return None         # the site has no rules for us, so nothing is off limits
    if not answer.is_success:
        return f"can't be read (HTTP {answer.status_code})"
    found, delay = rules(answer.text, general=httpx.URL(urls[0]).host not in OPEN_TO_US)
    for url in urls:
        path = httpx.URL(url).raw_path.decode()
        if not allowed(found, path):
            return f"keeps our bot out of {path}"
    return f"asks for {delay:g} s between requests; we wait {pace:g} s" if delay > pace else None


async def check(client: httpx.AsyncClient, *urls: str, pace: float,
                proof: Callable[[], Awaitable[dict[str, str]]] | None = None) -> None:
    """Raise unless the site lets our bot read these addresses (all of one site) at this pace. proof makes the
    headers that sign a request, for a site that checks our signature."""
    site = httpx.URL(urls[0])
    why: str | None = None
    for attempt in range(ATTEMPTS):
        await asyncio.sleep(pace + 10 * attempt)
        try:
            answer = await client.get(site.join("/robots.txt"), headers=await proof() if proof else None,
                                      follow_redirects=True)
        except (httpx.HTTPError, RuntimeError) as e:
            why = f"can't be read ({e!r})"
            continue
        why = refusal(answer, urls, pace)
        if not answer.is_server_error:
            break
    if why:
        raise RuntimeError(f"{site.host}'s robots.txt {why}")
