"""Unchanged validated metric definitions and Decimal arithmetic."""
from collections import Counter,defaultdict
from decimal import Decimal
from data_pipelines.weekly_performance.adapter import team,game_id,position,active,flag,number,offensive_recovery_td
from data_pipelines.weekly_performance.scoring import ValidationHold
POSITIONS = ('QB', 'RB', 'WR', 'TE')
BOX_FIELDS = ('attempts', 'completions', 'targets', 'receptions', 'carries',
              'passing_yards', 'rushing_yards', 'receiving_yards', 'passing_tds',
              'rushing_tds', 'receiving_tds', 'passing_interceptions', 'fumbles_lost_total',
              'sack_fumbles_lost', 'rushing_fumbles_lost', 'receiving_fumbles_lost', 'fumble_recovery_tds',
              'passing_2pt_conversions', 'rushing_2pt_conversions', 'receiving_2pt_conversions')
WINDOW_FIELDS = ('red_zone_targets', 'red_zone_carries', 'inside10_targets', 'inside10_carries')
DEFENSE_FIELDS = tuple(f for f in BOX_FIELDS if f not in ('fumbles_lost_total', 'fumble_recovery_tds'))
ADDITIVE = DEFENSE_FIELDS + WINDOW_FIELDS + ('scrimmage_fumbles_lost', 'offensive_recovery_tds', 'ppr_points')
ZERO = Decimal(0)
MISSING = ('', None, 'NA', 'NaN')
PPR_RATES = dict(passing_yards='.04', passing_tds='4', passing_interceptions='-1',
                 rushing_yards='.1', rushing_tds='6', receiving_yards='.1',
                 receiving_tds='6', receptions='1', scrimmage_fumbles_lost='-2', offensive_recovery_tds='6',
                 passing_2pt_conversions='2', rushing_2pt_conversions='2', receiving_2pt_conversions='2')


def ratio(a, b):
    return a / b if b else None

def scalar(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: scalar(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [scalar(v) for v in value]
    return value

def unique(rows, key, name):
    result = {}
    for row in rows:
        k = key(row)
        if k in result:
            raise ValidationHold(f'Duplicate {name}: {k}')
        result[k] = row
    return result

def numeric(row, fields):
    return {f: number(row, f) for f in fields}

def historical_raw(record):
    raw = dict(record['raw'])
    # 2001's snap-only expansion omits fumble subcategories. A verified zero
    # total implies zero in each nonnegative subset; never fill a nonzero total.
    if raw.get('_snap_only') and number(raw, 'fumbles_lost_total') == 0:
        for f in ('sack_fumbles_lost', 'rushing_fumbles_lost', 'receiving_fumbles_lost'):
            raw.setdefault(f, '0')
    return raw

def ppr(row):
    """Den offense-only full-PPR profile; no return/defensive/kicking points."""
    values = dict(row)
    values.setdefault('scrimmage_fumbles_lost', sum((row[f] for f in ('sack_fumbles_lost', 'rushing_fumbles_lost', 'receiving_fumbles_lost')), ZERO))
    values.setdefault('offensive_recovery_tds', ZERO)
    return sum((values[f] * Decimal(rate) for f, rate in PPR_RATES.items()), ZERO)

def selected(row, kind='season_type', *, season, weeks):
    return row.get('season') == str(season) and row.get(kind) == 'REG' and row.get('week') in {str(w) for w in weeks}
