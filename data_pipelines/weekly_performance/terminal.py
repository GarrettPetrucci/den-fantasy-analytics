"""Final regular-season context shared by scoring and its saved readback."""
from .scoring import ValidationHold

PERIOD_KIND = 'final_regular_season'
CONTEXT = {'season': 2026, 'completed_game_week': 18, 'period_kind': PERIOD_KIND, 'statistical_cutoff': 18}


def require_context(period, season, week):
    if (period != CONTEXT or type(season) is not int or season != CONTEXT['season']
            or type(week) is not int or week != CONTEXT['completed_game_week']
            or any(type(period[key]) is not int for key in ('season', 'completed_game_week', 'statistical_cutoff'))):
        raise ValidationHold('A separately reviewed 2026 final regular-season Week 18 context is required')


def require_slate(sources, teams, season):
    from .adapter import team
    from .sources import routes

    if set(routes(season)) != set(sources.manifest['files']):
        raise ValidationHold('Terminal statistics require all seven qualified source feeds')
    games = [row for row in sources.rows('schedules.csv') if
             (row['season'], row['week'], row['game_type']) == (str(season), '18', 'REG')]
    participants = {team(row[side]) for row in games for side in ('home_team', 'away_team')}
    if (len(games) != 16 or len({row['game_id'] for row in games}) != 16 or len(teams) != 32
            or participants != set(teams)
            or any(row[score] in ('', 'NA', None) for row in games for score in ('home_score', 'away_score'))):
        raise ValidationHold('Terminal statistics require all 16 final Week 18 regular-season games and 32 teams')
