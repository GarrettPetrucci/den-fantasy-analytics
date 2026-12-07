"""Decimal scoring, independent of provider fantasy totals and player position."""
from decimal import Decimal, InvalidOperation

RULES_VERSION = 'den-nflverse-weekly-v1'
DST_CONVERSION_POLICY = 'den-dst-conversion-returns-2026-v1'
OFFENSE = dict(pass_yds='.04', pass_td='4', pass_int='-1', rush_yds='.1',
               rush_td='6', rec_yds='.1', rec_td='6', rec_rec='1',
               fumble_lost='-2', pass_2pt='2', rush_2pt='2', rec_2pt='2',
               kick_return_td='6', punt_return_td='6')
KICKING = dict(fg_under_40='3', fg_40_49='4', fg_50_plus='5', pat='1')
DEFENSE = dict(sacks='1', interceptions='2', fumble_recoveries='2',
               defensive_touchdowns='6', special_teams_touchdowns='6',
               safeties='2', blocked_kicks='2')


class ValidationHold(ValueError):
    """Missing evidence or an event whose scoring policy is not yet approved."""


def dec(value):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValidationHold(f'Missing/invalid statistic: {value!r}') from exc
    if not result.is_finite():
        raise ValidationHold('Nonfinite statistic')
    return result


def ledger(stats, rates, holds=()):
    if holds or set(stats) != set(rates):
        raise ValidationHold(f'Incomplete scoring components or unsupported events: {holds}')
    result = {}
    for key, rate in rates.items():
        value = dec(stats[key])
        if value != value.to_integral_value() or (not key.endswith('_yds') and value < 0):
            raise ValidationHold(f'Invalid count: {key}={value}')
        result[key] = dict(count=str(value), rate=rate, points=str(value * dec(rate)))
    return result


def total(parts):
    return sum((dec(p['points']) for p in parts.values()), Decimal(0))


def player_score(stats, kicking=None, holds=()):
    parts = ledger({k:v for k,v in stats.items() if k != 'offensive_recovery_td'}, OFFENSE, holds)
    # Optional so saved historical ledgers retain their original components.
    if 'offensive_recovery_td' in stats:
        parts.update(ledger({'offensive_recovery_td':stats['offensive_recovery_td']},
                            {'offensive_recovery_td':'6'}))
    if kicking is not None:
        parts.update(ledger(kicking, KICKING))
    return total(parts), parts


def pa_points(points):
    points = dec(points)
    if points < 0 or points != points.to_integral_value():
        raise ValidationHold('Invalid charged points allowed')
    for upper, award in ((0,10),(6,7),(13,4),(20,1),(27,0),(34,-1)):
        if points <= upper:
            return Decimal(award)
    return Decimal(-4)


def dst_score(stats, points_allowed, holds=(), *, conversion_returns=0):
    parts = ledger(stats, DEFENSE, holds)
    conversion = ledger({'defensive_conversion_returns':conversion_returns},
                        {'defensive_conversion_returns':'2'})
    if dec(conversion_returns):
        parts.update(conversion)
    parts['points_allowed'] = dict(count=str(dec(points_allowed)), rate='tier',
                                   points=str(pa_points(points_allowed)))
    return total(parts), parts
