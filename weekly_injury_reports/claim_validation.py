"""Literal-evidence and source-tier gates from the injury research client."""
from collections import defaultdict
from datetime import date
import hashlib
import json
import re

from .impact_reasoning import causal_role_evidence
from .injury_common import normalize, player_key, team_code

MEDICAL = {"injury_type", "body_part", "latest_status", "practice_status", "expected_return", "IR_status", "returning", "closed"}


EVENT_FIELDS = {"injury_event", "exited_game", "returned_to_game", "event_quarter", "event_time", "mechanism"}


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def evidence_day(value):
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except (ValueError, TypeError):
        return None


def unsupported_claim_reason(claim,roster=()):
    """Reapply literal evidence gates to both fresh and persisted interpretations."""
    kind=claim.get('claim_type');quote=claim.get('quote','');value=normalize(claim.get('value',''))
    name=claim.get('player_name','');surname=name.split()[-1] if name else ''
    own=bool(name and (normalize(name) in normalize(quote) or re.search(r'\b'+re.escape(surname)+r'\b',quote,re.I)))
    if not own and any(p['name']!=name and (normalize(p['name']) in normalize(quote) or re.search(r'\b(?:QB|WR|RB|TE)\s+'+re.escape(p['name'].split()[-1])+r'\b',quote)) for p in roster):return 'Quote names a different player'
    if kind=='injury_event' and not game_injury_evidence(claim):return 'No explicit current game-injury evidence'
    if kind in MEDICAL and claim.get('tier',4)==4:return 'Editorial cannot establish medical/availability facts'
    if kind in EVENT_FIELDS and claim.get('tier',4)>3:return 'Game fact requires credible game reporting'
    if kind=='latest_status' and (value in {'aggravatedduringgame','sustainedduringgame'} or re.search(r'questionable to play in Week\s+\d+',quote,re.I)):return 'Game incidence or retrospective pregame designation is not later availability'
    if kind in {'event_quarter','event_time'} and value in {'notplayed','inactive','unknown','unconfirmed'}:return 'No reported occurrence time'
    if kind=='exited_game' and value in {'false','no'} and not re.search(r'did(?:n.t| not) (?:leave|exit)|stayed in (?:the )?game|remained in (?:the )?game',quote,re.I):return 'Playing snaps does not prove no exit'
    if kind=='returned_to_game':
        if value=='returnedandcontinued':
            if not own or not re.search(r'(?:returned|came back).{0,80}(?:continued playing|finished (?:the )?game|resumed (?:his |a )?normal role)',quote,re.I) or re.search(r'did(?:n.t| not)|could(?:n.t| not)',quote,re.I):
                return 'Quote does not establish continued normal participation after return'
            return None
        if value in {'briefreturn','returnedbutlimited','attemptedreturn'}:
            if not own or not re.search(r'all but one play|(?:returned|came back).{0,80}(?:one (?:play|snap)|but .{0,20}(?:continue|limited))',quote,re.I):
                return 'Quote does not support a limited same-game return'
            return None
        positive=value in {'true','yes'}
        pattern=r'\breturned\b|came back|re.?entered|played .{0,50}after' if positive else r'did(?:n.t| not) return|never returned|did(?:n.t| not) come back'
        if not re.search(pattern,quote,re.I) or (positive and re.search(r'did(?:n.t| not) return|never returned',quote,re.I)) or (not positive and re.search(r'all but one play|returned to the game|came back',quote,re.I)):return 'Quote does not support the asserted observed return'
    if kind=='initial_game_status':
        if not own:return 'Same-game ruling quote must identify its player'
        if value in {'out','questionable','inactive'} and not re.search(r'\b'+value+r'(?:s)?\b',quote,re.I):return 'Availability value absent from quoted ruling'
    if kind in {'same_game_replacement','usage_change','team_context'}:
        other=claim.get('related_player')
        if not other or not causal_role_evidence(claim,{'name':name},{'name':other}):return 'Quote does not establish the named injury-linked offensive relationship'
    return None


def game_injury_evidence(claim):
    """A sack, collision or fumble alone does not establish an injury."""
    if claim.get("value") not in {"sustained_during_game", "aggravated_during_game"}:
        return False
    quote = claim.get("quote", "")
    if re.search(r"last week|last season|prior injury|before the game|questionable to play|dealing with", quote, re.I) and not re.search(r"\b(?:left|exited|aggravated|reinjured)\b", quote,re.I):
        return False
    if re.search(r"(?:aggravat\w*|injur\w*|hurt|suffer\w*|strain\w*|sprain\w*)[^.!?]{0,90}\b(?:in|during|at)\s+(?:\w+\s+){0,2}practice\b", quote, re.I):
        return False  # Practice aggravation is not a game injury, even in a game recap.
    if re.search(r"\bruled out for\b", quote, re.I) and not re.search(r"\bleft\b|exit|quarter|halftime|during.{0,25}game", quote, re.I):
        return False  # A pregame absence alone does not prove injury during that game.
    if not re.search(r"injur|aggravat|strain|sprain|concuss|fractur|limp|carted|\b(?:hamstring|ankle|knee|foot|shoulder|ribs?|groin|wrist|hurt|medical)\b", quote, re.I):
        return False
    if not re.search(r"\bleft\b|exit|went down|injured during|suffer|aggravat|carted|limp|hurt during", quote,re.I):
        return False
    return claim["value"] != "aggravated_during_game" or bool(re.search(r"aggravat|worsen|re.?injur", quote, re.I))


def missing_questions(fields, claims=()):
    questions=[]
    if any(fields.get(k,{}).get('status') != 'verified' for k in ('injury_event','injury_type','event_quarter','exited_game','returned_to_game','mechanism')):
        questions.append('game_details')
    if any(fields.get(k,{}).get('status') != 'verified' for k in ('latest_status','expected_return')):
        questions.append('availability')
    if not any(c.get('claim_type') in {'same_game_replacement','usage_change','team_context'} for c in claims):
        questions.append('offensive_roles')
    return questions


def match_player(name, team, position, roster):
    """Exact normalized identity, then conservative known suffix aliases."""
    roster = list({r["key"]: r for r in roster}.values())
    key = player_key(name, team_code(team), position)
    direct = [r for r in roster if r["key"] == key]
    if len(direct) == 1:
        return direct[0]
    def alias(value):
        return normalize(re.sub(r"\s+(?:II|III|IV|Jr\.?|Sr\.?)$", "", value, flags=re.I))
    matches = [r for r in roster if r["team"] == team_code(team) and r["position"] == position and alias(r["name"]) == alias(name)]
    return matches[0] if len(matches) == 1 else None


def verify_fields(claims, roster=()):
    """Keep conflicts explicit; status chronology and official priority are separate."""
    groups = defaultdict(list)
    for claim in claims:
        if unsupported_claim_reason(claim,roster):continue
        quote=claim.get('quote','')
        name=claim.get('player_name','')
        surname=name.split()[-1] if name else ''
        own_mentioned=bool(name and (normalize(name) in normalize(quote) or re.search(r'\b'+re.escape(surname)+r'\b',quote,re.I)))
        if not own_mentioned and any(person['name']!=name and (normalize(person['name']) in normalize(quote) or re.search(r'\b(?:QB|WR|RB|TE)\s+'+re.escape(person['name'].split()[-1])+r'\b',quote)) for person in roster):
            continue  # A different named player's headline cannot support this subject.
        if claim['claim_type']=='exited_game' and normalize(claim.get('value','')) in {'false','no'} and not re.search(r'did(?:n.t| not) (?:leave|exit)|stayed in (?:the )?game|remained in (?:the )?game',quote,re.I):
            continue
        if claim['claim_type']=='returned_to_game' and normalize(claim.get('value','')) not in {'briefreturn','returnedbutlimited','attemptedreturn'}:
            positive=normalize(claim.get('value','')) in {'true','yes','returnedandcontinued'}
            pattern=r'\breturned\b|came back|re.?entered|played .{0,50}after' if positive else r'did(?:n.t| not) return|never returned|did(?:n.t| not) come back'
            if not re.search(pattern,quote,re.I):continue
        if claim['claim_type']=='latest_status' and normalize(claim.get('value','')) in {'aggravatedduringgame','sustainedduringgame'}:
            continue  # Injury incidence is not a subsequent availability status.
        if claim['claim_type']=='latest_status' and re.search(r'(?:was |listed as )?questionable to play in Week\s+\d+',quote,re.I):
            continue  # A retrospective pregame designation is not later availability.
        if claim['claim_type'] in {'event_quarter','event_time'} and normalize(claim.get('value','')) in {'notplayed','inactive','unknown','unconfirmed'}:
            continue
        if claim['claim_type'] == 'returned_to_game' and normalize(claim.get('value','')) in {'false','no'} and re.search(r'all but one play|returned to the game|came back',claim.get('quote',''),re.I):
            continue  # Re-audit persisted interpretations as well as fresh ones.
        if claim['claim_type'] == 'latest_status' and re.search(r'questionable to return|downgraded to out|ruled out for the remainder',claim.get('quote',''),re.I):
            claim = dict(claim, claim_type='initial_game_status')
        if claim["claim_type"] in {'same_game_replacement','usage_change','team_context'}:
            continue  # Distinct teammates are relationships, not competing facts.
        if claim["claim_type"] == "injury_event" and not game_injury_evidence(claim):
            continue  # Re-audit earlier cached/backend claims with current guards.
        if claim["claim_type"] in {"returning", "closed"}:
            quote = claim.get("quote", "")
            if normalize(claim.get("value", "")) in {"false", "no", "uncertain", "weektoweek"} or re.search(r"did(?:n.t| not) return|not expected|unlikely|no confirmed|not return|won.t", quote, re.I):
                continue
            if claim["claim_type"] == "returning" and not re.search(r"return|play|active|suit up|cleared", quote, re.I):
                continue
            if claim["claim_type"] == "closed" and (not re.search(r"recovered|returned|played|back in action|cleared", quote, re.I) or re.search(r"could|may|might|expected|hope|questionable", quote, re.I)):
                continue
        if claim["claim_type"] == "latest_status" and claim.get("week") and claim.get("text") and (
            re.search(r"will play after being listed|exited after just|to return|downgraded to out|did(?:n.t| not) return", claim.get("quote", ""), re.I)):
            continue  # Pregame/game involvement is not subsequent availability.
        if claim["claim_type"] in MEDICAL and claim.get("tier", 4) == 4:
            continue  # Editorial never establishes clinical/status facts.
        if claim["claim_type"] in EVENT_FIELDS and claim.get("tier", 4) > 3:
            continue
        groups[claim["claim_type"]].append(claim)
    fields = {}
    for kind, members in groups.items():
        from .claim_reconciliation import select_compatible
        members, semantic = select_compatible(members,kind)
        if kind == 'initial_game_status':
            downgraded=[c for c in members if normalize(c['value'])=='out' and re.search(r'later downgraded to out|subsequently ruled out',c.get('quote',''),re.I)]
            if downgraded:members=downgraded
        if kind in {"latest_status", "practice_status", "expected_return", "IR_status", "returning", "closed"}:
            dated = [c for c in members if evidence_day(c.get("effective_at"))]
            if dated:
                latest_day = max(evidence_day(c["effective_at"]) for c in dated)
                members = [c for c in members if not evidence_day(c.get("effective_at")) or evidence_day(c["effective_at"]) == latest_day]
        priority = min(c.get("tier", 4) for c in members)
        authoritative = [c for c in members if c.get("tier", 4) == priority]
        if kind in MEDICAL:
            dated = [c for c in authoritative if evidence_day(c.get("effective_at"))]
            if dated:
                latest = max(evidence_day(c["effective_at"]) for c in dated)
                authoritative = [c for c in authoritative if not evidence_day(c.get("effective_at")) or evidence_day(c["effective_at"]) == latest]
        from .claim_reconciliation import classify_pair
        values = {normalize(c["value"]) for c in authoritative}
        if len(values)>1 and all(classify_pair(a,b,kind)=='COMPATIBLE' for a in authoritative for b in authoritative):
            values={normalize(authoritative[0]['value'])}
        conflicts = len(values) > 1
        reference = authoritative[0]
        fields[kind] = {"claim_type": kind, "value": None if conflicts else reference["value"],
                        "text": (kind.replace('_',' ').capitalize()+': unresolved '+ ' vs '.join(sorted({str(c['value']) for c in authoritative}))) if conflicts else reference["text"],
                        "status": "conflicting" if conflicts else "verified", "claim_ids": [c["claim_id"] for c in authoritative],
                        "source_ids": sorted({s for c in authoritative for s in c["source_ids"]}),
                        "independent_origins": sorted({c.get("origin_id", c["source_ids"][0]) for c in authoritative}),
                        "alternatives": [{"value": c["value"], "source_ids": c["source_ids"]} for c in authoritative] if conflicts else []}
        fields[kind]['resolution'] = {'policy':'latest dated evidence, then best source tier; unresolved differing values remain conflicting',
                                      'selected_claim_ids':[c['claim_id'] for c in authoritative],
                                      'other_claim_ids':[c['claim_id'] for c in groups[kind] if c not in authoritative]}
        fields[kind]['semantic_reconciliation']=semantic
        if len({normalize(c['value']) for c in authoritative})>1 and not conflicts:
            fields[kind]['complementary_claims']=[dict(value=c['value'],text=c['text'],source_ids=c['source_ids'],claim_ids=[c['claim_id']]) for c in authoritative]
    return fields
