"""Official NFL report parsing and an injectable, fixture-first acquisition boundary."""
from datetime import datetime, timedelta
import hashlib
import json
import re
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

FACTS = ['observation_key', 'player_id', 'player_id_namespace', 'player_name', 'team',
         'position', 'season', 'week', 'season_type', 'game_id', 'opponent',
         'game_context', 'injury_description', 'practice_date', 'practice_participation',
         'game_designation', 'active_status', 'game_exit', 'return_status',
         'ruled_out_details', 'quarter', 'game_clock', 'source_url', 'player_profile_url',
         'source_published_at', 'source_updated_at']


PRACTICE = {'': '', 'Did Not Participate In Practice': 'DNP',
            'Limited Participation in Practice': 'LP', 'Full Participation in Practice': 'FP'}


DESIGNATIONS = {'', 'Out', 'Doubtful', 'Questionable'}


NFL_TEAMS = set('AZ ATL BAL BUF CAR CHI CIN CLE DAL DEN DET GB HOU IND JAX KC LAC LAR LV MIA MIN NE NO NYG NYJ PHI PIT SEA SF TB TEN WAS'.split())


def matchup_reports(unit):
    """Return two team-aligned tables (None means explicitly no injuries).

    An entirely unpublished matchup returns None. A missing side in a published
    matchup is an error, not evidence of a healthy team or a bye.
    """
    teams = [x.get_text(strip=True) for x in unit.select('.nfl-c-matchup-strip__team-abbreviation')]
    teams = [{'JAC': 'JAX', 'ARI': 'AZ', 'WSH': 'WAS'}.get(x, x) for x in teams]
    if len(teams) != 2 or len(set(teams)) != 2 or not set(teams) <= NFL_TEAMS:
        raise ValueError(f'Malformed matchup teams: {teams}; preserving existing log.')
    titles = unit.select('.nfl-t-stats__title')
    tables = unit.find_all('table')
    markers = unit.select('.nfl-o-no-results__text')
    if not tables and not markers:
        return teams, None
    if not titles:
        # Older/minimal reports with two tables still have unambiguous ordering.
        if len(tables) == 2 and not markers:
            return teams, tables
        raise ValueError(f'Incomplete matchup structure for {teams}; preserving existing log.')
    names = unit.select('.nfl-c-matchup-strip__team-fullname')
    if len(titles) != 2 or (names and (len(names) != 2 or any(
            title.get_text(' ', strip=True) != name.get_text(' ', strip=True)
            for title, name in zip(titles, names)))):
        raise ValueError(f'Malformed team report headings for {teams}; preserving existing log.')
    reports, consumed_tables, consumed_markers = [], [], []
    for title in titles:
        side_tables, side_markers = [], []
        for sibling in title.next_siblings:
            if not getattr(sibling, 'select', None):
                continue
            if 'nfl-t-stats__title' in sibling.get('class', []):
                break
            side_tables.extend(([sibling] if sibling.name == 'table' else []) + sibling.find_all('table'))
            side_markers.extend(sibling.select('.nfl-o-no-results__text'))
        if len(side_tables) == 1 and not side_markers:
            reports.append(side_tables[0])
        elif not side_tables and len(side_markers) == 1 and side_markers[0].get_text(' ', strip=True) == 'No Injuries Reported':
            reports.append(None)
        else:
            raise ValueError(f'Incomplete matchup structure for {teams}; preserving existing log.')
        consumed_tables.extend(side_tables)
        consumed_markers.extend(side_markers)
    if len(consumed_tables) != len(tables) or len(consumed_markers) != len(markers):
        raise ValueError(f'Unassigned team report content for {teams}; preserving existing log.')
    return teams, reports


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def report_identity(body):
    """Read the publisher's period; a requested URL is not period evidence."""
    soup = BeautifulSoup(body, 'html.parser')
    title = soup.title.get_text(' ', strip=True) if soup.title else ''
    periods = re.findall(r'\bWeek (\d+)\b.*?\b(\d{4}) Season\b', title)
    if len(periods) != 1:
        raise ValueError(f'Missing or ambiguous source season/week: {title}')
    week, season = map(int, periods[0])
    headings = {int(m.group(1)) for h in soup.select('h1, h2')
                if (m := re.search(r'\bInjuries\s*-\s*WEEK\s+(\d+)\b', h.get_text(' ', strip=True), re.I))}
    if headings and headings != {week}:
        raise ValueError('Conflicting source season/week headings')
    return dict(season=season, report_week=week, basis='publisher title and available injury heading')


def parse_report(body, season, week, url, observed_at=None):
    identity = report_identity(body)
    if (identity['season'], identity['report_week']) != (season, week):
        title = BeautifulSoup(body, 'html.parser').title.get_text(' ', strip=True)
        raise ValueError(f'Source season/week mismatch: {title}')
    soup = BeautifulSoup(body, 'html.parser')
    units = soup.select('section.nfl-o-injury-report__unit')
    if not units:
        raise ValueError('No official matchup tables found.')
    observations = []
    seen_teams = set()
    for unit in units:
        teams, tables = matchup_reports(unit)
        if seen_teams.intersection(teams):
            raise ValueError(f'Duplicate matchup team/game: {teams}; preserving existing log.')
        seen_teams.update(teams)
        if tables is None:
            continue  # Valid scheduled matchup; its practice tables are not published yet.
        day = unit.find_previous('h2').get_text(' ', strip=True)
        info = unit.select_one('.nfl-c-matchup-strip__date-info')
        context = f'{day}; {info.get_text(" ", strip=True) if info else ""}; {teams[0]} at {teams[1]}'
        for index, table in enumerate(tables):
            if table is None:
                continue  # Explicit team-specific "No Injuries Reported", not a missing table.
            headers = [x.get_text(strip=True) for x in table.select('thead th')]
            if headers != ['Player', 'Position', 'Injuries', 'Practice Status', 'Game Status']:
                raise ValueError(f'Unexpected headers: {headers}')
            # A published designation table differs from a practice-only table.
            # Blank cells are meaningful only when game designations are present
            # for this matchup (or the source explicitly identifies a final report).
            final_window=False
            if observed_at:
                game_day=re.sub(r'(\d+)(?:ST|ND|RD|TH)\b',r'\1',day,flags=re.I)
                try:
                    game_date=datetime.strptime(game_day+f', {season}','%A, %B %d, %Y').date()
                    stamp=datetime.fromisoformat(observed_at.replace('Z','+00:00'))
                    observed=stamp.astimezone(ZoneInfo('America/New_York')).date() if stamp.tzinfo else stamp.date()
                    final_window=observed>=game_date-timedelta(days=1 if game_date.weekday()==3 else 2)
                except (ValueError,TypeError):pass
            designation_report = unit.get('data-final-report')=='true' or bool(unit.select_one('[data-final-report="true"]')) or final_window and any(
                td.get_text(strip=True) in {'Out','Doubtful','Questionable'}
                for side in tables if side for td in side.select('tbody tr td:last-child'))
            for tr in table.select('tbody tr'):
                cells = tr.find_all('td', recursive=False)
                if len(cells) != 5:
                    raise ValueError('Malformed player row.')
                name, position, injury, practice, designation = [x.get_text(' ', strip=True) for x in cells]
                if not name or not position or practice not in PRACTICE or designation not in DESIGNATIONS:
                    raise ValueError(f'Unknown status or malformed row for {name}.')
                link = cells[0].find('a', href=True)
                profile = urljoin(url, link['href']) if link else ''
                player_id = profile.rstrip('/').split('/')[-1] if '/players/' in profile else ''
                row = dict.fromkeys(FACTS, '')
                row.update(player_id=player_id, player_id_namespace='nfl_profile_slug' if player_id else '',
                           player_name=name, team=teams[index], position=position,
                           season=str(season), week=str(week), season_type='REG',
                           opponent=teams[1-index], game_context=context,
                           injury_description=injury, practice_participation=PRACTICE[practice],
                           game_designation=designation or ('No Game Designation' if designation_report else ''), active_status='unknown', return_status='unknown',
                           source_url=url, player_profile_url=profile)
                # Injury text is part of the observation identity: distinct injuries survive.
                row['observation_key'] = digest([season, week, teams[index], row['opponent'],
                                                  player_id or name, injury, url, 'practice_report'])
                observations.append(row)
    if not observations:
        raise ValueError('Empty report; no observations committed.')
    keys = [r['observation_key'] for r in observations]
    if len(keys) != len(set(keys)):
        raise ValueError('Duplicate observations; source needs inspection.')
    return observations


def acquire_report(season, week, fetch, *, observed_at):
    # fetch is provided by the caller. The portfolio only supplies a fixture reader.
    url = f"https://www.nfl.com/injuries/league/{season}/reg{week}"
    body = fetch(url)
    return parse_report(body, season, week, url, observed_at=observed_at)
