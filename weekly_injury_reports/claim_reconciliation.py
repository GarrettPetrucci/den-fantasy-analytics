"""Original evidence comparison with narrative-only authority."""
import re

from copy import deepcopy

from datetime import datetime

from itertools import combinations

CATEGORIES = ('COMPATIBLE','LATER_UPDATE','SPECIFICITY_DIFFERENCE',
              'DIFFERENT_INJURY_EPISODE','TRUE_CONTRADICTION','UNRESOLVED')

UNKNOWN = {'unknown','unconfirmed','notconfirmed','uncertain','timingunclear'}

def normalized(value):
    return re.sub(r'[^a-z0-9]','',str(value).lower())

def claim_time(claim):
    for field in ('source_updated_at','source_published_at','published_at','effective_at'):
        value=claim.get(field)
        try:
            date=datetime.fromisoformat(value.replace('Z','+00:00'))
            if date.tzinfo and len(value)>10:return date
        except (ValueError,TypeError,AttributeError):pass
    return None  # Retrieval and file modification time are not claim chronology.

def classify_pair(a,b,field):
    av,bv=normalized(a.get('value')),normalized(b.get('value'))
    if field=='exited_game':
        def exit_value(v):
            if v in {'true','yes','leftgame','exitedgame'} or v.startswith('leftat') or v.startswith('exitedin'):return 'yes'
            if v in {'false','no','didnotleavegame','didnotexitgame'}:return 'no'
            return v
        av,bv=exit_value(av),exit_value(bv)
    text_a=a.get('quote',a.get('text','')); text_b=b.get('quote',b.get('text',''))
    pre=lambda t:bool(re.search(r'pregame|before (?:the )?game|entered (?:the )?game with',t,re.I))
    separate=(a.get('episode_id') and b.get('episode_id') and a['episode_id']!=b['episode_id'])
    if field=='injury_type' and av!=bv and (separate or pre(text_a)!=pre(text_b)):
        return 'DIFFERENT_INJURY_EPISODE'
    if av==bv:return 'COMPATIBLE'
    if field in {'returned_to_game','returned_same_game'}:
        limited={'briefreturn','returnedbutlimited','attemptedreturn'}
        positive={'true','yes','returnedconfirmed','returnedandcontinued'}
        if (av in limited and bv in positive|limited) or (bv in limited and av in positive|limited):
            return 'SPECIFICITY_DIFFERENCE'
    if field in {'injury_type','body_part'} and (av in bv or bv in av):return 'SPECIFICITY_DIFFERENCE'
    if field=='injury_type':
        # A generic injury kind and an anatomical location describe different
        # facets. This never creates a compound diagnosis absent from a claim.
        kinds={'sprain','strain','injury','contusion','fracture','tear'}
        locations={'ankle','knee','foot','back','shoulder','hamstring','groin','calf','hand','wrist','hip','neck','elbow','ribs'}
        if (av in kinds and bv in locations) or (bv in kinds and av in locations):return 'SPECIFICITY_DIFFERENCE'
    if field=='initial_game_status' and 'injured' in {av,bv}:return 'SPECIFICITY_DIFFERENCE'
    if field=='latest_status':
        procedures={'undergoesmri','underwentmri','mri','treatment'}
        outlooks={'weektoweek','daytoday'}
        if (av in procedures and bv in outlooks) or (bv in procedures and av in outlooks):return 'COMPATIBLE'
    if field in {'initial_game_status','returned_same_game','returned_to_game'} and ('questionable' in av or 'questionable' in bv):
        uncertain=a if 'questionable' in av else b
        resolved=b if uncertain is a else a
        if claim_time(uncertain) and claim_time(resolved) and claim_time(resolved)>claim_time(uncertain):return 'LATER_UPDATE'
        if re.search(r'later|downgraded|subsequently',resolved.get('quote',''),re.I):return 'LATER_UPDATE'
        if re.search(r'questionable to return',uncertain.get('quote',''),re.I) and re.search(r'did not return|never returned|didn.t return',resolved.get('quote',''),re.I):
            return 'LATER_UPDATE'  # Possible return precedes a completed-game outcome, even in a later retrospective article.
        return 'UNRESOLVED'
    if av in UNKNOWN or bv in UNKNOWN:
        ta,tb=claim_time(a),claim_time(b)
        known=b if av in UNKNOWN else a
        unknown=a if av in UNKNOWN else b
        if ta and tb and claim_time(known)>claim_time(unknown):return 'LATER_UPDATE'
        return 'SPECIFICITY_DIFFERENCE'
    if field=='initial_game_status' and {av,bv}<= {'questionable','out'}:
        later=b if claim_time(b) and claim_time(a) and claim_time(b)>claim_time(a) else a
        if normalized(later.get('value'))=='out' and (claim_time(a)!=claim_time(b) or re.search(r'later|downgraded|subsequently',later.get('quote',''),re.I)):
            return 'LATER_UPDATE'
    if field in {'event_quarter','event_time','timing'} and (av in bv or bv in av):return 'SPECIFICITY_DIFFERENCE'
    if field in {'initial_game_status','latest_status','practice_status'}:return 'UNRESOLVED'
    return 'TRUE_CONTRADICTION'

def reconcile_claims(claims,field):
    members=[c for c in claims if c.get('claim_type')==field]
    pairs=[dict(claim_ids=[a['claim_id'],b['claim_id']], category=classify_pair(a,b,field),
                values=[a.get('value'),b.get('value')], source_ids=list(dict.fromkeys(a['source_ids']+b['source_ids'])))
           for a,b in combinations(members,2)]
    return dict(field=field,pairs=pairs,claims=members,
                unresolved=[p for p in pairs if p['category'] in {'TRUE_CONTRADICTION','UNRESOLVED'}])

def reconcile_narrative(claims, official_status=None):
    """Apply existing categories to a separate context lane; never resolve status.

    Status/practice/expectation reporting can progress between dated updates.
    This adapter cannot create a verified field or mutate an official snapshot.
    Retrieval timestamps are deliberately excluded from claim_time.
    """
    groups = {}
    for claim in claims:
        groups.setdefault((claim['context_type'],claim.get('related_player')),[]).append(claim)
    pairs = []
    for members in groups.values():
        field = members[0]['claim_type']
        audit = reconcile_claims(members,field)
        by_id = {c['claim_id']:c for c in members}
        for pair in audit['pairs']:
            a,b = [by_id[i] for i in pair['claim_ids']]
            ta,tb = claim_time(a),claim_time(b)
            separate = a.get('episode_id') and b.get('episode_id') and a['episode_id']!=b['episode_id']
            different_days = a.get('reported_days') and b.get('reported_days') and set(a['reported_days'])!=set(b['reported_days'])
            if separate:
                pair['category']='DIFFERENT_INJURY_EPISODE'
            elif different_days and a['context_type']=='PRACTICE_CONTEXT' and (not ta or not tb or ta==tb):
                # Weekday labels alone do not identify a dated practice episode.
                pair['category']='UNRESOLVED'
            elif pair['category'] in {'UNRESOLVED','TRUE_CONTRADICTION'} and normalized(a['value']) != normalized(b['value']) and a['context_type'] in {'STATUS_CONTEXT','PRACTICE_CONTEXT','EXPECTATION'}:
                if ta and tb and ta != tb:
                    pair['category'] = 'LATER_UPDATE'
                elif ta and tb and ta == tb:
                    pair['category'] = 'TRUE_CONTRADICTION'
            pair.update(authority='narrative_only',can_override_official=False,
                        independent_origins=list(dict.fromkeys([a.get('origin_id'),b.get('origin_id')])))
            pairs.append(pair)
    return dict(claims=claims,pairs=pairs,official_status_reference=deepcopy(official_status or {}),
                authority='narrative_only',can_override_official=False,
                unresolved=[p for p in pairs if p['category'] in {'TRUE_CONTRADICTION','UNRESOLVED'}])


def select_compatible(members,field):
    """Retain separate episodes in audit; never overwrite an event with pregame."""
    audit=reconcile_claims(members,field)
    chosen=list(members)
    if field=='injury_type' and any(p['category']=='DIFFERENT_INJURY_EPISODE' for p in audit['pairs']):
        chosen=[c for c in chosen if not re.search(r'pregame|before (?:the )?game|entered (?:the )?game with',c.get('quote',''),re.I)] or chosen
    if any(p['category'] in {'LATER_UPDATE','SPECIFICITY_DIFFERENCE'} for p in audit['pairs']):
        specific=[c for c in chosen if normalized(c.get('value')) not in UNKNOWN]
        if specific:chosen=specific
        if field=='initial_game_status':
            designation=[c for c in chosen if normalized(c['value']) in {'questionable','out','doubtful','active'}]
            if designation and not audit['unresolved']:chosen=designation
            out=[c for c in chosen if normalized(c['value'])=='out']
            if out and not audit['unresolved']:chosen=out
        if field in {'event_quarter','event_time','timing'} and not audit['unresolved']:
            chosen=sorted(chosen,key=lambda c:len(str(c['value'])),reverse=True)[:1]
        if field in {'returned_to_game','returned_same_game'} and not audit['unresolved']:
            limited=[c for c in chosen if normalized(c['value']) in {'briefreturn','returnedbutlimited','attemptedreturn'}]
            if limited:chosen=limited
        if field in {'injury_type','body_part'} and not audit['unresolved']:
            tier=min(c.get('tier',4) for c in chosen)
            chosen=sorted([c for c in chosen if c.get('tier',4)==tier],key=lambda c:len(str(c['value'])),reverse=True)[:1]
    return chosen,audit
