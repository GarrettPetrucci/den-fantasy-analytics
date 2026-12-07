#!/usr/bin/env python3
"""Collect FantasyPros weekly RK and PROJ. FPTS (R2P) from rankings pages.

Rankings use validated ecrData year/week/position/scoring and rank_ecr.
Projected PPR Points comes from the same dataset's r2p_pts (PROJ. FPTS), at
source precision. Rankings Page Points retains that exact value for validation.
Separate /nfl/projections/ FPTS remains an archived, inactive point methodology.
Missing rankings-page projections stay blank; no alternative points are substituted.
Rank is computed by points, with competition ties; FantasyPros Rank remains ECR.

All six positions must validate before replacing a saved source CSV. Requested
future/historical periods never fall back to the current week. Existing source
CSVs receive recoverable backups before atomic replacement.
Run: python fantasypros_projections.py --season 2026 --week 1
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import sys
import tempfile
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

if __package__:
    from .acquisition_window import guarded_open
else:
    from acquisition_window import guarded_open

try:
    from .storage_paths import ROOT, DATA_ROOT
except ImportError:
    from storage_paths import ROOT, DATA_ROOT
try:
    from .source_storage import backup_files, period_folder
    from .draftshark_projections import Document
except ImportError:
    from source_storage import backup_files, period_folder
    from draftshark_projections import Document
PAGES = {
    "QB": "qb", "WR": "ppr-wr", "RB": "ppr-rb",
    "TE": "ppr-te", "K": "k", "DST": "dst",
}
FIELDS = [
    "Rank", "Player Name", "Position", "Team", "Opponent",
    "Projected PPR Points", "FantasyPros Rank", "Source", "Season", "Week",
    "Player ID", "Game Status", "Scoring", "Points Field", "Source URL",
    "Source Updated At UTC", "Retrieved At UTC", "Dataset Complete",
    "Rankings Page Points", "Projection Source URL", "Projection Updated At", "Projection Coverage",
]
TEAM_ALIASES = {"JAX": "JAC", "WSH": "WAS", "LA": "LAR"}
VALID_TEAMS = set("ARI ATL BAL BUF CAR CHI CIN CLE DAL DEN DET GB HOU IND "
                  "JAC KC LV LAC LAR MIA MIN NE NO NYG NYJ PHI PIT SF SEA "
                  "TB TEN WAS FA".split())


class CollectorError(Exception):
    pass


def source_url(position, season, week):
    return (f"https://www.fantasypros.com/nfl/rankings/{PAGES[position]}.php?"
            + urlencode({"year": season, "week": week}))


def projection_url(position, season, week):
    return (f'https://www.fantasypros.com/nfl/projections/{position.lower()}.php?'
            + urlencode({'week': week, 'scoring': 'PPR', 'year': season}))


def parse_projections(html, position, season, week):
    """Read the public FPTS cells, validating response metadata rather than URLs.

    The projection page has no season selector. Its consensus update year is
    required; footer/copyright year alone does not establish dataset provenance.
    Public tables can be limited to ten players; never invent the hidden rows.
    """
    doc = Document(html).root
    titles = doc.find_all('title')
    title = titles[0].text() if titles else ''
    if not re.search(rf'\bWeek\s+{week}\b', title) or not re.search(rf'\b{position}\b', title):
        raise CollectorError(f'{position}: projections returned another week or position: {title!r}.')
    inputs = {n.attrs.get('name'): n.attrs.get('value') for n in doc.find_all('input')}
    if inputs.get('week') != str(week) or inputs.get('scoring') != 'PPR':
        raise CollectorError(f'{position}: projections week/PPR selection could not be verified.')
    updates = [n.attrs.get('datetime', '') for h in doc.find_all('h2')
               if 'Consensus last updated' in h.text() for n in h.find_all('time')]
    next_january = len(updates) == 1 and week >= 17 and updates[0].startswith(f'{season+1}-01-')
    if len(updates) != 1 or (not updates[0].startswith(f'{season}-') and not next_january):
        raise CollectorError(f'{position}: projection dataset season {season} could not be verified.')
    tables = doc.find_all('table', id='data')
    if len(tables) != 1:
        raise CollectorError(f'{position}: projection table missing or ambiguous.')
    headers = [n.text().strip() for n in tables[0].find_all('th')]
    if headers.count('FPTS') != 1:
        raise CollectorError(f'{position}: FPTS column missing or ambiguous.')
    index = headers.index('FPTS')
    points = {}
    for row in tables[0].find_all('tr'):
        cells = row.find_all('td')
        if not cells or not row.attrs.get('class', '').startswith('mpb-player-'):
            continue
        if len(cells) != len(headers):
            raise CollectorError(f'{position}: malformed projection row.')
        match = re.search(r'\bmpb-player-(\d+)\b', row.attrs['class'])
        player_id = int(match[1])
        links = cells[0].find_all('a')
        if not links:
            raise CollectorError(f'{position}: projection identity missing.')
        name = links[0].attrs.get('fp-player-name') or links[0].text().strip()
        team = normalize_team(cells[0].text().replace(links[0].text(), '', 1))
        if position == 'DST':
            try:
                from .weekly_consensus import TEAM_NAMES
            except ImportError:
                from weekly_consensus import TEAM_NAMES
            team = next((code for code, full in TEAM_NAMES.items() if full == name), '')
        value = cells[index].attrs.get('data-sort-value', cells[index].text()).strip()
        if value in ('', '-', '--', 'N/A'):
            value = ''
        else:
            try:
                value = Decimal(value)
            except InvalidOperation as exc:
                raise CollectorError(f'{position}: invalid FPTS.') from exc
            if not value.is_finite():
                raise CollectorError(f'{position}: nonfinite FPTS.')
        if player_id in points or team not in VALID_TEAMS:
            raise CollectorError(f'{position}: duplicate projection ID or invalid team.')
        points[player_id] = (value, name, team)
    if not points:
        raise CollectorError(f'{position}: no published projection rows.')
    return points, updates[0]


def collect_position(position, season, week):
    rows = parse_page(fetch_html(source_url(position, season, week)), position, season, week)
    coverage = sum(row['Projected PPR Points'] != '' for row in rows)
    for row in rows:
        row['Rankings Page Points'] = row['Projected PPR Points']
        row['Projection Source URL'] = row['Source URL']
        row['Projection Updated At'] = row['Source Updated At UTC']
        row['Projection Coverage'] = f'{coverage}/{len(rows)} rankings-page R2P records'
    return rows


def fetch_html(url, *, request_guard=None):
    for attempt in range(3):
        try:
            request = Request(url, headers={
                "User-Agent": "Mozilla/5.0 (compatible; WeeklyRankingsCollector/2.0)",
                "Accept": "text/html",
            })
            opened = (guarded_open(request, timeout=30, guard=request_guard)
                      if request_guard is not None else urlopen(request, timeout=30))
            with opened as response:
                return response.read().decode("utf-8")
        except HTTPError as exc:
            if exc.code not in {429, 500, 502, 503, 504} or attempt == 2:
                raise CollectorError(f"HTTP {exc.code} fetching {url}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            if attempt == 2:
                raise CollectorError(f"Download failed: {url}: {exc}") from exc
        time.sleep(2 ** attempt)
    raise CollectorError("Download failed.")


def extract_dataset(html):
    # Decode JSON; never execute page JavaScript or use eval(). raw_decode
    # handles nested braces and trailing JavaScript without a fragile regex.
    matches = list(re.finditer(r"\b(?:var|let|const)\s+ecrData\s*=\s*", html))
    if len(matches) != 1:
        raise CollectorError("Expected one public ecrData dataset; the page may have changed.")
    try:
        data, _ = json.JSONDecoder(parse_float=Decimal).raw_decode(html[matches[0].end():].lstrip())
    except json.JSONDecodeError as exc:
        raise CollectorError("The embedded rankings data is not valid JSON.") from exc
    if not isinstance(data, dict):
        raise CollectorError("Unexpected rankings data format.")
    return data


def integer(value, label):
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise CollectorError(f"Invalid {label}: {value!r}") from exc


def normalize_team(value):
    value = str(value or "").strip().upper()
    return TEAM_ALIASES.get(value, value)


def parse_page(html, position, season, week):
    data = extract_dataset(html)
    if (data.get("sport") != "NFL" or
            data.get("ranking_type_name") != "weekly" or
            data.get("position_id") != position):
        raise CollectorError(f"{position}: incorrect sport, ranking type, or position.")
    if (integer(data.get("year"), "season") != season or
            integer(data.get("week"), "week") != week):
        raise CollectorError(f"{position}: requested {season} week {week}; source returned "
                             f"{data.get('year')} week {data.get('week')}.")
    expected_scoring = "PPR" if position in {"RB", "WR", "TE"} else "STD"
    if data.get("scoring") != expected_scoring:
        raise CollectorError(f"{position}: expected {expected_scoring}, "
                             f"received {data.get('scoring')!r}.")
    players = data.get("players")
    count = integer(data.get("count"), "player count")
    if not isinstance(players, list) or not players or len(players) != count:
        raise CollectorError(f"{position}: incomplete or missing player list.")
    if count <= 10:
        raise CollectorError(f"{position}: suspiciously short player list ({count}); "
                             "refusing to overwrite the complete CSV.")
    updated = ""
    if data.get("last_updated_ts") is not None:
        try:
            updated = datetime.fromtimestamp(float(data["last_updated_ts"]), timezone.utc).isoformat()
        except (TypeError, ValueError, OverflowError, OSError) as exc:
            raise CollectorError(f"{position}: invalid update timestamp.") from exc
    retrieved = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows, seen = [], {}
    for player in players:
        if not isinstance(player, dict):
            raise CollectorError(f"{position}: malformed player record.")
        player_id = integer(player.get("player_id"), "player ID")
        name = str(player.get("player_name") or "").strip()
        if not name:
            raise CollectorError(f"{position}: missing player name for ID {player_id}.")
        # A rankings page can include players whose primary position differs
        # from their fantasy eligibility. Require explicit source support for
        # this page's position; never infer eligibility from the display name.
        eligibility = {p.strip() for p in str(player.get("player_eligibility") or "").split(",")}
        if player.get("player_position_id") != position and not (
                position in eligibility and
                re.fullmatch(re.escape(position) + r"\d+", str(player.get("pos_rank") or ""))):
            raise CollectorError(f"{position}: unsupported player position for {name!r} (ID {player_id}).")
        # Compare the entire source record, including profile/team/position and
        # ranking values. Only identical representations of one provider ID may
        # collapse; any conflicting duplicate remains a fail-closed error.
        if player_id in seen:
            if player != seen[player_id]:
                raise CollectorError(f"{position}: conflicting records for player ID {player_id} ({name!r}).")
            continue
        seen[player_id] = player
        team = normalize_team(player.get("player_team_id"))
        opponent = normalize_team(player.get("player_opponent_id"))
        if team not in VALID_TEAMS or (opponent and opponent not in VALID_TEAMS - {"FA"}):
            raise CollectorError(f"{position}: unknown team/opponent for {name}.")
        status = player.get("player_game_status") or "No scheduled game"
        if status == "scheduled" and (not opponent or opponent == team):
            raise CollectorError(f"{position}: scheduled opponent missing/invalid for {name}.")
        raw_points = player.get("r2p_pts")
        points = ""
        if raw_points not in (None, "", "-", "--", "N/A"):
            try:
                points = Decimal(str(raw_points))
            except (TypeError, ValueError, InvalidOperation) as exc:
                raise CollectorError(f"{position}: invalid points for {name}.") from exc
            if not points.is_finite():
                raise CollectorError(f"{position}: nonfinite points for {name}.")
        rows.append({
            "Player Name": name, "Position": position, "Team": team,
            "Opponent": opponent, "Projected PPR Points": points,
            "FantasyPros Rank": integer(player.get("rank_ecr"), "FantasyPros rank"),
            "Source": "FantasyPros", "Season": season, "Week": week,
            "Player ID": player_id, "Game Status": status,
            "Scoring": expected_scoring, "Points Field": "rankings:r2p_pts",
            "Source URL": source_url(position, season, week),
            "Source Updated At UTC": updated, "Retrieved At UTC": retrieved,
            "Dataset Complete": True,
        })
    return rows


def assign_ranks(rows):
    ranked = []
    for position in PAGES:
        group = sorted((r for r in rows if r["Position"] == position), key=lambda r: (
            r["Projected PPR Points"] == "",
            -r["Projected PPR Points"] if r["Projected PPR Points"] != "" else 0,
            r["FantasyPros Rank"], r["Player Name"],
        ))
        previous, rank = None, 0
        for index, row in enumerate(group, 1):
            points = row["Projected PPR Points"]
            if points == "":
                row["Rank"] = ""
            else:
                if points != previous:
                    rank = index
                row["Rank"] = rank
                previous = points
            ranked.append(row)
    return ranked


def save_csv(rows, output, fields=None):
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8-sig", newline="",
                                         dir=output.parent, suffix=".tmp", delete=False) as file:
            temporary = Path(file.name)
            writer = csv.DictWriter(file, fieldnames=fields or FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        backup_files([output])
        os.replace(temporary, output)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--season", type=int)
    parser.add_argument("--week", type=int)
    parser.add_argument("--output-dir", type=Path, default=DATA_ROOT)
    args = parser.parse_args()
    try:
        season = args.season if args.season is not None else int(input("NFL season (e.g. 2026): "))
        week = args.week if args.week is not None else int(input("NFL week (1-18): "))
        if not 2000 <= season <= 2100 or not 1 <= week <= 18:
            raise CollectorError("Enter a season from 2000-2100 and a week from 1-18.")
        rows = []
        for position in PAGES:
            print(f"Collecting {position}...")
            group = collect_position(position, season, week)
            rows.extend(group)
            print(f"  {len(group)} players")
            time.sleep(0.5)
        output = period_folder(season, week, args.output_dir) / "fantasypros_projections.csv"
        save_csv(assign_ranks(rows), output)
        print(f"\nSaved {len(rows)} players: {output.resolve()}")
        print('Ranks: expert consensus (rank_ecr). Consensus points input: rankings-page R2P.')
        return 0
    except (CollectorError, ValueError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nCancelled; existing CSV remains unchanged.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
