"""Deterministic reconciliation of authenticated roster observations, not names.

Personal/identifier disagreements block publication. Multiple roster memberships
do not establish a current team. Every original occurrence remains in the audit.
"""
from collections import defaultdict
from dataclasses import fields, replace

from .adapters.espn import extract, object_field
from .exports import digest, json_bytes
from .identity import ContractError
from .registry import permanent_id, union_evidence, primitive
from .schemas import FieldProvenance


class RosterReconciliationError(ContractError):
    def __init__(self, reports):
        self.reports = reports
        blocked = [r['espn_id'] for r in reports if r['status']=='blocked']
        super().__init__(f'Duplicate ESPN roster identities require review: {blocked}')


def unique_archive_ids(document):
    """Repeated identical JSON objects assert one ID; conflicting rows do not.

    Registry enrollment rechecks original archive bytes with this same strict
    rule. No normalized/replaced source payload is ever used as identity proof.
    """
    grouped = defaultdict(list)
    for group in document['athletes']:
        for row in group['items']:
            if isinstance(row,dict):grouped[row.get('id')].append(row)
    return {pid for pid,rows in grouped.items() if all(row==rows[0] for row in rows)}


def _present(value):
    return value is not None and value!='' and value!=()


def _different(values):
    return len({json_bytes(primitive(v)) for v in values if _present(v)})>1


def _provenance(profiles, attribute, values):
    result=[]
    for key,value in values.items():
        if not _present(value):continue
        sources=union_evidence(*(proof.sources for p in profiles for proof in getattr(p,attribute).provenance
                                 if proof.field==key and getattr(getattr(p,attribute),key)==value))
        result.append(FieldProvenance(key,sources))
    return tuple(result)


def reconcile_rosters(records, entries, season, cutoff, team_context):
    groups=defaultdict(list)
    for observation in records:groups[observation[0]['id']].append(observation)
    profiles,reports=[],[]
    for pid,observations in sorted(groups.items()):
        # Sorting only fixes serialization/provenance order, never team authority.
        observations=sorted(observations,key=lambda o:(o[2].source_id,json_bytes(o[0])))
        prior=entries.get(('espn_athlete',pid))
        entity=prior.mapping.entity_id if prior else permanent_id('espn_athlete',pid)
        parsed=[extract(row,team,src,url,season,1,0,cutoff,entity) for row,team,src,url in observations]
        if len(observations)==1:
            profiles.append(parsed[0]);continue
        rows=[o[0] for o in observations]
        teams=sorted({o[1] for o in observations})
        report=dict(kind='roster_reconciliation',espn_id=pid,entity_id=entity,status='reconciled',
                    roster_teams=teams,occurrence_count=len(rows),withheld_fields=[],
                    observations=[dict(team=team,source_id=src.source_id,locator=src.locator,
                        sha256=src.sha256,url=url,record_sha256=digest(json_bytes(row)),record=row)
                        for row,team,src,url in observations])
        disagreements=[]
        for key in ('uid','guid','firstName','lastName','fullName','displayName','shortName'):
            if _different([row.get(key) for row in rows]):disagreements.append(key)
        for key in {k for row in rows for k in object_field(row,'alternateIds')}:
            if _different([object_field(row,'alternateIds').get(key) for row in rows]):disagreements.append('alternateIds.'+key)
        for row in rows:
            if row.get('uid') and row['uid']!=f's:20~l:28~a:{pid}':disagreements.append('uid_does_not_match_espn_id')
        biography_keys=[f.name for f in fields(parsed[0].biography)
                        if f.name not in {'entity_id','as_of','provenance','schema_version'}]
        for key in biography_keys:
            if _different([getattr(p.biography,key) for p in parsed]):disagreements.append(key)
        for key in ('source_position','position'):
            if _different([getattr(p,key) for p in parsed]):disagreements.append(key)
        if _different([object_field(row,'college').get('id') for row in rows]):disagreements.append('college.id')
        # Within one original file, only wholly identical repetitions may enroll.
        per_source=defaultdict(list)
        for row,_,src,_ in observations:per_source[src.source_id].append(row)
        if any(any(row!=items[0] for row in items) for items in per_source.values()):
            disagreements.append('nonidentical_repetitions_in_one_archive')
        if len(teams)>1:
            shared_guid=all(row.get('guid') for row in rows) and not _different([row['guid'] for row in rows])
            shared_uid_dob=all(row.get('uid') and p.biography.dob for row,p in zip(rows,parsed))
            if not shared_guid and not shared_uid_dob:disagreements.append('insufficient_cross_roster_identity_anchors')
        if disagreements:
            report.update(status='blocked',conflicting_fields=sorted(set(disagreements)),
                          action='Review the listed original records and exact identifiers. No team or identity was selected.')
            reports.append(report);continue
        all_sources=union_evidence(*(p.identity.evidence for p in parsed))
        biography={key:next((getattr(p.biography,key) for p in parsed if _present(getattr(p.biography,key))),None)
                   for key in biography_keys}
        # Empty aliases is a valid tuple, rather than a missing scalar.
        biography['aliases']=biography.get('aliases') or ()
        base=parsed[0]
        bio=replace(base.biography,**biography,provenance=_provenance(parsed,'biography',biography))
        weekly_keys=[f.name for f in fields(base.weekly) if f.name not in
                     {'entity_id','season','report_week','completed_through_week','as_of','provenance','schema_version','freshness'}]
        weekly={key:next((getattr(p.weekly,key) for p in parsed if _present(getattr(p.weekly,key))),None) for key in weekly_keys}
        for key in weekly_keys:
            if key=='team':continue
            values=[getattr(p.weekly,key) for p in parsed]
            if _different(values) or (any(_present(v) for v in values) and not all(_present(v) for v in values)):
                weekly[key]=None;report['withheld_fields'].append(key)
        if weekly.get('experience_years') is None:weekly['experience_convention']=None
        explicit=[object_field(row,'team').get('id') for row in rows]
        team_ids={value for value in explicit if value}
        # Envelope team ID is carried by the authenticated source URL.
        by_id={str(team_context[team]['espn_id']):team for team in report['roster_teams']}
        if len(teams)==1:
            weekly['team']=teams[0];report['team_resolution']='single_roster_team'
        elif all(explicit) and len(team_ids)==1 and str(explicit[0]) in by_id:
            weekly['team']=by_id[str(explicit[0])];report['team_resolution']='unanimous_explicit_athlete_team_id'
        else:
            weekly['team']=None;report['withheld_fields'].append('team')
            report['team_resolution']='ambiguous_roster_memberships_current_team_withheld'
        provenance=list(_provenance(parsed,'weekly',{k:v for k,v in weekly.items() if k!='team'}))
        if weekly['team']:provenance.append(FieldProvenance('team',all_sources))
        weekly_profile=replace(base.weekly,**weekly,provenance=tuple(provenance))
        merged=replace(base,biography=bio,weekly=weekly_profile,
                       identity=replace(base.identity,evidence=all_sources),
                       position_provenance=FieldProvenance('position',all_sources) if base.position else None)
        profiles.append(merged)
        report['selected_team']=weekly['team']
        report['raw_fields_differing']=sorted(k for k in {k for row in rows for k in row}
                                               if len({json_bytes(row.get(k)) for row in rows})>1)
        reports.append(report)
    if any(r['status']=='blocked' for r in reports):raise RosterReconciliationError(reports)
    return profiles,reports
