#!/usr/bin/env python3

"""Collect Draft Sharks weekly PPR projections for QB, WR, RB, TE, K and DST.



No third-party packages, browser, or login needed for the public tables.

Run:

    python draftshark_projections.py --season 2026 --week 4

    python draftshark_projections.py --season 2026 --week 5

    python draftshark_projections.py

Output relative to this file:

    data/2026/week_04/draftshark_projections.csv



The URL week and position are dynamic. Draft Sharks' public weekly URLs do

not encode a season: --season validates the season shown on the downloaded

page. Historical seasons are not assumed to be available through this route.

Wrong season/week/scoring causes an error, never a mislabeled export.



Main points use 3D Proj (weekly3dPts). DS Proj (weeklyPts) stays separate.

3D, consensus, floor and ceiling projections are saved separately. Rank is

computed within position by DS Proj, independently of the 3D points input,
with shared ranks for ties (1,1,3). This preserves the established POS RK policy.

Missing points remain blank and unranked. The source's rank is retained.



Each position page renders 25 rows initially. This script follows the SAME

public load-rows requests used by that page, until an empty page confirms

pagination ended. Those requests can contain OTHER positions as well: all

rows are checked for duplicate IDs, but only the requested position is kept.

DEF is normalized to DST; LVR is normalized to LV to match other collectors.

All six positions must succeed before a prior output file is replaced.

"""



from __future__ import annotations



import argparse

import csv

import json

from decimal import Decimal, InvalidOperation

import os

import re

import sys

import tempfile

import time

from datetime import datetime, timezone

from html.parser import HTMLParser

from pathlib import Path

from urllib.error import HTTPError, URLError

from urllib.parse import urlencode

from urllib.request import Request, urlopen

if __package__:
    from .acquisition_window import guarded_open
else:
    from acquisition_window import guarded_open



try:
    from .source_storage import backup_files
except ImportError:
    from source_storage import backup_files

try:
    from .storage_paths import ROOT, DATA_ROOT
except ImportError:
    from storage_paths import ROOT, DATA_ROOT

BASE = 'https://www.draftsharks.com'

POSITIONS = {'QB': 'qb', 'WR': 'wr', 'RB': 'rb', 'TE': 'te', 'K': 'k', 'DST': 'def'}

FIELDS = [

    'Rank', 'Player Name', 'Position', 'Team', 'Opponent',

    'Projected PPR Points', 'Draft Sharks Rank', 'Source', 'Season', 'Week',

    'Player ID', 'Game Status', 'Scoring', 'Points Field', 'Source URL',

    'Source Updated At UTC', 'Retrieved At UTC', 'Dataset Complete',

    'Matchup', '3D Projected Points', 'DS Projected Points', 'Consensus Projected Points',

    'Floor Projected Points', 'Ceiling Projected Points',

]

ALIASES = {'LVR': 'LV', 'JAX': 'JAC', 'WSH': 'WAS', 'UNS': 'FA', 'Unsigned': 'FA'}

TEAMS = set('ARI ATL BAL BUF CAR CHI CIN CLE DAL DEN DET GB HOU IND JAC KC LV '

            'LAC LAR MIA MIN NE NO NYG NYJ PHI PIT SF SEA TB TEN WAS FA'.split())





class CollectorError(Exception):

    pass





class Node:

    def __init__(self, tag='root', attrs=None):

        self.tag, self.attrs, self.children = tag, dict(attrs or []), []



    def find_all(self, tag=None, **attrs):

        result = []

        for child in self.children:

            if isinstance(child, Node):

                if (tag is None or child.tag == tag) and all(

                    child.attrs.get(k) == v for k, v in attrs.items()

                ):

                    result.append(child)

                result.extend(child.find_all(tag, **attrs))

        return result



    def text(self):

        return ''.join(c.text() if isinstance(c, Node) else c for c in self.children)





class Document(HTMLParser):

    VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link',

            'meta', 'param', 'source', 'track', 'wbr'}



    def __init__(self, html):

        super().__init__(convert_charrefs=True)

        self.root = Node()

        self.stack = [self.root]

        self.feed(html)

        self.close()



    def handle_starttag(self, tag, attrs):

        node = Node(tag, attrs)

        self.stack[-1].children.append(node)

        if tag not in self.VOID:

            self.stack.append(node)



    def handle_startendtag(self, tag, attrs):

        self.stack[-1].children.append(Node(tag, attrs))



    def handle_endtag(self, tag):

        for i in range(len(self.stack) - 1, 0, -1):

            if self.stack[i].tag == tag:

                del self.stack[i:]

                break



    def handle_data(self, text):

        self.stack[-1].children.append(text)





def clean(value):

    return ' '.join(str(value).split())





def team_code(value):

    value = clean(value)

    return ALIASES.get(value, value)





def source_url(position, week):

    return f'{BASE}/weekly-rankings/{week}/{POSITIONS[position]}/ppr'





def fetch_html(url, *, request_guard=None):

    for attempt in range(3):

        try:

            request = Request(url, headers={

                'User-Agent': 'Mozilla/5.0 (compatible; WeeklyProjectionsCollector/1.0)',

                'Accept': 'text/html',

            })

            opened = (guarded_open(request, timeout=30, guard=request_guard)
                      if request_guard is not None else urlopen(request, timeout=30))
            with opened as response:

                return response.read().decode('utf-8')

        except HTTPError as exc:

            if exc.code not in {429, 500, 502, 503, 504} or attempt == 2:

                raise CollectorError(f'HTTP {exc.code} fetching {url}') from exc

        except (URLError, TimeoutError, OSError) as exc:

            if attempt == 2:

                raise CollectorError(f'Download failed: {url}: {exc}') from exc

        time.sleep(2 ** attempt)

    raise CollectorError('Download failed.')





def validate_page(html, position, season, week):

    doc = Document(html).root

    titles = doc.find_all('title')

    title = clean(titles[0].text()) if titles else ''

    match = re.search(r'\bWeek\s+(\d+)\b', title)

    if not match or int(match.group(1)) != week or not re.search(rf'\b{season}\b', title):

        raise CollectorError(f'{position}: expected season {season}, week {week}; page is {title!r}.')

    match = re.search(r'\bvar\s+appData\s*=\s*', html)

    if not match:

        raise CollectorError(f'{position}: page configuration is missing.')

    try:

        config, _ = json.JSONDecoder().raw_decode(html[match.end():].lstrip())

    except json.JSONDecodeError as exc:

        raise CollectorError(f'{position}: invalid page configuration.') from exc

    if (config.get('basePath') != 'weekly-rankings' or

            str(config.get('week')) != str(week) or

            str(config.get('fantasyPosition')).lower() != POSITIONS[position] or

            config.get('pprScoring') != 'ppr' or config.get('superflex') is not False or

            config.get('selectedScoringConfig', {}).get('pprScoring') != 'ppr'):

        raise CollectorError(f'{position}: incorrect week, position, or PPR configuration.')

    times = [n.attrs.get('datetime') for n in doc.find_all('time') if n.attrs.get('datetime')]

    return doc, config, times[0] if times else ''





def row_nodes(doc):

    return [n for n in doc.find_all('tbody') if 'data-player-row' in n.attrs]





def numeric(cell, name):

    if cell is None:

        raise CollectorError(f'Missing {name} column; the page layout may have changed.')

    raw = clean(cell.attrs.get('data-value', cell.text()))

    if raw in {'', '-', '--', 'N/A', 'null'}:

        return ''

    try:

        value = Decimal(raw.replace(',', ''))

    except InvalidOperation as exc:

        raise CollectorError(f'Invalid {name}: {raw!r}.') from exc

    if not value.is_finite():

        raise CollectorError(f'Nonfinite {name}.')

    return value





def parse_player(node, position, season, week, updated, retrieved):

    expected = 'DEF' if position == 'DST' else position

    if node.attrs.get('data-fantasy-position') != expected:

        return None

    name = clean(node.attrs.get('data-player-name', ''))

    player_id = node.attrs.get('data-key', '')

    if not name or not player_id.isdigit():

        raise CollectorError(f'{position}: invalid name or player ID.')

    teams = [n for n in node.find_all('span')

             if 'player-details-group__team-name' in n.attrs.get('class', '').split()]

    if len(teams) != 1:

        raise CollectorError(f'{position}: team missing for {name}.')

    team = team_code(teams[0].text())

    if team not in TEAMS:

        raise CollectorError(f'{position}: unrecognized team {team!r} for {name}.')

    # Draft Sharks can include unsigned/free-agent players with placeholder
    # matchup text (for example '@RK'). They are not usable weekly fantasy
    # options, so exclude them before matchup validation.
    if team == 'FA':

        return None

    cells = {n.attrs['data-attribute']: n for n in node.find_all('td') if 'data-attribute' in n.attrs}

    matchup_cell = cells.get('matchup')

    if matchup_cell is None:

        raise CollectorError(f'{position}: matchup column missing for {name}.')

    matchup = clean(matchup_cell.attrs.get('data-value', matchup_cell.text()))

    if matchup in {'', '-', '--', 'BYE', 'Bye', 'N/A'}:

        opponent, status = '', 'Bye' if matchup.lower() == 'bye' else 'No scheduled game'

    else:

        opponent = team_code(re.sub(r'^(?:@|at\s+|vs\.?\s*)', '', matchup).strip())

        if opponent not in TEAMS - {'FA'} or opponent == team:

            raise CollectorError(f'{position}: invalid matchup {matchup!r} for {name}.')

        status = 'scheduled'

    rank_cells = [n for n in node.find_all('td') if 'rank' in n.attrs.get('class', '').split()]

    source_rank = clean(rank_cells[0].text()) if rank_cells else ''

    return {

        'Player Name': name, 'Position': position, 'Team': team, 'Opponent': opponent,

        'Projected PPR Points': numeric(cells.get('weekly3dPts'), '3D Proj'),

        'Draft Sharks Rank': int(source_rank) if source_rank.isdigit() else '',

        'Source': 'Draft Sharks', 'Season': season, 'Week': week, 'Player ID': player_id,

        'Game Status': status, 'Scoring': 'PPR', 'Points Field': 'weekly3dPts (3D Proj)',

        'Source URL': source_url(position, week), 'Source Updated At UTC': updated,

        'Retrieved At UTC': retrieved, 'Dataset Complete': True, 'Matchup': matchup,

        '3D Projected Points': numeric(cells.get('weekly3dPts'), '3D Proj'),
        'DS Projected Points': numeric(cells.get('weeklyPts'), 'DS Proj'),

        'Consensus Projected Points': numeric(cells.get('consensusWeeklyPts'), 'Consensus Proj'),

        'Floor Projected Points': numeric(cells.get('weeklyFloorPts'), 'Floor Proj'),

        'Ceiling Projected Points': numeric(cells.get('weeklyCeilingPts'), 'Ceiling Proj'),

    }





def collect_position(position, season, week):

    html = fetch_html(source_url(position, week))

    doc, config, updated = validate_page(html, position, season, week)

    nodes = row_nodes(doc)

    if not nodes:

        raise CollectorError(f'{position}: initial table has no players.')

    retrieved = datetime.now(timezone.utc).isoformat(timespec='seconds')

    result, seen = [], set()



    def consume(batch):

        for node in batch:

            player_id = node.attrs.get('data-key')

            if not player_id or player_id in seen:

                raise CollectorError(f'{position}: missing/repeated player ID in pagination.')

            seen.add(player_id)

            player = parse_player(node, position, season, week, updated, retrieved)

            if player is not None:

                result.append(player)



    consume(nodes)

    offset, limit = len(nodes), 250

    sort = '-' + config.get('sortColumn', 'weekly3dPts')

    # Load to a confirmed empty response; a short page alone does not prove completion.

    for _ in range(40):

        params = {'offset': offset, 'limit': limit, 'fantasyPosition': config['fantasyPosition'],

                  'pprSuperflexSlug': 'ppr', 'sort': sort, 'week': week, 'researchDepth': 'rankings'}

        fragment = fetch_html(BASE + '/weekly-rankings/load-rows?' + urlencode(params))

        batch = row_nodes(Document(fragment).root)

        if not batch:

            if fragment.strip():

                raise CollectorError(f'{position}: unexpected pagination response; refusing partial output.')

            break

        consume(batch)

        offset += len(batch)

        time.sleep(0.2)

    else:

        raise CollectorError(f'{position}: pagination never ended.')

    if not any(r['Projected PPR Points'] != '' for r in result):

        raise CollectorError(f'{position}: incomplete/missing point data ({len(result)} players).')

    return result





def assign_ranks(rows):

    output = []

    for position in POSITIONS:

        group = sorted((r for r in rows if r['Position'] == position), key=lambda r: (

            r['DS Projected Points'] == '',

            -r['DS Projected Points'] if r['DS Projected Points'] != '' else 0,

            r['Player Name'],

        ))

        previous, rank = None, 0

        for index, row in enumerate(group, 1):

            points = row['DS Projected Points']

            if points == '':

                row['Rank'] = ''

            else:

                if points != previous:

                    rank = index

                row['Rank'], previous = rank, points

            output.append(row)

    return output





def save_csv(rows, path):

    path.parent.mkdir(parents=True, exist_ok=True)

    temporary = None

    try:

        with tempfile.NamedTemporaryFile('w', newline='', encoding='utf-8-sig',

                                         dir=path.parent, suffix='.tmp', delete=False) as file:

            temporary = Path(file.name)

            writer = csv.DictWriter(file, fieldnames=FIELDS)

            writer.writeheader()

            writer.writerows(rows)

        backup_files([path])
        os.replace(temporary, path)

    finally:

        if temporary and temporary.exists():

            temporary.unlink()





def main():

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)

    parser.add_argument('--season', type=int)

    parser.add_argument('--week', type=int)

    parser.add_argument('--output-dir', type=Path, default=DATA_ROOT)

    args = parser.parse_args()

    try:

        season = args.season if args.season is not None else int(input('NFL season (e.g. 2026): '))

        week = args.week if args.week is not None else int(input('NFL week (1-18): '))

        if not 2000 <= season <= 2100 or not 1 <= week <= 18:

            raise CollectorError('Enter a season from 2000-2100 and a week from 1-18.')

        rows = []

        for position in POSITIONS:

            print(f'Collecting {position}...', flush=True)

            group = collect_position(position, season, week)

            rows.extend(group)

            print(f'  {len(group)} players', flush=True)

        output = args.output_dir / str(season) / f'week_{week:02d}' / 'draftshark_projections.csv'

        save_csv(assign_ranks(rows), output)

        print(f'\nSaved {len(rows)} players: {output.resolve()}')

        print('Consensus points input: 3D Proj. DS Proj and consensus projections are retained separately.')

        return 0

    except (CollectorError, ValueError, OSError) as exc:

        print(f'ERROR: {exc}', file=sys.stderr)

        return 1

    except KeyboardInterrupt:

        print('\nCancelled; existing CSV remains unchanged.', file=sys.stderr)

        return 130





if __name__ == '__main__':

    sys.exit(main())
