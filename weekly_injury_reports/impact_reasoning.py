"""Generic evidence and role gates before fantasy-impact model selection."""
import re
from .injury_common import normalize, player_key


def named(name, quote):
    parts=name.split()
    return normalize(name) in normalize(quote) or (parts and re.search(r'\b'+re.escape(parts[-1])+r'\b',quote,re.I) is not None)


def compatible_relationship(injured, other, relationship, metric):
    if relationship == 'role_beneficiary':relationship='usage_beneficiary'
    if relationship in {'team_context','also_injured'}:return relationship
    if relationship == 'direct_replacement':
        return relationship if injured['position']==other['position'] else 'team_context' if other['position']=='QB' else None
    if relationship == 'usage_beneficiary':
        if other['position']=='QB' or injured['position']=='QB':return 'team_context'
        if other['position'] != injured['position'] and metric not in {'targets','routes','red-zone work'}:return None
        if metric=='carries' and other['position']!='RB':return None
        return relationship
    return None


def causal_role_evidence(claim, injured, other):
    quote=claim.get('quote','')
    if not named(injured['name'],quote) or not named(other['name'],quote):return False
    if claim['claim_type']=='team_context':return True
    # Mentioning two injured players is not a transfer of role/workload.
    return bool(re.search(r'replac|filled in|fill-in|in (?:his|their) place|entered after|stepped in|took over|beneficiar|absence|with .{0,60}(?:out|hurt|injured)',quote,re.I))


def own_availability(other, backend, claims, report_week):
    """Retain uncertainty instead of labeling a concurrently injured player healthy."""
    relevant=[c for c in claims if c.get('player_name')==other['name'] and c.get('team')==other['team']]
    for case in backend.get('cases',[]):
        p=case['player']
        if case.get('initial_injury_week',0) >= report_week:continue
        if case.get('status_updates') and case['status_updates'][-1].get('status')=='CLOSED':continue
        if player_key(p['name'],p['team'],p['position']) == player_key(other['name'],other['team'],other['position']):
            relevant += case.get('claims',[])
    # Injuries in the role quote also matter even if no standalone case was made.
    evidence=[]
    for c in relevant:
        if c.get('claim_type') in {'injury_event','latest_status','IR_status','practice_status'}:
            evidence.append(c)
    latest_season=max((c.get('season',0) for c in evidence),default=0)
    evidence=[c for c in evidence if c.get('season',0)==latest_season and c.get('week',0)<=report_week]
    statuses=[c for c in evidence if c['claim_type'] in {'latest_status','IR_status'} and c.get('week')==report_week]
    if statuses:
        latest=max(c.get('effective_at') or '' for c in statuses)
        statuses=[c for c in statuses if (c.get('effective_at') or '')==latest]
        priority=min(c.get('tier',4) for c in statuses)
        statuses=[c for c in statuses if c.get('tier',4)==priority]
    unresolved=bool(evidence)
    if statuses and all(normalize(c['value']) in {'active','available','cleared','willplay'} for c in statuses):unresolved=False
    return {'status':'also_injured_or_uncertain' if unresolved else 'not_confirmed',
            'values':list(dict.fromkeys(c['value'] for c in statuses)),
            'source_ids':sorted({s for c in evidence for s in c.get('source_ids',[])}),
            'claim_ids':[c['claim_id'] for c in evidence], 'unresolved':unresolved}


def compatible(source, candidate, *, returning=False):
    a, b = source['position'], candidate['position']
    role = candidate.get('current_role')
    if returning and (a=='RB' and role not in {'RB1','RB2','RB3'} or a=='WR' and b=='TE' and role!='TE1'):
        return False
    return (a == 'RB' and b == 'RB' or a == 'WR' and (b == 'WR' or b == 'TE' and role in {'TE1','TE2'})
            or a == 'TE' and (b == 'TE' or b == 'WR' and role in {'WR1','WR2','WR3'})
            or a == 'QB' and b == 'QB' and role == 'QB2')
