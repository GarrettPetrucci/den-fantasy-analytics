"""Evidence-independent display labels; fantasy relevance is not severity."""
import re
from copy import deepcopy
from datetime import date, datetime, timedelta
from .research_providers.base import canonical_url
from .report_status import REPORT_ZONE, merge_observations, practice_day, source_day

SECTION_LABELS = {"major": "Key Player Injuries", "notable": "Notable Injuries",
                  "ongoing": "Ongoing Injury Watch", "expected_to_play":"Expected to Play / Cleared", "returning": "Returning This Week"}


def injury_label(value):
    """Capitalize known injury words, preserving specialized terms and acronyms."""
    text = " ".join(str(value if value is not None else "Not Confirmed").split())
    if text.lower() in {'true', 'false'}:
        text = 'Confirmed' if text.lower()=='true' else 'Not confirmed'
    acronyms = {"acl", "mcl", "pcl", "lcl", "ir", "ac", "mri", "ct"}
    words = {"ankle", "sprain", "strain", "concussion", "hamstring", "injury", "foot",
             "knee", "shoulder", "groin", "wrist", "rib", "ribs", "hip", "neck",
             "fracture", "torn", "tear", "elbow", "quad", "calf", "adductor", "abductor"}
    def token(match):
        word = match.group()
        if word.lower() in acronyms:return word.upper()
        return word.capitalize() if word.lower() in words else word
    text = re.sub(r"[A-Za-z]+", token, text)
    return text[:1].upper() + text[1:]


def structured_event(fields):
    """Each fact keeps independent uncertainty and evidence references."""
    output = {}
    for label, key in (("injury", "injury_type"), ("occurred", "event_quarter"),
                       ("exited_game", "exited_game"), ("returned", "returned_to_game"),
                       ("mechanism", "mechanism"), ("latest_status", "latest_status")):
        field = fields.get(key, {})
        status = field.get("status", "unconfirmed")
        value = field.get("value") if status == "verified" else None
        output[label] = {"value": value, "status": status,
                         "text": field.get("text") if field else "Not confirmed",
                         "source_ids": field.get("source_ids", []), "claim_ids": field.get("claim_ids", [])}
    output["event_time"] = deepcopy(fields.get("event_time", {"value": None, "status": "unconfirmed", "source_ids": []}))
    return output


def consumer_text(value):
    text = str(value) if value is not None else 'Not confirmed'
    labels = {'true': 'Confirmed', 'false': 'Not confirmed', 'active': 'Active',
              'no game designation':'No game designation / cleared', 'cleared':'Cleared to play',
              'lp': 'Limited Practice', 'limited': 'Limited Practice', 'dnp': 'Did Not Practice',
              'fp': 'Full Practice', 'full': 'Full Practice',
              'full participation in practice': 'Full Practice',
              'limited participation in practice': 'Limited Practice',
              'did not participate in practice': 'Did Not Practice',
              'questionable': 'Questionable', 'doubtful': 'Doubtful',
              'out': 'Out', 'ir': 'Injured Reserve', 'pup': 'Physically Unable to Perform'}
    if text.strip().lower() in labels:
        return labels[text.strip().lower()]
    text = re.sub(r'(\b(?:practice|game|status|reserve|availability)\s*:\s*)(active|limited|questionable|doubtful|out)\b',
                  lambda m: m[1] + labels[m[2].lower()], text, flags=re.I)
    return re.sub(r'\b(true|false|LP|DNP|FP|IR|PUP)\b',
                  lambda m: labels[m[0].lower()], text, flags=re.I)


def exit_text(facts):
    value = facts.get('game_exit')
    if str(value).lower() in {'true', 'yes'}:
        return 'Left game'
    if str(value).lower() in {'false', 'no'}:
        return 'Did not leave game'
    return consumer_text(value or 'Exit not confirmed')


def reconcile_same_game_return(item):
    """Reconcile event evidence, never availability flags or missing game stats.

    Verified return fields outrank discovery summaries. An explicitly conflicting
    field stays unresolved. A documented return followed by a later Out ruling
    means the player did return at least once, not that he completed the game.
    """
    facts, fields = item['facts'], item.get('fields', {})
    returned = fields.get('returned_to_game', {})
    value = (returned.get('value') if returned.get('status') == 'verified' else None) if returned else facts.get('returned')
    ruling = fields.get('initial_game_status', {})
    ruled_out = ruling.get('status') == 'verified' and str(ruling.get('value')).lower() == 'out' and bool(
        re.search(r'downgraded to out|ruled out.{0,50}(?:game|return)|will not return', ruling.get('text', ''), re.I))
    sources = list(dict.fromkeys(returned.get('source_ids', []) + (ruling.get('source_ids', []) if ruled_out else [])))
    state = 'UNKNOWN'
    conflict = returned.get('status') == 'conflicting'
    if str(value).lower() in {'false', 'no'}:
        state = 'DID_NOT_RETURN_CONFIRMED'
    elif value in {'BRIEF_RETURN','ATTEMPTED_RETURN','RETURNED_BUT_LIMITED','RETURNED_AND_CONTINUED'}:
        state=value
    elif str(value).lower() in {'true', 'yes'}:
        if ruled_out and not re.search(r'later|subsequently|after returning', ruling.get('text',''), re.I):
            conflict = True
        else:
            state = 'RETURNED_CONFIRMED'
    elif not conflict and ruled_out:
        state = 'DID_NOT_RETURN_CONFIRMED'
    elif returned.get('status') in {None, 'unconfirmed'} and not conflict:
        events = item.get('discovered_game_events', [])
        states = {event.get('returned_same_game') for event in events} - {None, 'UNKNOWN'}
        conflict = len(states) > 1 or any('return' in str(c).lower() for event in events for c in event.get('conflicts', []))
        if len(states) == 1 and not conflict:
            state = states.pop()
            sources += [sid for event in events for sid in event.get('source_ids', [])]
    weaker_states = {event.get('returned_same_game') for event in item.get('discovered_game_events', [])} - {None, 'UNKNOWN'}
    weaker_conflict = state != 'UNKNOWN' and bool(weaker_states - {state})
    sequence=[]
    if state=='DID_NOT_RETURN_CONFIRMED' and ruling.get('status')=='verified' and str(ruling.get('value')).lower()=='questionable' and re.search(r'questionable to return',ruling.get('text',''),re.I):
        sequence=[dict(initial='Questionable to return',outcome='Did not return',relationship='LATER_UPDATE',
            basis='possible return followed by observed completed-game outcome; publication clocks do not reverse event order',
            source_ids=list(dict.fromkeys(returned.get('source_ids',[])+ruling.get('source_ids',[]))))]
    return dict(state=state, conflict=conflict, ruled_out=ruled_out,
                source_ids=list(dict.fromkeys(sources)), weaker_evidence_conflict=weaker_conflict,
                sequence=sequence,policy='verified_field_then_explicit_game_ruling_then_discovery_v1')


def same_game_status(item):
    result = reconcile_same_game_return(item)
    if result['state'] in {'BRIEF_RETURN','ATTEMPTED_RETURN'}:
        return 'Briefly returned; did not resume a normal role', ''
    if result['state']=='RETURNED_BUT_LIMITED':
        return 'Returned with limited participation', ''
    if result['state']=='RETURNED_AND_CONTINUED':
        return 'Returned and continued playing', ''
    if result['state'] == 'RETURNED_CONFIRMED':
        return 'Returned to game', 'Later ruled out for remainder of game' if result['ruled_out'] else ''
    if result['state'] == 'DID_NOT_RETURN_CONFIRMED':
        detail='Ruled out for remainder of game' if result['ruled_out'] else ''
        if any(e.get('narrative_details',{}).get('return_discussed',{}).get('value') for e in item.get('discovered_game_events',[])):
            detail=(detail+'. ' if detail else '')+'A return was discussed.'
        return 'Did not return', detail
    if result['conflict']:
        alternatives=item.get('fields',{}).get('returned_to_game',{}).get('alternatives',[])
        values={str(a['value']).lower() for a in alternatives}
        if values.intersection({'true','yes'}) and values.intersection({'false','no'}):
            return 'Return reports disagree: returned vs did not return', ''
        return 'Same-game return evidence conflicts', ''
    return 'No same-game return update reported', ''


def known_mechanism(item):
    """Keep unknown/conflicting values internally without displaying filler."""
    field = item.get('fields', {}).get('mechanism', {})
    fact = item.get('facts', {}).get('mechanism', {})
    if field and field.get('status') != 'verified':
        return None
    text = str(fact.get('text', ''))
    if not fact.get('source_ids') or not text or re.search(r'not confirmed|unknown|not available|unconfirmed', text, re.I):
        return None
    return fact


def latest_known(item, report_week):
    """Current structured intake plus dated observations; retrieval is no day."""
    from .game_injury_events import non_injury_reason
    current = dict(item.get('current_availability', {}))
    if current.get('conflicts'):
        return 'Current availability evidence conflicts; clearance is not confirmed.'
    official=[r for r in item.get('availability_observations',[]) if r.get('authority')=='official']
    if official:
        newest=max(official,key=lambda r:r.get('source_updated_at') or r.get('source_published_at') or r.get('observed_at') or r.get('source_date') or '')
        clock=lambda r:r.get('source_updated_at') or r.get('source_published_at') or r.get('observed_at') or r.get('source_date') or ''
        peers=[r for r in official if clock(r)==clock(newest)]
        if any(len({r[f] for r in peers if r.get(f)})>1 for f in ('game_status','practice_status')):
            return 'Current availability evidence conflicts; clearance is not confirmed.'
        for field in ('game_status','practice_status','practice_reason'):
            if newest.get(field):current[field]=newest[field]
    rows = [r for r in item.get('availability_observations', []) if r.get('source_date')]
    # Dated, source-backed observations are comparable within each status field.
    # An intake-retrieval record supplies the current snapshot but no day label.
    for field in ('game_status', 'practice_status', 'reserve_status', 'practice_reason'):
        if official and current.get(field):continue
        dated = [r for r in rows if r.get(field) and r.get('source_ids')]
        if dated:
            day = max(r['source_date'] for r in dated)
            current_day = item.get('current_availability_source_date')
            if current.get(field) and (not current_day or day < current_day):
                continue
            values = {r[field] for r in dated if r['source_date'] == day}
            if len(values) > 1:
                return 'Current availability evidence conflicts; clearance is not confirmed.'
            current[field] = values.pop()
    game, practice, reserve = (current.get(k) for k in ('game_status', 'practice_status', 'reserve_status'))
    if reserve:
        return f"Remains on {consumer_text(reserve)}; activation has not been confirmed."
    if game in {'No Game Designation','Cleared'}:
        return f'No game designation; cleared to play in Week {report_week}.'
    if game == 'Out':
        return f'Ruled out for Week {report_week}.'
    if game == 'Doubtful':
        return f'Doubtful for Week {report_week}; availability remains uncertain.'
    if game == 'Questionable':
        prefix = 'Limited practice; ' if practice in {'LP', 'Limited'} else ''
        return prefix + f'{"questionable" if prefix else "Questionable"} for Week {report_week}; clearance is not confirmed.'
    if practice == 'DNP' and non_injury_reason(current.get('practice_reason')):
        return 'Practice absence was listed as rest/non-injury; no injury clearance inference.'
    if practice in {'LP', 'Limited'}:
        return 'Limited practice participation; game clearance has not been confirmed.'
    if practice in {'FP', 'Full'}:
        return 'Full practice participation; no game restriction is confirmed in this snapshot.'
    if practice == 'DNP':
        return 'Has not practiced; game clearance has not been confirmed.'
    if game == 'Active':
        return f'Listed active for Week {report_week}; no workload guarantee is established.'
    return 'Current game availability is not confirmed.'


def visual_source_ids(ids, sources):
    """Union identical URLs and established syndicated origins; retain raw IDs."""
    parent = {sid: sid for sid in sources}
    def find(sid):
        while parent[sid] != sid:
            sid = parent[sid]
        return sid
    seen = {}
    for sid, source in sources.items():
        keys = [('origin', source.get('origin_id'))]
        if source.get('url'):
            keys.append(('url', canonical_url(source['url'])))
        for kind, value in keys:
            if not value:
                continue
            token = kind, value
            if token in seen:
                parent[find(sid)] = find(seen[token])
            else:
                seen[token] = sid
    groups = {}
    for sid in sources:
        groups.setdefault(find(sid), []).append(sid)
    representatives = {root: min(members, key=lambda s: (not s.isdigit(), int(s) if s.isdigit() else s))
                       for root, members in groups.items()}
    return list(dict.fromkeys(representatives[find(sid)] if sid in parent else sid for sid in ids))


def rolling_status(item, run_date, sources, *, cutoff=None):
    """Resolve each availability concept independently in three calendar slots.

    Game-only official snapshots never erase dated practice. Both renderers use
    these practice entries, with their source IDs and explicit conflict labels.
    """
    anchor = date.fromisoformat(run_date)
    rows = list(item.get('availability_observations', []))
    rows += [u for u in item.get('timeline', []) if u.get('source_date') or
             u.get('source_date_precision') == 'day']
    rows = merge_observations(rows, cutoff)

    def clock(row):
        value = (row.get('observed_at') or row.get('source_updated_at') or
                 row.get('source_published_at') or row.get('source_date'))
        try:
            stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
            return (stamp if stamp.tzinfo else stamp.replace(tzinfo=REPORT_ZONE)).timestamp()
        except (ValueError, TypeError, AttributeError):
            return float('-inf')

    def entries_for(day, field):
        candidates = []
        for row in rows:
            value = row.get(field)
            if not value:
                continue
            if field == 'practice_status':
                issued = practice_day(row, anchor.year)
                if consumer_text(value) not in {'Full Practice', 'Limited Practice', 'Did Not Practice'}:
                    continue
            else:
                issued = source_day(row.get('source_date') or
                    (row.get('observed_date') if row.get('authority') == 'official' else None) or
                    row.get('effective_at'), anchor.year)
            if issued == day:
                candidates.append(row)
        official = [r for r in candidates if r.get('authority') == 'official']
        if official:
            latest = max(map(clock, official))
            candidates = [r for r in official if clock(r) == latest]
        entries = []
        for row in candidates:
            text = consumer_text(row[field])
            if row.get('authority') == 'official' and not row.get('source_date') and field != 'practice_status':
                text += ' (official snapshot)'
            previous = next((entry for entry in entries if entry['text'] == text), None)
            if previous is None:
                entries.append(dict(text=text, source_ids=list(row.get('source_ids', []))))
                if field == 'practice_status':
                    entries[-1]['practice_status'] = {'Full Practice': 'FP',
                        'Limited Practice': 'LP', 'Did Not Practice': 'DNP'}[text]
            else:
                previous['source_ids'] = list(dict.fromkeys(previous['source_ids'] + row.get('source_ids', [])))
        return entries

    output = []
    for offset in (2, 1, 0):
        day = anchor - timedelta(days=offset)
        practice = entries_for(day.isoformat(), 'practice_status')
        practice_text = '\n'.join(entry['text'] for entry in practice)
        if len(practice) > 1:
            practice_text = 'Conflicting practice reports: ' + ' / '.join(entry['text'] for entry in practice)
        entries = practice + entries_for(day.isoformat(), 'game_status') + entries_for(day.isoformat(), 'reserve_status')
        # Retain dated legacy narrative events without treating text as practice.
        for row in rows:
            if any(row.get(k) for k in ('practice_status', 'game_status', 'reserve_status')):
                continue
            if row.get('text') and source_day(row.get('source_date') or row.get('effective_at'), anchor.year) == day.isoformat():
                entries.append(dict(text=consumer_text(row['text']), source_ids=row.get('source_ids', [])))
        # Different origins can report the same status; print it once, keep both IDs.
        lines = list(dict.fromkeys(([practice_text] if practice_text else []) +
                    [entry['text'] for entry in entries[len(practice):]]))
        # Preserve the legacy combined-entry contract for the same underlying
        # report while keeping independently resolved practice entries separate.
        grouped = {}
        for entry in entries:
            origin = tuple(sorted(visual_source_ids(entry['source_ids'], sources)))
            if origin not in grouped:
                grouped[origin] = dict(text=entry['text'], source_ids=list(entry['source_ids']))
            else:
                previous = grouped[origin]
                previous['text'] = '\n'.join(dict.fromkeys(previous['text'].split('\n') + entry['text'].split('\n')))
                previous['source_ids'] = list(dict.fromkeys(previous['source_ids'] + entry['source_ids']))
        entries = list(grouped.values())
        output.append(dict(date=day.isoformat(), label=day.strftime('%a %b ') + str(day.day),
                           text='\n'.join(lines) or 'No official update', entries=entries,
                           practice_text=practice_text, practice_entries=practice,
                           source_ids=list(dict.fromkeys(sid for entry in entries for sid in entry['source_ids']))))
    return output
