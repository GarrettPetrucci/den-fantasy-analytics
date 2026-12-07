"""Python-owned opportunity gates; projections never establish availability."""
from .game_injury_events import non_injury_reason
from .fantasy_relevance import MIN_PPR

NEGATIVE = {'OUT','DOUBTFUL','IR','PUP','NFI','NOT EXPECTED TO PLAY','NOT_EXPECTED_TO_PLAY',
            'INJURED RESERVE','PHYSICALLY UNABLE TO PERFORM','INACTIVE','NON-ACTIVE','SUSPENDED'}

LOSS = {'Out', 'Doubtful', 'NOT_EXPECTED_TO_PLAY', 'Not Expected to Play'}
CLEARED = {'No Game Designation', 'Cleared', 'Active', 'EXPECTED_TO_PLAY'}
RETURNING = {'RETURNING', 'RETURNING_THIS_WEEK'}


def availability(row, *, source=False):
    status = row.get('game_status')
    state = row.get('presentation_state')
    if row.get('schedule_context', {}).get('bye_week'):
        return 'BYE'
    if row.get('reserve_status'):
        return 'OUT'
    if row.get('conflicts'):
        return 'UNRESOLVED'
    if status in LOSS or hard_negative(row):
        return 'DOUBTFUL' if status == 'Doubtful' else 'OUT'
    if not source and row.get('roster_status') != 'Active':
        return 'UNRESOLVED'
    authority = row.get('status_authority', {})
    official = row.get('authority') == 'official' or authority == 'official' or isinstance(authority, dict) and authority.get('game_status') == 'official'
    if status in CLEARED and official:
        return 'RETURNING' if state in RETURNING else 'CLEARED'
    if state in RETURNING or state == 'EXPECTED_TO_PLAY':
        return 'UNRESOLVED'  # A label alone cannot establish candidate clearance.
    if status == 'Questionable':
        return 'QUESTIONABLE'
    injury = row.get('practice_reason') or row.get('injury')
    if injury and not non_injury_reason(injury):
        return 'UNRESOLVED'
    if row.get('practice_status') == 'DNP' and not injury:
        return 'UNRESOLVED'
    if row.get('roster_status') == 'Active':
        return 'UNKNOWN' if source else 'HEALTHY'
    return 'UNRESOLVED'


def source_opportunity(row):
    state = availability(row, source=True)
    returning = row.get('presentation_state') in RETURNING
    expected = row.get('presentation_state') == 'EXPECTED_TO_PLAY'
    allows = state not in {'BYE', 'CLEARED', 'RETURNING'} and not returning and not expected
    return dict(state='RETURNING' if returning else 'CLEARED' if expected else state, eligible=allows,
                conditional=state not in {'OUT', 'DOUBTFUL'},
                reason='SOURCE_RECLAIMING_WORKLOAD' if returning else
                       'SOURCE_ON_BYE' if state == 'BYE' else
                       'SOURCE_CLEARED' if state == 'CLEARED' or expected else
                       'CONDITIONAL_AVAILABILITY_LOSS' if state not in {'OUT', 'DOUBTFUL'} else 'AVAILABILITY_LOSS')


def candidate_diagnostic(candidate, gate, *, fallback=False, selected=False):
    r = candidate['ranking_inputs']
    causal = candidate.get('causal_evidence', {})
    source = candidate.get('source_opportunity', {})
    checks = dict(source_creates_opportunity=source.get('eligible', True),
        same_team=candidate.get('same_team', True),
        candidate_available=not candidate.get('own_availability', {}).get('unresolved') and not r.get('blocked'),
        role_depth_relationship=candidate.get('structural_relationship', candidate['relationship']) != 'team_context',
        direct_replacement=candidate.get('structural_relationship', candidate['relationship']) == 'direct_replacement' or causal.get('explicit_role', False),
        vacated_volume=bool(causal.get('strong_volume_fit')),
        usage_relationship=bool(causal.get('usage_relationship')),
        consensus_projection_exists=r.get('upcoming_projection') is not None,
        threshold=r.get('upcoming_projection') is not None and r['upcoming_projection'] >= MIN_PPR,
        below_threshold_direct_role_fallback=fallback)
    return dict(source_availability=source.get('state', 'UNKNOWN'),
        source_player_key=candidate.get('source_player_key'), candidate=candidate['player'],
        candidate_availability=candidate.get('own_availability', {}).get('state', 'UNKNOWN'),
        checks={k: 'PASS' if v else 'FAIL' for k, v in checks.items()},
        projected_ppr=r.get('upcoming_projection'), selected=selected,
        rejection_reason=None if selected else gate.get('reason_code') if not gate['eligible'] else 'SELECTION_LIMIT',
        causal_signals=gate.get('signals', []))


def reciprocal_guard(selected, existing_edges=()):
    """Allow reverse edges only with distinct explicit independent role claims."""
    result = []
    for c in selected:
        source = c.get('source_player_key')
        target = c.get('candidate_player_key')
        reverse = [e for e in existing_edges if source and target and e.get('source_player_key') == target and e.get('candidate_player_key') == source]
        ids = set(c.get('causal_evidence', {}).get('explicit_role_claim_ids', []))
        independent = bool(ids) and all(set(e.get('causal_evidence', {}).get('explicit_role_claim_ids', [])) and
            ids.isdisjoint(e['causal_evidence']['explicit_role_claim_ids']) for e in reverse)
        if reverse and not independent:
            c['gate_diagnostics']['selected'] = False
            c['gate_diagnostics']['rejection_reason'] = 'RECIPROCAL_WITHOUT_INDEPENDENT_EVIDENCE'
            continue
        result.append(c)
    return result


def hard_negative(row):
    values = [row.get(k) for k in ('game_status', 'reserve_status', 'roster_status')]
    values += [v for c in row.get('conflicts', []) if isinstance(c,dict) for v in c.get('values', [])]
    return bool(row.get('reserve_status')) or any(str(v or '').upper() in NEGATIVE for v in values)


def available(row, projection):
    return (row.get('roster_status') == 'Active' and not hard_negative(row) and not row.get('conflicts')
            and (availability(row) in {'HEALTHY','CLEARED','RETURNING'} or projection is not None and projection >= MIN_PPR))
