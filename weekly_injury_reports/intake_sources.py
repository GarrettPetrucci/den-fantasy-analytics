"""CBS and ESPN source parsers for caller-supplied documents."""
import json
import re
from bs4 import BeautifulSoup
from .injury_common import ROOT, POSITIONS, normalize, read_json, player_key
from .player_identity import canonical_key

def registry():
    return read_json(ROOT / "team_sources.json", {"teams": {}})

def team_code(value):
    return {'AZ': 'ARI', 'LA': 'LAR', 'JAC': 'JAX', 'WSH': 'WAS'}.get(value, value)


def key(name, team, position):
    # Punctuation variants are safe; abbreviated names are never fuzzy-matched.
    return canonical_key(name,team_code(team),position)


def cbs_player_id(link):
    match = re.fullmatch(r'/nfl/players/(\d+)/[^/]+/?', link.get('href',''))
    if not match or not link.get_text(' ',strip=True):
        raise ValueError('Malformed CBS player profile identity')
    return match[1]


def status_fields(text, week):
    """Extract explicit concepts, never convert a predicted return into activation."""
    lower = text.lower()
    reserve = 'IR' if re.search(r'\bIR\b|injured reserve', text, re.I) else 'PUP' if re.search(r'\bPUP\b|physically unable', text, re.I) else 'NFI' if re.search(r'\bNFI\b|non.football injury', text, re.I) else None
    returning = 'Designated to Return' if re.search(r'designated (?:to|for) return', lower) else 'Activated' if re.search(r'\bactivated\b', lower) else 'Cleared' if re.search(r'\bcleared\b', lower) else None
    if re.search(r'(?:not|hasn.t|isn.t|won.t)\s+(?:been\s+)?(?:activated|cleared|designated)', lower):
        returning = None
    practice = next((value for pattern, value in [(r'did not (?:participate|practice)|\bDNP\b', 'DNP'), (r'limited (?:participation|practice)', 'LP'), (r'full (?:participation|practice)', 'FP')] if re.search(pattern, text, re.I)), None)
    weeks = {int(x) for x in re.findall(r'(?:for|in) Week (\d+)', text, re.I)}
    # Historical designations are retained in raw text, not relabelled as this week.
    game = None if weeks and week not in weeks else next((s for s in ['Questionable','Doubtful','Out'] if re.search(r'\b'+s+r'\b', text, re.I)), None)
    closed = bool(re.search(r'\b(?:recovered|injury resolved)\b', text, re.I)) and not bool(re.search(r'(?:not|hasn.t)\s+(?:fully\s+)?recovered|injury (?:not|un)resolved',lower))
    return dict(practice_status=practice, game_status=game, reserve_status=reserve, return_status=returning, explicitly_resolved=closed)


def cbs_injuries(body, season, week, expected_team=None, *, root=ROOT, team_registry=None):
    soup = BeautifulSoup(body, 'html.parser')
    title = soup.title.get_text(' ', strip=True) if soup.title else ''
    if str(season) not in title or 'Injury' not in title:
        raise ValueError('CBS injury title/season mismatch')
    if expected_team:
        slug = (registry()['teams'] if team_registry is None else team_registry)[expected_team]['cbs_injuries'].split('/')[-3]
        if slug.replace('-', ' ').lower() not in title.lower():
            raise ValueError('CBS injury team mismatch')
    output = {}
    for table in soup.select('table.TableBase-table'):
        headers = [x.get_text(' ', strip=True) for x in table.select('thead th')]
        if headers != ['Player','Position','Updated','Injury','Injury Status']:
            continue
        team = expected_team
        if team is None:
            block = table.find_parent(class_='TableBase')
            link = block.select_one('.TeamLogoNameLockup a[href]') if block else None
            match = re.search(r'/nfl/teams/([A-Z]+)/', link['href']) if link else None
            if not match or team_code(match[1]) not in (registry()['teams'] if team_registry is None else team_registry):
                raise ValueError('CBS injury table has missing/invalid team identity')
            team = team_code(match[1])
            if team in output:
                raise ValueError('Duplicate CBS injury team table: '+team)
        rows = output.setdefault(team, [])
        for tr in table.select('tbody tr'):
            cells = tr.find_all('td', recursive=False)
            if len(cells) == 1 and cells[0].get_text(' ', strip=True) in {'No injuries to report.', 'No Injuries Reported'}:
                continue
            if len(cells) != 5:
                raise ValueError('Malformed CBS injury row: '+team)
            link = cells[0].select_one('.CellPlayerName--long a[href]')
            position = cells[1].get_text(strip=True)
            if not link or not position:
                raise ValueError('Malformed CBS player identity: '+team)
            # Validate source vocabulary before filtering to supported fantasy positions.
            # DL is CBS's defensive-line grouping, like the accepted DB grouping.
            if position not in set('QB RB WR TE K PK P FB C G T OG OT OL DL DE DT NT LB MLB ILB OLB EDGE CB DB S FS SS SAF LS'.split()):
                raise ValueError('Unrecognized CBS football position: '+position)
            if position not in POSITIONS:
                continue
            name = link.get_text(' ', strip=True)
            row = dict(player_key=key(name, team, position), player=name, team=team, position=position,
                       cbs_id=cbs_player_id(link), injury=cells[3].get_text(' ', strip=True),
                       status_text=cells[4].get_text(' ', strip=True), status_updated_at=cells[2].get_text(' ', strip=True),
                       date_precision='publisher_text_without_year')
            row.update(status_fields(row['status_text'], week))
            from .report_status import explicit_practice_sessions, source_day
            # The undated status_fields result is not a per-session status.
            sessions, diagnostics = explicit_practice_sessions(row['status_text'], season, week, root)
            observations = [dict(session,
                source_updated_at=source_day(row['status_updated_at'], season, row['date_precision']),
                source_published_at=None, date_precision='day', date_basis='explicit CBS practice weekday in configured NFL report week')
                for session in sessions]
            if len(observations) == 1:
                row['practice_observation'] = observations[0]
            elif observations:
                row['practice_observations'] = observations
            if diagnostics:
                row['practice_date_diagnostics'] = diagnostics
            if any(r['player_key'] == row['player_key'] or r['cbs_id']==row['cbs_id'] for r in rows):
                raise ValueError('Duplicate CBS injury player: '+name)
            rows.append(row)
    if not output:
        raise ValueError('Missing CBS injury tables')
    return output


def cbs_depth(body, season, team, *, team_registry=None):
    soup = BeautifulSoup(body, 'html.parser')
    title = soup.title.get_text(' ', strip=True) if soup.title else ''
    slug = (registry()['teams'] if team_registry is None else team_registry)[team]['depth'].split('/')[-3]
    if str(season) not in title or 'Depth' not in title or slug.replace('-', ' ').lower() not in title.lower():
        raise ValueError('CBS depth team/season/title mismatch: '+team)
    positions = {'Quarterback':'QB', 'Running Back':'RB', 'Wide Receiver':'WR', 'Tight End':'TE'}
    result, seen_positions = [], set()
    for table in soup.select('table.TableBase-table'):
        if [x.get_text(' ',strip=True) for x in table.select('thead th')] != ['POS','Starter','Second','Third+']:
            continue
        for tr in table.select('tbody tr'):
            cells = tr.find_all('td', recursive=False)
            if not cells or cells[0].get_text(' ',strip=True) not in positions:
                continue
            if len(cells) != 4:
                raise ValueError('Malformed CBS offensive depth row: '+team)
            pos = positions[cells[0].get_text(' ',strip=True)]
            if pos in seen_positions:
                raise ValueError('Duplicate CBS depth position: '+team+'/'+pos)
            seen_positions.add(pos)
            rank = 0
            for slot, cell in enumerate(cells[1:], 1):
                links = cell.select('.CellPlayerName--long a[href]')
                for link in links:
                    name = link.get_text(' ',strip=True)
                    if not name: raise ValueError('Missing depth player name')
                    rank += 1
                    result.append(dict(player_key=key(name,team,pos), player=name,team=team,position=pos,depth_rank=rank,
                        role=f'{pos}{rank}',source_slot=f'column_{slot}',cbs_id=cbs_player_id(link),
                        role_basis='CBS positional row order; Third+ in listed order'))
    validate_depth(result, team)
    return result


def espn_payload(body, season, team):
    data = json.loads(body)
    if data.get('status') != 'success' or int(data.get('season',{}).get('year',0)) != season or team_code(data.get('team',{}).get('abbreviation')) != team:
        raise ValueError('ESPN team/season/status mismatch: '+team)
    return data


def espn_roster(body, season, week, team):
    data = espn_payload(body, season, team)
    rows = []
    for group in data.get('athletes',[]):
        for a in group.get('items',[]):
            pos = a.get('position',{}).get('abbreviation')
            if pos not in POSITIONS: continue
            if not a.get('id') or not a.get('displayName') or not a.get('status',{}).get('name'):
                raise ValueError('Malformed roster identity/status: '+team)
            injury_statuses = a.get('injuries',[])
            row = dict(player_key=key(a['displayName'],team,pos),player=a['displayName'],team=team,position=pos,
                       espn_id=a['id'],roster_status=a['status']['name'],injury=None,
                       status_text='; '.join(x['status'] for x in injury_statuses),status_updated_at=max((x.get('date','') for x in injury_statuses),default=None),
                       date_precision='publisher_timestamp')
            row.update(status_fields(row['status_text']+'; '+row['roster_status'], week))
            rows.append(row)
    if not rows or set(r['position'] for r in rows) != POSITIONS or len({r['player_key'] for r in rows}) != len(rows) or len({r['espn_id'] for r in rows}) != len(rows):
        raise ValueError('Incomplete/duplicate offensive roster: '+team)
    return rows


def espn_depth(body, season, team):
    data = espn_payload(body,season,team)
    groups = [g for g in data.get('depthchart',[]) if any(p.get('position',{}).get('abbreviation') == 'QB' for p in g.get('positions',{}).values())]
    if not groups:
        sections = [(g.get('name', g.get('id', 'unlabelled')),
                     sorted({p.get('position',{}).get('abbreviation','?') for p in g.get('positions',{}).values()}))
                    for g in data.get('depthchart',[])]
        raise ValueError(f'Incomplete ESPN offensive depth chart: {team}; no QB section; sections={sections}')
    # Validate every offensive candidate before comparing it. Equivalent renderings
    # may have different formation names/IDs, but must preserve player identities
    # and the derived positional depth order. Never prefer an incomplete/conflicting
    # personnel package merely because it appears first in the response.
    candidates = [(g, _espn_formation_rows(g, team)) for g in groups]
    signatures = {tuple((r['position'], r['depth_rank'], r['espn_id'], r['player_key']) for r in rows)
                  for _, rows in candidates}
    if len(signatures) != 1:
        labels = sorted(str(g.get('name', g.get('id', 'unlabelled'))) for g, _ in candidates)
        raise ValueError(f'Ambiguous ESPN offensive formation: {team}; incompatible player/depth orders; sections={labels}')
    # Stable source provenance even if equivalent sections arrive in reverse order.
    return min(candidates, key=lambda item: (str(item[0].get('name','')), str(item[0].get('id','')),
               tuple(r['source_slot'] for r in item[1])))[1]


def _espn_formation_rows(group, team):
    rows = []
    for pos in sorted(POSITIONS):
        lanes = [(slot,p) for slot,p in group['positions'].items() if p.get('position',{}).get('abbreviation')==pos]
        ordered = sorted((depth, slot, a) for slot,p in lanes for depth,a in enumerate(p['athletes']))
        for rank, (depth,slot,a) in enumerate(ordered,1):
            rows.append(dict(player_key=key(a['displayName'],team,pos),player=a['displayName'],team=team,position=pos,
                espn_id=a['id'],depth_rank=rank,role=f'{pos}{rank}',source_slot=f'{slot}:{depth+1}',
                role_basis='ESPN lane depth, then lane label; derived total order'))
    validate_depth(rows,team)
    return rows


def validate_depth(rows, team):
    if set(r['position'] for r in rows) != POSITIONS or len({r['player_key'] for r in rows}) != len(rows):
        raise ValueError('Missing/duplicate depth player/position: '+team)
    if len({(r['position'],r['depth_rank']) for r in rows}) != len(rows):
        raise ValueError('Duplicate depth role: '+team)
    for pos in POSITIONS:
        ranks=sorted(r['depth_rank'] for r in rows if r['position']==pos)
        if ranks != list(range(1,len(ranks)+1)):
            raise ValueError('Non-contiguous depth ranks: '+team)
