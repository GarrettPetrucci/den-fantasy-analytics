"""Original eligibility gates for actionable fantasy opportunity."""
from .player_identity import canonical_id

MIN_PPR = 8.0


def core_starter_relevance(player):
    """Reuse validated intake depth roles; never infer a starter from projections.

    Historical episode roles do not establish current starter status. Conflicting
    role/rank evidence cannot grant the minimum-PPR override.
    """
    role=player.get('current_role')
    if role not in CORE_STARTER_ROLES or role[:-1]!=player.get('position'):
        return False
    rank=player.get('depth_rank')
    if rank is not None and str(rank)!=role[-1]:
        return False
    return not any(c.get('field') in {'current_role','current_depth_role','depth_rank','role'}
                   or c.get('code')=='ROLE_CONFLICT' for c in player.get('conflicts',[]))


def impact_gate(candidate):
    r = candidate['ranking_inputs']
    projection = r.get('upcoming_projection')
    own = candidate.get('own_availability', {})
    def rejected(code, reason, signals=()):
        return dict(eligible=False, reason=reason, reason_code=code, signals=list(signals))
    if not candidate.get('source_opportunity', {}).get('eligible', True):
        return rejected(candidate['source_opportunity']['reason'], 'source does not vacate current-week opportunity')
    if not candidate.get('same_team', True):
        return rejected('DIFFERENT_TEAM', 'candidate is not on the source team')
    if r.get('blocked') or own.get('unresolved') or candidate['relationship'] in {'also_injured','team_context'}:
        return rejected('CANDIDATE_UNAVAILABLE' if r.get('blocked') else 'CANDIDATE_UNRESOLVED' if own.get('unresolved') else 'NO_CAUSAL_ROLE', 'team context or unavailable teammate')
    causal = candidate.get('causal_evidence', {})
    direct = candidate['relationship']=='direct_replacement'
    delta = r.get('projection_delta')
    signals = (['DIRECT_REPLACEMENT'] if direct else [])
    if causal.get('plausible') and delta is not None and delta>=3:
        signals.append('POSITIVE_PROJECTION_DELTA')
    if causal.get('strong_volume_fit'):
        signals.append('STRONG_VACATED_VOLUME_FIT')
    if causal.get('explicit_role'):
        signals.append('EXPLICIT_ROLE_REPLACEMENT')
    # Projection movement corroborates football evidence; it is not causal proof.
    football = direct or causal.get('strong_volume_fit') or causal.get('explicit_role')
    market = projection is not None and projection >= MIN_PPR
    stale = candidate.get('stale_projection_exception', {}).get('eligible', False)
    if not football:
        return rejected('INSUFFICIENT_CAUSAL_EVIDENCE', 'insufficient causal role/volume evidence', signals)
    if projection is None and not (direct and stale):
        return rejected('MISSING_PROJECTION', 'current consensus projection not saved', signals)
    if not market and not (direct and stale):
        return rejected('BELOW_THRESHOLD', 'current projection below 8 PPR', signals)
    eligible = bool(football and (market or (direct and stale)))
    return dict(eligible=eligible, reason='stale sole replacement' if eligible and not market else
        'market and causal evidence', reason_code='STALE_SOLE_REPLACEMENT' if not market else 'ELIGIBLE', signals=signals)
