"""Offline parser for official practice-history tables."""
from datetime import timedelta
import hashlib
import json
import re
from urllib.parse import urlsplit, urljoin
from bs4 import BeautifulSoup
from .injury_common import ROOT, normalize, timestamp
from .intake_sources import registry, team_code
from .report_phases import boundaries
from .report_status import REPORT_ZONE

class PracticeValidationError(ValueError):
    """A rejected source with a stable collection diagnostic category."""
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def parse_team_practice_history(body, season, week, source_url, *, root=ROOT, team_registry=None):
    """Parse each explicit weekday cell, keeping club and game status independent."""
    start=boundaries(season,week,root)[0]
    soup=BeautifulSoup(body,'html.parser');config=registry()['teams'] if team_registry is None else team_registry
    canonical=soup.select('link[rel=canonical]')
    # Some official report pages carry a site-root canonical but identify the
    # report itself in og:url. Accept that narrowly corroborated metadata defect;
    # arbitrary paths, different origins and conflicting OG URLs still fail.
    og_urls=soup.select('meta[property="og:url"]')
    root_canonical=(len(canonical)==1 and
        canonical[0].get('href')==urlsplit(source_url)._replace(path='/',query='',fragment='').geturl() and
        len(og_urls)==1 and og_urls[0].get('content')==source_url)
    if len(canonical)!=1 or (canonical[0].get('href')!=source_url and not root_canonical) or urlsplit(source_url).path!='/team/injury-report/':
        raise ValueError('Unsupported or ambiguous official daily-report URL')
    clubs=[];players=[];seen=set();day_columns=None
    tables=soup.select('.nfl-o-injury-report__container table')
    if len(tables)!=2:raise ValueError('Expected two separately owned team tables')
    for table in tables:
        container=table.find_parent(class_='nfl-o-injury-report__container')
        names=container.select('.nfl-o-injury-report__club-name')
        codes=set(re.findall(r'/clubs/logos/([A-Z]{2,3})\b',str(container.select_one('.nfl-o-injury-report__club-logo'))))
        if len(names)!=1 or len(codes)!=1:raise ValueError('Ambiguous table ownership')
        code=team_code(codes.pop());name=names[0].get_text(' ',strip=True)
        if code not in config or normalize(name)!=normalize(config[code]['depth'].split('/')[-3]):
            raise PracticeValidationError('wrong_team', 'Club name/code mismatch')
        clubs.append(dict(team=code,name=name))
        headers=[c.get_text(' ',strip=True) for c in table.select('thead th')]
        weekdays={n:i for i,n in enumerate(('Mon','Tue','Wed','Thu','Fri','Sat','Sun'))}
        days=headers[3:-1]
        if headers[:3]!=['Player','Position','Injury'] or headers[-1:]!=['Game Status'] or not days or any(d not in weekdays for d in days):
            raise ValueError('Unsupported daily table headers')
        indexes=[weekdays[d] for d in days]
        if indexes!=sorted(set(indexes)) or day_columns not in (None,days):raise ValueError('Ambiguous weekday columns')
        day_columns=days
        for tr in table.select('tbody tr'):
            cells=tr.find_all('td',recursive=False)
            if len(cells)!=len(headers) or any(c.has_attr('colspan') or c.has_attr('rowspan') for c in cells):
                raise ValueError('Malformed daily player row')
            values=[c.get_text(' ',strip=True) for c in cells];player,position,injury=values[:3]
            position=position.upper()
            token=(code,normalize(player))
            if not player or token in seen:raise ValueError('Ambiguous player identity')
            if not re.fullmatch(r'[A-Z]{1,4}(?:/[A-Z]{1,4})?',position):raise ValueError('Unsupported position notation')
            seen.add(token)
            statuses={'':'','-':'','--':'','(-)':'','UNSPECIFIED':'','OUT':'Out','DOUBTFUL':'Doubtful','QUESTIONABLE':'Questionable'}
            if values[-1] not in statuses:raise ValueError('Unsupported game designation')
            observations=[]
            for index,value in zip(indexes,values[3:-1]):
                if value in ('','-','--','(-)'):continue
                if value not in {'FP','LP','DNP'}:raise ValueError('Unsupported practice participation')
                observations.append(dict(practice_date=(start.date()+timedelta(days=index)).isoformat(),practice_status=value,
                    date_basis='official team weekday column + verified game context/configured report calendar'))
            links={urljoin(source_url,a['href']) for a in cells[0].find_all('a',href=True) if '/team/players-roster/' in a['href']}
            if len(links)>1:raise ValueError('Ambiguous player profile')
            players.append(dict(player=player,position=position,team=code,injury=injury,
                game_status=statuses[values[-1]],source_game_status=values[-1],
                source_position=values[1],player_profile_url=next(iter(links),None),practice_observations=observations))
    if len({c['team'] for c in clubs})!=2 or not players:raise ValueError('Duplicate or empty team ownership')
    host=lambda u:(urlsplit(u).hostname or '').removeprefix('www.')
    reporting=[c for c in clubs if host(config[c['team']]['official_site'])==host(source_url)]
    if len(reporting)!=1:raise PracticeValidationError('wrong_team', 'Official host does not identify reporting team')
    a,b=[c['name'] for c in clubs];titles={f'{a} at {b}',f'{b} at {a}',f'{a} vs. {b}',f'{b} vs. {a}'}
    games=set()
    for script in soup.find_all('script'):
        text=script.string or script.get_text()
        for match in re.finditer(r'var\s+(?:nationalGames|regionalGames)\s*=\s*',text):
            try:entries,_=json.JSONDecoder().raw_decode(text[match.end():])
            except ValueError:raise ValueError('Malformed embedded game context')
            for g in entries:
                if g.get('Title') in titles:games.add((g.get('NflSeason'),g.get('Week'),g.get('StartTime'),g.get('GameId')))
    if not games or len({(g[0],g[1],g[3]) for g in games})!=1:
        raise ValueError('Missing or ambiguous matching game context')
    year,number,game_id=next(iter({(g[0],g[1],g[3]) for g in games}))
    if any(not isinstance(g[2],str) or not g[2] for g in games):
        raise ValueError('Missing or ambiguous matching game context')
    time_candidates=sorted({g[2] for g in games})
    game_times=[timestamp(value).astimezone(REPORT_ZONE) for value in time_candidates]
    # Broadcast feeds may list pregame and kickoff slots for the same game.
    # They can prove a practice calendar only if game identity AND local date
    # agree. Never select one slot and claim it is the actual kickoff.
    if len({value.date() for value in game_times})!=1:
        raise ValueError('Missing or ambiguous matching game context')
    game_date=game_times[0].date()
    kickoff=time_candidates[0] if len(time_candidates)==1 else None
    if str(season)!=str(year) or str(week)!=str(number):
        raise PracticeValidationError('wrong_week', 'Game season/week conflicts with requested reporting period')
    # A report week's Monday game follows its Sunday; weekday columns still
    # refer to the configured reporting week, not the following game date.
    if not game_id or not all(start<=value<start+timedelta(days=8) for value in game_times):
        raise PracticeValidationError('invalid_context', 'Game date conflicts with configured report calendar')
    if any(o['practice_date']>game_date.isoformat() for p in players for o in p['practice_observations']):
        raise ValueError('Practice date follows the reported game')
    return dict(season=season,report_week=week,reporting_team=reporting[0]['team'],clubs=clubs,
        game_id=game_id,kickoff=kickoff,players=players,source_url=source_url,
        game_date=game_date.isoformat(),game_time_candidates=time_candidates,
        game_time_basis='single embedded game time' if kickoff else 'broadcast slots agree on game identity and local date; exact kickoff unknown',
        practice_columns=[dict(weekday=d,practice_date=(start.date()+timedelta(days=weekdays[d])).isoformat()) for d in day_columns],
        source_sha256=hashlib.sha256(body).hexdigest(),source_published_at=None,source_updated_at=None)
