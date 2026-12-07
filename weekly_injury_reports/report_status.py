"""As-of observation filtering and equivalent-fact deduplication."""
from datetime import date, datetime
import json
import re
from zoneinfo import ZoneInfo

REPORT_ZONE = ZoneInfo('America/New_York')


def fact_before_cutoff(value, cutoff):
    if not value or not cutoff:
        return True
    day = source_day(value, int(cutoff[:4]))
    if not day:
        return True
    if 'T' in value and 'T' in cutoff:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        end = datetime.fromisoformat(cutoff.replace('Z', '+00:00'))
        if stamp.tzinfo and end.tzinfo:
            return stamp <= end
    return day <= source_day(cutoff, int(cutoff[:4]))


def merge_observations(rows, cutoff=None):
    """Deterministic equivalent-fact deduplication with original source provenance."""
    from copy import deepcopy
    result, seen = [], {}
    for original in sorted(rows, key=lambda r: json.dumps(r, sort_keys=True)):
        row = deepcopy(original)
        day = row.get('practice_date') or row.get('source_date') or row.get('observed_date')
        clocks = [day, row.get('source_updated_at'), row.get('source_published_at')]
        if any(not fact_before_cutoff(value, cutoff) for value in clocks):
            continue
        if row.get('practice_date'):
            row['source_date'] = row['practice_date']
        # Retrieval revisions do not constitute distinct factual updates.
        token = (day, row.get('practice_status'), row.get('game_status'), row.get('reserve_status'),
                 row.get('text'), row.get('practice_reason'), row.get('authority'), row.get('source_updated_at'), row.get('source_published_at'),
                 row.get('source_url') or tuple(sorted(row.get('source_ids', []))))
        if token in seen:
            previous = seen[token]
            previous['source_ids'] = sorted(set(previous.get('source_ids', [])) | set(row.get('source_ids', [])))
            continue
        seen[token] = row;result.append(row)
    return sorted(result, key=lambda r: (r.get('source_date') or r.get('observed_date') or '',
                                       r.get('observed_at') or '', tuple(r.get('source_ids', [])), json.dumps(r, sort_keys=True)))


def source_day(value, season, precision=None):
    if not value:
        return None
    try:
        if precision == 'publisher_text_without_year':
            return datetime.strptime(f'{value}, {season}', '%a, %b %d, %Y').date().isoformat()
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            return date.fromisoformat(value).isoformat()
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return stamp.astimezone(REPORT_ZONE).date().isoformat() if stamp.tzinfo else stamp.date().isoformat()
    except (ValueError, TypeError):
        return None


def practice_day(row, season):
    """Only explicit dated participation; never an observation/retrieval clock."""
    precision = row.get('date_precision') or row.get('source_date_precision')
    if precision not in (None, 'day', 'timestamp'):
        return None
    return source_day(row.get('practice_date') or row.get('source_date'), season)
