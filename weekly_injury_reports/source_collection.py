"""Reusable intake from the league and configured CBS, ESPN, and team endpoints."""
from hashlib import sha256
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

from .intake_sources import cbs_depth, cbs_injuries, espn_depth, espn_roster
from .official_nfl import matchup_reports, parse_report, report_identity
from .official_team_practice import PracticeValidationError, parse_team_practice_history
from bs4 import BeautifulSoup


def fetch_http(url):
    request = Request(url, headers={"User-Agent": "DenFantasyInjuryCollector/1.0"})
    with urlopen(request, timeout=40) as response:
        return response.read(), dict(response.headers)


def capture_league(season, week, *, fetch, observed_at):
    """Return qualified league facts with coverage and a raw response receipt."""
    if not 2000 <= season <= 2100 or not 1 <= week <= 18:
        raise ValueError("Expected a regular-season reporting period")
    url = f"https://www.nfl.com/injuries/league/{season}/reg{week}"
    body, _ = fetch(url)
    facts = parse_report(body, season, week, url, observed_at=observed_at)
    units = BeautifulSoup(body, "html.parser").select("section.nfl-o-injury-report__unit")
    unpublished = [teams for teams, tables in map(matchup_reports, units) if tables is None]
    return {
        "url": url, "sha256": sha256(body).hexdigest(), "source_period": report_identity(body),
        "coverage": "partial" if unpublished else "complete", "unpublished_matchups": unpublished,
        "observed_at": observed_at, "facts": facts,
    }


def collect_team_practice(season, week, team, teams, *, fetch, observed_at, acquisition):
    """Validate team ownership and preserve explicit participation cells."""
    if acquisition not in {"live", "archived_response", "synthetic"}:
        raise ValueError("Unsupported source acquisition mode")
    spec = teams[team]
    official_site = spec["official_site"]
    url = spec.get("official_practice_url") or urljoin(official_site, "team/injury-report/")
    source, expected = urlsplit(url), urlsplit(official_site)
    if (source.scheme != "https" or not source.hostname or not expected.hostname
            or source.hostname.removeprefix("www.") != expected.hostname.removeprefix("www.")):
        raise PracticeValidationError("wrong_team", "Official source does not belong to configured team")
    body, _ = fetch(url)
    parsed = parse_team_practice_history(body, season, week, url, team_registry=teams)
    if parsed["reporting_team"] != team:
        raise PracticeValidationError("wrong_team", "Unexpected reporting team")
    # Opponent tables validate the matchup, but the report only owns one team.
    owned = [player for player in parsed["players"] if player["team"] == team]
    sessions = sum(len(player["practice_observations"]) for player in owned)
    return dict(parsed, players=owned, acquisition=acquisition, ingested_at=observed_at,
                original_retrieved_at=observed_at if acquisition == "live" else None,
                status="validated" if sessions else "no_published_report",
                complete_practice_history=False)


def collect_roster_depth(season, week, team, teams, *, fetch, league_injuries=None, root):
    """Keep the private intake's CBS team fallback and CBS-to-ESPN depth policy."""
    spec = teams[team]
    sources = {}

    def parse(kind, url, parser):
        body, _ = fetch(url)
        data = parser(body)
        sources[kind] = dict(url=url, sha256=sha256(body).hexdigest())
        return data

    injuries = (league_injuries or {}).get(team)
    if injuries is None:
        injuries = parse("injuries_fallback", spec["cbs_injuries"], lambda body: cbs_injuries(
            body, season, week, team, root=root, team_registry=teams)[team])
    roster = parse("roster", spec["roster"], lambda body: espn_roster(body, season, week, team))
    try:
        depth = parse("depth", spec["depth"], lambda body: cbs_depth(body, season, team, team_registry=teams))
    except (OSError, ValueError):
        depth = parse("depth_fallback", spec["depth_fallback"], lambda body: espn_depth(body, season, team))
    return dict(injuries=injuries, roster=roster, depth=depth, sources=sources)


def collect_cbs_league(season, week, url, teams, *, fetch, root):
    body, _ = fetch(url)
    return cbs_injuries(body, season, week, root=root, team_registry=teams)
