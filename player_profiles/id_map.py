"""Resolve namespaced identifiers against verified historical bindings."""
from collections import defaultdict
import json
import re
from uuid import UUID

from .exports import digest, json_bytes
from .identity import ContractError, validate_entity_id

PROVIDERS = ('espn_athlete','gsis','pfr','yahoo','sleeper','sportradar','fantasypros','draft_sharks','cbs')


class IdentityConflict(ContractError):
    def __init__(self, records):
        self.records=records
        super().__init__('Conflicting provider identities require review: '+json.dumps(records,sort_keys=True))


def identifier(provider, value):
    if provider not in PROVIDERS or not isinstance(value,str) or not value or value!=value.strip():
        raise ContractError('Provider identifiers must be exact nonempty strings')
    if provider=='gsis':valid=bool(re.fullmatch(r'00-\d{7}',value))
    elif provider=='pfr':valid=bool(re.fullmatch(r'[A-Za-z][A-Za-z0-9._-]*',value))
    elif provider=='sportradar':
        try:valid=str(UUID(value))==value
        except ValueError:valid=False
    else:valid=bool(re.fullmatch(r'\d+',value)) and int(value)>0
    if not valid:raise ContractError('Invalid '+provider+' player identifier: '+value)
    return value


def scope_value(scope):
    if scope!='global' and not re.fullmatch(r'season:\d{4}',scope):
        raise ContractError('Explicit global or season:YYYY scope required')


class Ledger:
    """Never overwrite an established binding, including across overlapping scopes."""
    def __init__(self, timestamp):
        self.timestamp=timestamp;self.bindings={};self.certificates={};self.by_pair=defaultdict(dict)

    def add(self, entity, provider, pid, proof, scope='global', retained=None):
        validate_entity_id(entity);identifier(provider,pid);scope_value(scope)
        if not entity.startswith('athlete:'):raise ContractError('Team entities cannot enter the player ledger')
        key=(provider,pid,scope)
        for s,old in self.by_pair[(provider,pid)].items():
            if (s==scope or 'global' in (s,scope)) and old['entity_id']!=entity:
                raise IdentityConflict([dict(provider=provider,provider_id=pid,scope=scope,
                    established=old,proposed_entity_id=entity,proposed_evidence=proof)])
        cert=digest(json_bytes(proof));self.certificates[cert]=proof
        row=dict(entity_id=entity,provider=provider,provider_id=pid,scope=scope,
                 verification_status='verified',source_ref='idmap:'+cert,verified_at=self.timestamp)
        if retained is not None:row=dict(retained)
        self.bindings.setdefault(key,row)
        self.by_pair[(provider,pid)][scope]=self.bindings[key]

    def resolve(self, provider, pid, season=None):
        candidates=[r['entity_id'] for s,r in self.by_pair.get((provider,pid),{}).items()
                    if s=='global' or s==f'season:{season}']
        return next(iter(set(candidates))) if candidates else None

    def ordered(self):
        return [self.bindings[k] for k in sorted(self.bindings)]


def anchor(ledger, identifiers):
    known=[(p,i,ledger.resolve(p,i)) for p,i in identifiers if i]
    entities={e for _,_,e in known if e}
    if len(entities)>1:raise IdentityConflict([dict(kind='disagreeing_explicit_anchors',anchors=known)])
    return next(iter(entities)) if entities else None


def resolve(ledger, provider, provider_id, season=None):
    identifier(provider,provider_id)
    candidates={r['entity_id'] for r in ledger['bindings'] if r['provider']==provider and r['provider_id']==provider_id
                and (r['scope']=='global' or r['scope']==f'season:{season}')}
    if len(candidates)>1:raise IdentityConflict([dict(provider=provider,provider_id=provider_id,entities=sorted(candidates))])
    return next(iter(candidates)) if candidates else None
