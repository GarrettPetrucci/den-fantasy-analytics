"""Bounded publisher discovery from HTML, RSS, Atom, and verified game recaps."""
import re
from urllib.parse import urljoin, urlparse
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup

from .base import OFFICIAL_TEAMS, canonical_url, source_tier
from ..injury_common import normalize

class FreeDiscovery:
    def __init__(self, context, *, fetch, pages=(), feeds=(), observations=(), saved_sources=None):
        self.context, self.fetch = context, fetch
        self.pages, self.feeds = list(pages), list(feeds)
        self.entries, self.log = {}, []
        self.observations = observations
        self.saved_sources = saved_sources or {}
        self.loaded = False

    def page(self, url):
        body, final = self.fetch(url)
        self.log.append({"url": url})
        return body.decode("utf-8", errors="replace"), final

    def add(self, url, title="", team=None, published=None, seed=False):
        url = canonical_url(url)
        if urlparse(url).scheme != "https" or source_tier(url) is None:
            return
        self.entries[url] = {"url": url, "title": title[:300], "team": team, "published": published, "seed": seed}

    def load(self):
        if self.loaded:
            return
        selected = self.context["teams"]
        pages = [{"url": "https://www.nfl.com/news/all-news"},
                 *({"url": "https://www." + OFFICIAL_TEAMS[t] + "/news/", "team": t} for t in selected if t in OFFICIAL_TEAMS),
                 *self.pages]
        feeds = [{"url": "https://www.espn.com/espn/rss/nfl/news"}, *self.feeds]
        for game in self.context["games"]:
            self.add(f"https://www.espn.com/nfl/recap/_/gameId/{game['id']}",
                     f"{game['away']} {game['home']} Week {game['week']} {game['date'][:10]} injury game recap", seed=True)
        for source in self.saved_sources.values():
            if source.get("url") and source.get("type") not in {"local_data", "photo", "schedule"}:
                self.add(source["url"], source.get("name", "") + " saved injury reporting", seed=True)
        for observation in self.observations:
            if observation.get("team") in selected and observation.get("source_url"):
                # The full league practice table is already collected locally;
                # it cannot establish an in-game injury and is not an article.
                if "/injuries" not in urlparse(observation["source_url"]).path:
                    self.add(observation["source_url"], observation.get("player_name", "") + " injury update", observation["team"], seed=True)
        for entry in [*pages, *feeds]:
            if entry.get("team") and entry["team"] not in selected:
                continue
            url = entry["url"]
            if source_tier(url) is None:
                self.log.append({"url": url, "unavailable": "Untrusted publisher"})
                continue
            try:
                body, final = self.page(url)
                if urlparse(final).scheme != "https" or source_tier(final) is None:
                    raise ValueError("Publisher redirect outside trusted sources")
                if entry in feeds:
                    tree = ET.fromstring(body)
                    items = list(tree.iter("item"))[:250]
                    for item in items:
                        link = item.findtext("link")
                        if link:
                            self.add(link, item.findtext("title") or "", entry.get("team"), item.findtext("pubDate"))
                    # Atom feeds are also supported.
                    ns = {"a": "http://www.w3.org/2005/Atom"}
                    for item in tree.findall("a:entry", ns)[:250]:
                        link = item.find("a:link", ns)
                        if link is not None and link.get("href"):
                            self.add(link.get("href"), item.findtext("a:title", "", ns), entry.get("team"), item.findtext("a:published", None, ns))
                else:
                    soup = BeautifulSoup(body, "html.parser")
                    for link in soup.find_all("a", href=True)[:1500]:
                        target = urljoin(final, link["href"])
                        path = urlparse(target).path
                        title = link.get_text(" ", strip=True)
                        if any(word in title.lower() for word in ("photos:", "top shots:", "where to watch")):
                            continue
                        if ("/news/" in path or "/story/" in path or "/nfl/recap/" in path) and path.rstrip("/") != urlparse(final).path.rstrip("/"):
                            self.add(target, title, entry.get("team"))
            except (OSError, ValueError, ET.ParseError) as exc:
                self.log.append({"url": url, "unavailable": type(exc).__name__})
        self.loaded = True

    def search(self, query):
        self.load()
        words = set(re.findall(r"[a-z0-9]+", query.lower())) - {"nfl", "game", "week", "the", "at", "since", "through"}
        relevant_names = [normalize(r["name"]) for r in self.context.get("roster", []) if normalize(r["name"]) in normalize(query)]
        scored = []
        earliest = self.context.get("research_start_date") or min((g["date"][:10] for g in self.context["games"]), default=f"{self.context['season']}-01-01")
        for entry in self.entries.values():
            haystack = entry["title"].lower() + " " + entry["url"].lower() + " " + str(entry.get("team") or "").lower()
            # Exclude explicitly dated other-season/old posts before local inference.
            match = re.search(r"/(20\d\d)/(\d\d?)/(\d\d?)/", entry["url"])
            if match:
                date = f"{match[1]}-{int(match[2]):02d}-{int(match[3]):02d}"
                if date < earliest or date > self.context["as_of"][:10]:
                    continue
            score = sum(len(word) >= 2 and word in haystack for word in words)
            score += 20 * sum(name in normalize(haystack) for name in relevant_names)
            if "/recap/" in entry["url"]:
                score += 4
            if entry["seed"] or score >= 2 or ("injur" in haystack and (not entry["team"] or entry["team"] in self.context["teams"])):
                scored.append((score + (2 if "injur" in haystack else 0), entry))
        return [entry for score, entry in sorted(scored, key=lambda pair: (-pair[0], source_tier(pair[1]["url"]), pair[1]["url"]))]
