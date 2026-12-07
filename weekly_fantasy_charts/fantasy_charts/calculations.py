"""Shared matched-game calculations; no rendering or data collection."""
from collections import defaultdict
from statistics import median
from decimal import Decimal, localcontext

DISPLAY_LIMITS = {'QB': 32, 'RB': 50, 'WR': 50, 'TE': 40, 'FLEX': 50}


def quadrant(projected, difference, cutoff, *, historical_actuals_only=False):
    if abs(difference) < 1e-12:
        return 'AT PROJECTION'
    if historical_actuals_only:
        high = projected >= cutoff
        number = (1 if high else 2) if difference > 0 else (4 if high else 3)
        return f'Q{number} · {"HIGH" if high else "LOW"} BASELINE / {"ABOVE" if difference > 0 else "BELOW"} PROJECTION'
    return ('Q1 · HOLD' if projected >= cutoff else 'Q2 · SELL HIGH') if difference > 0 else (
        'Q4 · BUY LOW' if projected >= cutoff else 'Q3 · AVOID')


def summarize(games, position, limit=None, *, starter_roles=None, excluded_ids=None, historical_actuals_only=False):
    limit = DISPLAY_LIMITS[position] if limit is None else limit
    if not isinstance(limit, int) or not 1 <= limit <= DISPLAY_LIMITS[position]:
        raise ValueError('Display count must be within the approved position limit')
    if historical_actuals_only and (starter_roles is not None or excluded_ids is not None):
        raise ValueError('Historical actuals-only selection cannot use starter or availability evidence')
    selected = {'RB', 'WR', 'TE'} if position == 'FLEX' else {position}
    grouped = defaultdict(list)
    for game in games:
        if game['position'] in selected and game['player_id'] not in (excluded_ids or ()):
            grouped[game['player_id']].append(game)
    players = []
    for identity, rows in grouped.items():
        rows = sorted(rows, key=lambda g: g['week'])
        if len({r['week'] for r in rows}) != len(rows):
            raise ValueError(f'Duplicate eligible player/week: {identity}')
        # Keep exact decimal totals and a high precision division for recurring averages.
        projected_total = sum((Decimal(str(r['projected'])) for r in rows), Decimal(0))
        actual_total = sum((Decimal(str(r['actual'])) for r in rows), Decimal(0))
        with localcontext() as context:
            context.prec = 50
            projected = projected_total / len(rows)
            actual = actual_total / len(rows)
            difference = (actual_total - projected_total) / len(rows)
        latest = rows[-1]
        players.append(dict(player_id=identity, name=latest['name'], team=latest['team'],
                            position=latest['position'], projected=projected, actual=actual,
                            difference=difference, projected_total=projected_total, actual_total=actual_total, matched_games=len(rows),
                            matched_weeks=[r['week'] for r in rows], weekly_games=rows))
    players = sorted(players, key=lambda p: (-p['projected'], p['name'], p['player_id']))
    priority = position in ('RB', 'WR') and starter_roles is not None
    if priority:
        # Identity evidence changes membership/order only; every historical row above
        # remains in the averaging sample, including already-valid played-game zeros.
        starters = [p for p in players if p['player_id'] in starter_roles]
        fillers = [p for p in players if p['player_id'] not in starter_roles]
        players = (starters + fillers)[:limit]
        for p in players:
            role = starter_roles.get(p['player_id'])
            p['selection_reason'] = 'verified_current_starter' if role else 'projected_average_filler'
            if role:
                p['starter_team'] = role['team']
                p['starter_role'] = role['role']
    else:
        players = players[:limit]
    if not players:
        raise ValueError(f'No eligible matched games for {position}')
    cutoff = median(p['projected'] for p in players)
    for p in players:
        p['quadrant'] = quadrant(p['projected'], p['difference'], cutoff, historical_actuals_only=historical_actuals_only)
    chart = dict(position=position, count=len(players), median=cutoff, players=players)
    if historical_actuals_only:
        chart['historical_actuals_only'] = True
    if priority:
        chart['selection_policy'] = 'starter_priority'
        chart['starter_count'] = sum(p['selection_reason']=='verified_current_starter' for p in players)
    return chart
