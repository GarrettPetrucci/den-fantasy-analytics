"""Episode-bound return and opportunity-contraction selection."""
from copy import deepcopy
from math import isfinite
from decimal import Decimal
from .impact_reasoning import compatible
from .impact_diagnostics import available, hard_negative, availability
from .fantasy_relevance import MIN_PPR
from .intake_sources import key

POLICY = 'episode_return_impact_v1'


METRICS = {'targets': (3, 'targets'), 'carries': (5, 'carries'),
           'routes': (10, 'routes'), 'snaps': (10, 'snaps')}


ROLE_CLAIMS = {'same_game_replacement', 'temporary_starter', 'replacement_role'}


CAUSAL_RELATIONSHIPS = {'direct_replacement', 'usage_beneficiary', 'role_beneficiary',
                        'target_redistribution', 'carry_redistribution', 'workload_concentration'}


def identity(player):
    return key(player['name'], player['team'], player['position'])


def numeric(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


def sourced(record, sources):
    return bool(record.get('source_ids')) and all(sid in sources for sid in record['source_ids'])


def select_return_impacts(story, candidates, report_week, sources, limit=3):
    """Qualify causally before ranking. Projection deltas never enter the gate.

    Input evidence must identify this injury episode and an earlier completed
    week. Usage comparisons require a confirmed, sourced absence plus a sourced
    baseline strictly before onset. Unknown availability is not actionable.
    """
    episode = story.get('intake_episode_id') or story['case_id']
    fantasy = story.get('return_impact_policy') == 'projection_and_absence_role_v2'
    current = story.get('current_availability') or {}
    source_state = availability({**current, 'schedule_context': story.get('schedule_context', {})}, source=True)
    if fantasy:
        absence = story.get('prior_game_absence', {})
        ready = (story.get('returning_subtype') and absence.get('confirmed') and sourced(absence, sources)
                 and story.get('section') == 'expected_to_play'
                 and source_state in {'CLEARED', 'RETURNING'} and not hard_negative(current)
                 and not story.get('schedule_context', {}).get('bye_week'))
    else:
        ready = (story.get('presentation_state') in {'EXPECTED_TO_PLAY','RETURNING','RETURNING_THIS_WEEK'}
                 and source_state in {'CLEARED','RETURNING'})
    if not ready:
        return dict(policy='projection_and_absence_role_v2' if fantasy else POLICY, selected=[], diagnostics=[], reason='SOURCE_NOT_CLEARED_OR_NO_CONFIRMED_ABSENCE')
    qualified, diagnostics = [], []
    baseline = story.get('fantasy_relevance_baseline') or {}
    onset = baseline.get('onset_week')
    if (not isinstance(onset, int) or isinstance(onset, bool) or onset < 1
            or baseline.get('episode_id', episode) != episode
            or not any(r.get('week') == onset and sourced(r, sources)
                       for r in baseline.get('onset_evidence', []))):
        onset = None
    for candidate in candidates:
        player = candidate['player']
        diagnostic = dict(player=deepcopy(player), eligible=False, reason='NO_EPISODE_CAUSAL_EVIDENCE')
        diagnostics.append(diagnostic)
        if (player['team'] != story['player']['team'] or player['position'] not in {'QB', 'RB', 'WR', 'TE'}
                or identity(player) == identity(story['player'])):
            diagnostic['reason'] = 'UNRELATED_PLAYER'
            continue
        if (not available(candidate.get('availability', {}), candidate.get('upcoming', {}).get('projection')) if fantasy else availability(candidate.get('availability', {})) not in {'HEALTHY', 'CLEARED', 'RETURNING'}):
            diagnostic['reason'] = 'CANDIDATE_UNAVAILABLE_OR_UNRESOLVED'
            continue
        if fantasy:
            prior = candidate.get('previous_projection')
            value = candidate.get('upcoming', {}).get('projection')
            diagnostic.update(prior_projection=prior, current_projection=value, delta=None)
            if not compatible(story['player'], candidate.get('availability', {}), returning=True):
                diagnostic['reason'] = 'INCOMPATIBLE_POSITION_ROLE'
                continue
            delta = float(Decimal(str(value))-Decimal(str(prior))) if numeric(prior) and numeric(value) else None
            if delta is None or prior < MIN_PPR or delta > -3:
                diagnostic['reason'] = 'PROJECTION_GATE'
                continue
            diagnostic['delta'] = delta
        causal = []
        if fantasy:
            role = candidate.get('absence_role') or {}
            if (role.get('episode_id') == episode and sourced(role, sources)
                    and role.get('week') == story['prior_game_absence'].get('week')):
                causal.append(dict(kind='saved_role_during_confirmed_absence', priority=2, metric='role',
                    source_ids=role['source_ids'], week=role['week'], relative_loss=0.0, increase=0.0,
                    text='Saved same/related role during confirmed injury absence may contract.'))
        for record in candidate.get('replacement_evidence', []):
            if (record.get('episode_id') == episode and record.get('related_player') == player['name']
                    and player['position'] == story['player']['position']
                    and record.get('claim_type') in ROLE_CLAIMS and sourced(record, sources)
                    and isinstance(record.get('week'), int) and 1 <= record['week'] < report_week
                    and (not onset or record['week'] >= onset)):
                causal.append(dict(kind='occupied_replacement_role', priority=0,
                    metric='starting_role' if player['position'] == 'QB' else 'role',
                    source_ids=record['source_ids'], claim_ids=[record['claim_id']] if record.get('claim_id') else [],
                    week=record['week'], relative_loss=1.0, increase=0.0,
                    text='Temporary starting role may contract with the starter\'s return.' if player['position']=='QB'
                         else 'Temporary replacement role may contract with the starter\'s return.'))
        for record in candidate.get('prior_positive_evidence', []):
            if (record.get('episode_id') == episode and record.get('direction') == 'up'
                    and record.get('selected') is True and sourced(record, sources)
                    and record.get('relationship') in CAUSAL_RELATIONSHIPS
                    and isinstance(record.get('week'), int) and 1 <= record['week'] < report_week
                    and (not onset or record['week'] >= onset)):
                metric = record.get('metric')
                if metric not in {*METRICS, 'role', 'starting_role', 'opportunity'}:
                    continue
                direct = record.get('relationship') == 'direct_replacement'
                if player['position'] == 'QB' and direct:
                    metric = 'starting_role'
                causal.append(dict(kind='previous_same_episode_positive_impact', priority=0 if direct else 2,
                    metric=metric, source_ids=record['source_ids'], week=record['week'], relative_loss=0.0, increase=0.0,
                    text='Previously identified temporary opportunity in this episode may contract.'))
        for record in candidate.get('explicit_causal_evidence', []):
            if (record.get('episode_id') == episode and record.get('related_player') == player['name']
                    and record.get('claim_type') == 'usage_change'
                    and record.get('relationship') in CAUSAL_RELATIONSHIPS
                    and record.get('causal_verified') is True and sourced(record, sources)
                    and record.get('metric') in {*METRICS, 'role', 'starting_role', 'opportunity'}
                    and isinstance(record.get('week'), int) and 1 <= record['week'] < report_week
                    and (not onset or record['week'] >= onset)):
                causal.append(dict(kind='explicit_saved_causal_usage', priority=2,
                    metric=record['metric'], source_ids=record['source_ids'], week=record['week'],
                    relative_loss=0.0, increase=0.0,
                    text='Saved injury-linked usage gain may contract with the starter\'s return.'))
        for field, (minimum, metric) in METRICS.items():
            baseline = [r for r in candidate.get('baseline_usage', [])
                        if isinstance(onset, int) and isinstance(r.get('week'), int)
                        and 1 <= r['week'] < onset and r.get('season') == story.get('season')
                        and r.get('kind') == 'actual'
                        and r.get('player_key') == identity(player) and sourced(r, sources)
                        and numeric(r.get(field)) and r[field] >= 0]
            during = [r for r in candidate.get('absence_usage', [])
                      if isinstance(onset, int) and isinstance(r.get('week'), int)
                      and onset <= r['week'] < report_week and r.get('season') == story.get('season')
                      and r.get('kind') == 'actual'
                      and r.get('player_key') == identity(player) and sourced(r, sources)
                      and numeric(r.get(field)) and r[field] >= 0
                      and any(a.get('confirmed') is True and a.get('episode_id') == episode
                              and a.get('week') == r['week'] and sourced(a, sources)
                              for a in candidate.get('absences', []))]
            if not baseline or not during:
                continue
            base = sum(r[field] for r in baseline)/len(baseline)
            extra = sum(r[field] for r in during)/len(during)
            if extra-base < minimum or extra < base*1.5:
                continue
            causal.append(dict(kind='absence_usage_increase', priority=3, metric=metric,
                source_ids=list(dict.fromkeys(sid for r in baseline+during+[
                    a for a in candidate.get('absences', []) if a.get('confirmed') is True
                    and a.get('episode_id') == episode and sourced(a, sources)
                    and a.get('week') in {r['week'] for r in during}]
                                             for sid in r.get('source_ids', []))),
                baseline=base, absence=extra, increase=extra-base, relative_loss=(extra-base)/extra,
                text=f'Absence-week {metric}: {base:g} → {extra:g}; temporary volume may contract.'))
        if not causal:
            continue
        for record in causal:
            record['episode_id'] = episode
        if fantasy:
            for record in causal:
                record['priority'] = {'occupied_replacement_role':0, 'previous_same_episode_positive_impact':1,
                    'explicit_saved_causal_usage':1, 'absence_usage_increase':1,
                    'saved_role_during_confirmed_absence':2}[record['kind']]
        evidence = min(causal, key=lambda e:(e['priority'], -e['relative_loss'], -e['increase'], e['metric']))
        roster = candidate.get('rostered_percentage')
        priority = evidence['priority']
        if not fantasy and priority > 0 and numeric(roster) and roster <= 50:
            priority = 1  # Previously marginal/waiver options with established causality.
        item = dict(player=deepcopy(player), direction='down', impact_metric=evidence['metric'],
                    relationship='return_contraction', relationship_class='RETURN_CONTRACTION',
                    analysis=dict(text=evidence['text'], type='analysis', source_ids=evidence['source_ids']),
                    causal_evidence=deepcopy(causal), source_ids=list(dict.fromkeys(s for e in causal for s in e['source_ids'])),
                    season_rank=deepcopy(candidate.get('season_rank', {})), upcoming=deepcopy(candidate.get('upcoming', {})),
                    photo=deepcopy(candidate.get('photo')), priority=priority,
                    own_availability=deepcopy(candidate.get('availability', {})),
                    ranking_inputs=dict(relative_loss=max(e['relative_loss'] for e in causal),
                                        usage_increase=max(e['increase'] for e in causal)))
        if fantasy:
            prior = candidate['previous_projection']; value = candidate['upcoming']['projection']
            delta = float(Decimal(str(value))-Decimal(str(prior)))
            item.update(prior_projection=prior, projection_delta=delta, role=candidate['availability'].get('current_role'),
                label='FANTASY VALUE ?', causal_basis=evidence['kind'])
            item['analysis']['text'] = f"{prior:g} ? {value:g} PPR; projection down {-delta:g} with {story['player']['name']} returning. Temporary role may contract."
        qualified.append(item)
        diagnostic.update(eligible=True, reason=evidence['kind'], metric=evidence['metric'])
    order = lambda c: (c['priority'], c.get('projection_delta',0), identity(c['player'])) if fantasy else (c['priority'], -c['ranking_inputs']['relative_loss'], -c['ranking_inputs']['usage_increase'], identity(c['player']))
    qualified.sort(key=order)
    # A single player can have several pieces of evidence, never several slots.
    unique = {identity(c['player']): c for c in reversed(qualified)}
    selected = sorted(unique.values(), key=order)[:min(3, max(0, limit))]
    return dict(policy='projection_and_absence_role_v2' if fantasy else POLICY, episode_id=episode, selected=selected, diagnostics=diagnostics)
