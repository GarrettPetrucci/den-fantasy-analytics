"""Provider protocol, bounded HTTP requests, and trusted source policy."""
import ipaddress
import json
import socket
import time
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode
from urllib.request import Request, urlopen, HTTPRedirectHandler, build_opener


class ResearchProviderError(RuntimeError):
    pass


class ResearchProvider(Protocol):
    name: str
    cache_identity: str
    def search_web(self, query: str) -> list[dict]: ...
    def extract_claims(self, document: dict, context: dict) -> dict: ...
    def verify_claims(self, document: dict, claims: list[dict], context: dict) -> list[str]: ...
    def analyze_case(self, evidence: dict) -> dict: ...


OFFICIAL_TEAMS = {
    "ARI": "azcardinals.com", "ATL": "atlantafalcons.com", "BAL": "baltimoreravens.com",
    "BUF": "buffalobills.com", "CAR": "panthers.com", "CHI": "chicagobears.com",
    "CIN": "bengals.com", "CLE": "clevelandbrowns.com", "DAL": "dallascowboys.com",
    "DEN": "denverbroncos.com", "DET": "detroitlions.com", "GB": "packers.com",
    "HOU": "houstontexans.com", "IND": "colts.com", "JAX": "jaguars.com",
    "KC": "chiefs.com", "LAC": "chargers.com", "LAR": "therams.com", "LV": "raiders.com",
    "MIA": "miamidolphins.com", "MIN": "vikings.com", "NE": "patriots.com",
    "NO": "neworleanssaints.com", "NYG": "giants.com", "NYJ": "newyorkjets.com",
    "PHI": "philadelphiaeagles.com", "PIT": "steelers.com", "SEA": "seahawks.com",
    "SF": "49ers.com", "TB": "buccaneers.com", "TEN": "tennesseetitans.com", "WAS": "commanders.com",
}
REPUTABLE = {"espn.com", "cbssports.com", "nbcsports.com", "nfl.com", "apnews.com",
             "reuters.com", "si.com", "theathletic.com", "nytimes.com", "atozsports.com"}
EDITORIAL = {"rotowire.com", "fantasypros.com", "draftkings.com", "draftsharks.com", "yahoo.com"}
BEAT_REPORTING = {"latimes.com", "sandiegouniontribune.com", "kansascity.com", "denverpost.com", "reviewjournal.com"}


def domain_matches(host, domain):
    return host == domain or host.endswith("." + domain)


def source_tier(url):
    host = (urlparse(url).hostname or "").lower()
    if any(domain_matches(host, d) for d in {"nfl.com", *OFFICIAL_TEAMS.values()}):
        return 1
    if any(domain_matches(host, d) for d in REPUTABLE):
        return 2
    if any(domain_matches(host, d) for d in BEAT_REPORTING):return 3
    if any(domain_matches(host, d) for d in EDITORIAL):
        return 4
    return None


def canonical_url(url):
    parts = urlparse(url)
    params = [(k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith("utm_") and k not in {"fbclid", "gclid"}]
    return urlunparse((parts.scheme.lower(), parts.netloc.lower(), parts.path, "", urlencode(params), ""))


def public_https(url):
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.port not in {None, 443}:
        raise ValueError("Sources must use public HTTPS URLs without credentials.")
    addresses = socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
        raise ValueError("Private or local source addresses are not allowed.")


class PublicRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        public_https(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_bytes(url, *, limit=8_000_000, timeout=25):
    public_https(url)
    request = Request(url, headers={"User-Agent": "DenFantasyResearch/2.0"})
    with build_opener(PublicRedirects()).open(request, timeout=timeout) as response:
        body = response.read(limit + 1)
        if len(body) > limit:
            raise ValueError("Source response exceeds size limit.")
        return body, response.geturl()


def post_json(url, payload, headers, *, retries=2):
    encoded = json.dumps(payload, allow_nan=False).encode()
    for attempt in range(retries + 1):
        try:
            with urlopen(Request(url, data=encoded, headers=headers), timeout=180) as response:
                return json.load(response)
        except HTTPError as exc:
            # Never echo request headers, the key or the raw response to the console.
            if exc.code in {401, 403}:
                raise ResearchProviderError(f"Local research service rejected access (HTTP {exc.code}). Check local Ollama configuration.") from None
            if exc.code not in {429, 500, 502, 503, 504} or attempt == retries:
                raise ResearchProviderError(f"Local Ollama request failed (HTTP {exc.code}); check the installed model and local service.") from None
        except (URLError, TimeoutError) as exc:
            if attempt == retries:
                raise ResearchProviderError(f"Local Ollama unavailable: {type(exc).__name__}. Check the local service.") from None
        time.sleep(min(2 ** attempt, 4))
