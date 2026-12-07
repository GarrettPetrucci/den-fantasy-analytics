"""Original reporting-week calendar calculation."""
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from .injury_common import ROOT, WeekContext, read_json

EASTERN = ZoneInfo('America/New_York')


DEFAULT_CALENDAR = {'2026': {'week_01_monday': '2026-09-07'}}


def boundaries(season, week, root=ROOT):
    WeekContext(season, week)
    calendar = read_json(Path(root)/'data/report_calendar.json', DEFAULT_CALENDAR)
    try:
        monday = date.fromisoformat(calendar[str(season)]['week_01_monday'])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f'Configure report_calendar.json week_01_monday for season {season}') from exc
    if monday.weekday() != 0:
        raise ValueError('Report calendar week_01_monday must be a Monday')
    start = datetime.combine(monday+timedelta(weeks=week-1), time.min, EASTERN)
    return start, start+timedelta(days=3), start+timedelta(days=6)
