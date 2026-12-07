"""Original selection and ranking of eligible beneficiary candidates."""
from copy import deepcopy
from .fantasy_relevance import MIN_PPR, impact_gate
from .impact_diagnostics import candidate_diagnostic, reciprocal_guard
from .player_identity import canonical_id

def optional_order(value, descending=False):
    return (value is None, -float(value) if descending and value is not None else float(value) if value is not None else 0)


def role_rank(role):
    return int(role[2:]) if role and role[2:].isdigit() else None


def impact_priority(candidate):
    r=candidate['ranking_inputs']
    relationship=candidate.get('structural_relationship',candidate.get('relationship'))
    structural=0 if relationship=='direct_replacement' else 2 if relationship=='team_context' else 1
    projection,usage=r.get('upcoming_projection'),r.get('stable_usage')
    # Keep an actual understudy's connection. Redistributed volume is ranked by
    # meaningful fantasy evidence before depth, including cross-position targets.
    relevant=projection is not None and projection>=MIN_PPR
    return (r.get('blocked',False),structural,not relevant,r['availability_tier'],
        *optional_order(r.get('upcoming_projection'),True),
        *optional_order(r.get('consensus_rank')),*optional_order(r.get('stable_usage'),True),
        r['directness'],*optional_order(r.get('depth_rank')),
        *optional_order(r.get('event_ppr'),True),*optional_order(r.get('event_usage'),True),canonical_id(candidate['player']))


def deterministic_relationship(position, injured_role, candidate_role):
    old,new=role_rank(injured_role),role_rank(candidate_role)
    if position in {'QB','RB','TE'} and old and new:
        if new>old:
            return 'direct_replacement' if old==1 and new==2 else 'role_ascension'
        if position=='RB':return 'workload_concentration' if new==1 else 'carry_redistribution'
        return 'workload_concentration'
    return 'target_redistribution'


def select_impacts(pool, returning=False, *, existing_edges=()):
    if returning:
        for c in pool:
            c['gate_diagnostics']=candidate_diagnostic(c,dict(eligible=False,reason_code='SOURCE_RECLAIMING_WORKLOAD'))
        return []
    selected=[]
    for c in sorted([c for c in pool if impact_gate(c)['eligible']],key=impact_priority)[:3]:
        item=dict(c)
        item['gate_diagnostics']=candidate_diagnostic(item,impact_gate(item),selected=True)
        c['gate_diagnostics']=deepcopy(item['gate_diagnostics'])
        selected.append(item)
    kept=reciprocal_guard(selected,existing_edges)
    for item in selected:
        original=next(c for c in pool if c['player']==item['player'])
        original['gate_diagnostics']=deepcopy(item['gate_diagnostics'])
    return kept
