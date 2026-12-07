"""Validated position attribution, conservation and weighted rolling rates."""
from data_pipelines.shared.metrics import *

def aggregate_defenses(usage, games, *, season, weeks):
    """One row per defense/game/position, including verified zero groups."""
    groups = {}
    for gid, game in games.items():
        for defense, offense in ((team(game['home_team']), team(game['away_team'])), (team(game['away_team']), team(game['home_team']))):
            for pos in POSITIONS:
                groups[gid, defense, pos] = dict(season=season, season_type='REG', week=int(game['week']),
                    game_id=gid, defense=defense, opponent_team=offense, position=pos, games=1,
                    **{f: ZERO for f in ADDITIVE})
    for row in usage:
        if row['position'] not in POSITIONS:
            continue
        group = groups[row['game_id'], row['opponent_team'], row['position']]
        if group['opponent_team'] != row['team']:
            raise ValidationHold('Defense/opponent attribution mismatch')
        for field in ADDITIVE:
            group[field] += row[field]
    weekly = [defense_rates(r) for _, r in sorted(groups.items())]
    totals = {}
    for r in weekly:
        key = r['defense'], r['position']
        if key not in totals:
            totals[key] = dict(season=season, season_type='REG', first_week=min(weeks), last_week=max(weeks),
                defense=key[0], position=key[1], games=0, **{f: ZERO for f in ADDITIVE})
        total = totals[key]
        total['games'] += 1
        for f in ADDITIVE:
            total[f] += r[f]
    return weekly, [defense_rates(r) for _, r in sorted(totals.items())]

def defense_rates(row):
    result = dict(row)
    # Preserve separate passing/receiving lanes; never create a combined yardage total.
    result.update(passing_yards_per_attempt=ratio(row['passing_yards'], row['attempts']),
                  rushing_yards_per_carry=ratio(row['rushing_yards'], row['carries']),
                  receiving_yards_per_target=ratio(row['receiving_yards'], row['targets']),
                  catch_rate=ratio(row['receptions'], row['targets']),
                  receiving_tds_per_target=ratio(row['receiving_tds'], row['targets']),
                  rushing_tds_per_carry=ratio(row['rushing_tds'], row['carries']))
    for f in ADDITIVE:
        result[f + '_per_game'] = row[f] / row['games']
    return result

def calculate(usage,games,*,season,weeks):
    if not weeks or tuple(weeks)!=tuple(range(min(weeks),max(weeks)+1)):raise ValidationHold('Contiguous window required')
    if any(int(g['week']) not in weeks for g in games.values()):raise ValidationHold('Game outside requested window')
    if any(r['game_id'] not in games or r['week']!=int(games[r['game_id']]['week']) for r in usage):
        raise ValidationHold('Usage outside requested game window')
    weekly,summary=aggregate_defenses(usage,games,season=season,weeks=weeks)
    for field in ADDITIVE:
        if sum((r[field] for r in usage if r['position'] in POSITIONS),ZERO)!=sum((r[field] for r in weekly),ZERO):
            raise ValidationHold('Defensive conservation failed: '+field)
    return {'weekly':weekly,'summary':summary,'conservation_checks':len(ADDITIVE)}
