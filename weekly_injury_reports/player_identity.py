"""Contextual exact/provider/explicit-alias identity; no fuzzy matching.

Aliases are a small reviewed crosswalk, never a first-name similarity heuristic.
Suffix omission is allowed only for a unique candidate; Jr never matches Sr.
"""
from copy import deepcopy
import re
from .injury_common import normalize, team_code

ALIASES = {}  # Reviewed real-player exceptions remain private.


def name_parts(name, position):
    match=re.search(r'\s+(Jr\.?|Sr\.?|II|III|IV)$',name or '',re.I)
    base=name[:match.start()] if match else name or ''
    base=ALIASES.get(position,{}).get(normalize(base),base)
    return normalize(base),normalize(match[1]) if match else None


def canonical_key(name, team, position):
    return f'{name_parts(name,position)[0]}:{team_code(team)}:{position}'


def canonical_id(player):
    pid=player.get('espn_id') or (player.get('id') if player.get('namespace')=='espn_athlete' else None)
    if pid:return 'espn:'+str(pid)
    return canonical_key(player.get('name',player.get('player','')),player.get('team'),player.get('position'))


def same_name(a,b,position):
    x,sx=name_parts(a,position);y,sy=name_parts(b,position)
    return x==y and not (sx and sy and sx!=sy)


def display_names(name,position):
    base,_=name_parts(name,position)
    variants=[name]
    for alias,full in ALIASES.get(position,{}).items():
        if normalize(full)==base:
            variants.append(full)
    return list(dict.fromkeys(variants))


def resolve(rows, player, *, name_field='name'):
    name=player.get('name',player.get('player',''))
    position=player.get('position'); team=team_code(player.get('team'))
    contextual=[r for r in rows if team_code(r.get('team'))==team and r.get('position',position)==position]
    pid=player.get('espn_id') or (player.get('id') if player.get('namespace')=='espn_athlete' else None)
    ids=[r for r in contextual if pid and str(r.get('espn_id') or r.get('provider_player_id') or '')==str(pid)]
    compatible=[r for r in contextual if not pid or not (r.get('espn_id') or r.get('provider_player_id')) or str(r.get('espn_id') or r.get('provider_player_id'))==str(pid)]
    exact=[r for r in compatible if normalize(r.get(name_field,''))==normalize(name)]
    aliases=[r for r in compatible if same_name(name,r.get(name_field,''),position)]
    candidates=ids or exact or aliases
    if len(candidates)==1:
        return dict(status='MATCHED',row=candidates[0],basis='provider_id' if ids else 'exact_name_team_position' if exact else 'reviewed_alias_or_unique_suffix_team_position')
    if candidates:return dict(status='AMBIGUOUS_IDENTITY',row=None,basis='multiple contextual matches')
    nearby=[r for r in rows if same_name(name,r.get(name_field,''),position)]
    return dict(status='JOIN_FAILED' if nearby else 'DATA_NOT_AVAILABLE',row=None,basis='name exists under incompatible context' if nearby else 'no matching saved row')


def merge_alias_rows(rows, *, name_field='player'):
    """Merge only explicitly sanctioned nickname variants, not generic suffixes."""
    groups={};out=[]
    for row in rows:
        name=row[name_field];pos=row['position']
        if normalize(name) not in ALIASES.get(pos,{}):out.append(deepcopy(row));continue
        groups.setdefault(canonical_key(name,row['team'],pos),[]).append(row)
    for ident,group in groups.items():
        if len({str(r['espn_id']) for r in group if r.get('espn_id')})>1:
            raise ValueError('AMBIGUOUS_IDENTITY: alias rows have conflicting provider IDs')
        saved=deepcopy(next((r for r in group if r.get('espn_id')),group[0]))
        for row in group:
            for field,value in row.items():
                if field in ('player_key','source_ids','history'):continue
                if value is not None and (saved.get(field) is None or field not in saved):saved[field]=deepcopy(value)
                elif field in ('current_role','depth_rank','injury','game_status','practice_status') and value and saved.get(field) and saved[field]!=value:
                    saved.setdefault('conflicts',[]).append(dict(field=field,values=[saved[field],value],code='ROLE_CONFLICT' if field in ('current_role','depth_rank') else 'IDENTITY_SOURCE_CONFLICT'))
        saved['player_key']=ident
        saved['source_ids']=sorted({s for r in group for s in r.get('source_ids',[])})
        for field in ('game_events','unlinked_game_events'):
            records={e['event_id']:deepcopy(e) for r in group for e in r.get(field,[])}
            if records:saved[field]=list(records.values())
        if any(r.get('event_detected') for r in group):saved['event_detected']=True
        # A nickname join must retain reconciliation rather than replacing it
        # with the variant that happens to appear first in the roster.
        concerns=[r.get('current_concern') for r in group if r.get('current_concern')]
        if concerns and any(c!=concerns[0] for c in concerns):
            raise ValueError('AMBIGUOUS_IDENTITY: alias reconciliation differs; review required')
        if any('current_status' in r for r in group):
            for row in group:
                for field,value in row.get('current_status',{}).items():
                    if value is not None and saved.setdefault('current_status',{}).get(field) is None:
                        saved['current_status'][field]=deepcopy(value)
        saved['identity_variants']=sorted({r[name_field] for r in group})
        if any('history' in r for r in group):saved['history']=[deepcopy(h) for r in group for h in r.get('history',[])]
        if len(group)>1:saved['merged_identity_records']=[deepcopy(r) for r in group]
        out.append(saved)
    return out


def canonicalize_snapshot(snapshot):
    result=deepcopy(snapshot)
    result['players']=merge_alias_rows(result['players'])
    # Closed history remains independent; only same-issue alias episodes can join.
    active=[e for e in result['episodes'] if e['lifecycle']!='CLOSED']
    issue_groups={}
    for e in active:
        if normalize(e['player']) in ALIASES.get(e['position'],{}):
            issue_groups.setdefault(canonical_key(e['player'],e['team'],e['position']),[]).append(e)
    for group in issue_groups.values():
        injuries={normalize(e.get('current_status',{}).get('injury') or '') for e in group}-{''}
        weeks={e.get('initial_injury_week') for e in group}-{None}
        if len(injuries)>1 or len(weeks)>1:raise ValueError('AMBIGUOUS_IDENTITY: nickname episodes describe different injury contexts; review required')
    closed=[e for e in result['episodes'] if e['lifecycle']=='CLOSED']
    result['episodes']=closed+merge_alias_rows(active)
    for e in result['episodes']:e['player_key']=canonical_key(e['player'],e['team'],e['position'])
    for p in result['players']:
        p['current_depth_role']=p.get('current_role')
        p['canonical_player_id']=canonical_id(p)
    return result


def intake_player(row):
    return dict(name=row.get('player', row.get('name')), team=row['team'], position=row['position'],
                id=str(row.get('espn_id') or row.get('player_key') or canonical_key(row.get('player', row.get('name')), row['team'], row['position'])),
                namespace='espn_athlete' if row.get('espn_id') else 'name_team_position')
