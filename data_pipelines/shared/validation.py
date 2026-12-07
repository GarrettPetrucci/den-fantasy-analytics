"""Pilot completeness and game attribution gates, with explicit window."""
from .metrics import *

def validate_games(schedules, plays, teams, *, season, weeks):
    """Full schedule guards against a truncated source redefining completeness."""
    full = [r for r in schedules if r['season'] == str(season) and r['game_type'] == 'REG']
    appearances = Counter(team(r[f]) for r in full for f in ('home_team', 'away_team'))
    if len(full) != 272 or len(appearances) != 32 or set(appearances.values()) != {17}:
        raise ValidationHold('Incomplete full regular-season schedule')
    if any(n != 1 for n in Counter((r['week'], team(r[f])) for r in full for f in ('home_team', 'away_team')).values()):
        raise ValidationHold('Team scheduled more than once in a week')
    games = unique([r for r in full if r['week'] in {str(w) for w in weeks}], lambda r: game_id(r['game_id']), 'scheduled game')
    by_game = defaultdict(list)
    seen = set()
    for p in plays:
        gid = game_id(p['game_id'])
        if gid not in games:
            raise ValidationHold('Unexpected play-by-play game')
        if (gid, p['play_id']) in seen:
            raise ValidationHold('Duplicate PBP play')
        seen.add((gid, p['play_id']))
        g = games[gid]
        if (p['week'], team(p['home_team']), team(p['away_team'])) != (g['week'], team(g['home_team']), team(g['away_team'])):
            raise ValidationHold('PBP game context differs from schedule')
        by_game[gid].append(p)
    coverage = []
    for gid, g in sorted(games.items()):
        events = by_game[gid]
        if not events or events[-1]['desc'] != 'END GAME' or g['home_score'] in MISSING or g['away_score'] in MISSING:
            raise ValidationHold('Missing/incomplete game: ' + gid)
        if (number(g, 'home_score'), number(g, 'away_score')) != (number(events[-1], 'total_home_score'), number(events[-1], 'total_away_score')):
            raise ValidationHold('Final score mismatch: ' + gid)
        for offense, defense in ((team(g['home_team']), team(g['away_team'])), (team(g['away_team']), team(g['home_team']))):
            if (gid, offense) not in teams or team(teams[gid, offense]['opponent_team']) != defense:
                raise ValidationHold('Missing team box or opponent mismatch')
        coverage.append(dict(season=season, week=int(g['week']), game_id=gid, home_team=team(g['home_team']),
                             away_team=team(g['away_team']), final=True, pbp_rows=len(events)))
    return games, coverage
