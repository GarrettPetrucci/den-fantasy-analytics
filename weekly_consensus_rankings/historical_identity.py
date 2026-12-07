"""Evidence-backed, exact-provider-ID corrections to historical roster metadata.

Original source CSVs are never changed. Each correction requires a selected
season/week, exact position/name/provider ID, an observed original team/opponent,
and hash-verified locally saved primary evidence. No fuzzy identity matching or
unconditional FA-to-team fallback is permitted.
"""
import hashlib
import json
from pathlib import Path

try:
    from .storage_paths import ROOT, HISTORICAL_IDENTITIES, PLAYER_NAME_ALIASES, evidence_path
except ImportError:
    from storage_paths import ROOT, HISTORICAL_IDENTITIES, PLAYER_NAME_ALIASES, evidence_path


class IdentityError(ValueError):
    pass


def validate_evidence(evidence_list):
    if not isinstance(evidence_list, list) or not evidence_list:
        raise IdentityError('Identity correction requires locally verified evidence.')
    for evidence in evidence_list:
        relative = Path(evidence.get('local_file', ''))
        local = evidence_path(relative).resolve()
        if (relative.is_absolute() or not local.is_relative_to(ROOT) or not local.is_file() or
                not str(evidence.get('url', '')).startswith('https://') or
                hashlib.sha256(local.read_bytes()).hexdigest() != evidence.get('sha256')):
            raise IdentityError('Historical identity evidence is missing, outside the project, or changed.')


def load_name_aliases(path=None):
    path = Path(path or PLAYER_NAME_ALIASES)
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding='utf-8'))
    if data.get('schema_version') != 1 or not isinstance(data.get('aliases'), list):
        raise IdentityError('Invalid provider-ID name alias registry.')
    aliases = {}
    for item in data['aliases']:
        if any(not item.get(k) for k in ('source', 'position', 'player_id', 'observed_name', 'canonical_name')):
            raise IdentityError('Provider-ID alias lacks required identity fields.')
        key = (item['source'], item['position'], str(item['player_id']))
        if key in aliases or not key[2].isdigit():
            raise IdentityError('Duplicate or invalid provider-ID name alias.')
        validate_evidence(item.get('evidence'))
        aliases[key] = item
    return aliases


def canonical_name(row, source, aliases, normalize_name):
    item = aliases.get((source, row['Position'].strip().upper(), str(row.get('Player ID', ''))))
    if not item:
        return row['Player Name'].strip()
    if normalize_name(row['Player Name']) not in {normalize_name(item['observed_name']),
                                                normalize_name(item['canonical_name'])}:
        raise IdentityError('Provider-ID alias has an unexpected player name.')
    return item['canonical_name']


def load_resolutions(season, week, path=None):
    path = Path(path or HISTORICAL_IDENTITIES)
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding='utf-8'))
    if data.get('schema_version') != 1 or not isinstance(data.get('resolutions'), list):
        raise IdentityError('Invalid historical identity registry schema.')
    selected = []
    seen = set()
    for item in data['resolutions']:
        if item.get('season') != season or item.get('week') != week:
            continue
        required = ('id', 'position', 'name', 'team', 'sources', 'evidence', 'reason')
        if any(not item.get(key) for key in required):
            raise IdentityError('Historical identity resolution is missing required evidence/identity fields.')
        if not isinstance(item['sources'], dict) or not isinstance(item['evidence'], list):
            raise IdentityError('Malformed historical identity resolution.')
        for source, binding in item['sources'].items():
            if not str(binding.get('player_id', '')).isdigit() or not binding.get('observed_team'):
                raise IdentityError('Historical correction requires an exact provider ID and observed team.')
            key = (source, item['position'], str(binding['player_id']))
            if key in seen:
                raise IdentityError('Duplicate historical identity correction for a provider/player/period.')
            seen.add(key)
        validate_evidence(item['evidence'])
        selected.append(item)
    return selected


def resolve_row(row, source, resolutions, normalize_name, team_code):
    team, opponent = team_code(row['Team']), team_code(row['Opponent'])
    resolution = ''
    for item in resolutions:
        binding = item['sources'].get(source)
        if not binding or str(row.get('Player ID', '')) != str(binding['player_id']):
            continue
        if (row['Position'].strip().upper() != item['position'] or
                normalize_name(row['Player Name']) not in {
                    normalize_name(binding.get('observed_name', item['name'])), normalize_name(item['name'])}):
            raise IdentityError('Historical provider ID has an unexpected name or position.')
        if team != binding['observed_team']:
            # A provider may fix its own metadata later. Accept its verified
            # canonical assignment only when every corrected field also agrees.
            if team != item['team'] or ('opponent' in item and opponent != item['opponent']):
                raise IdentityError('Historical provider roster changed outside the reviewed correction.')
            continue
        if 'observed_opponent' in binding and opponent != binding['observed_opponent']:
            raise IdentityError('Historical provider opponent differs from reviewed evidence.')
        if item['team'] != team or ('opponent' in item and item['opponent'] != opponent):
            team = item['team']
            opponent = item.get('opponent', opponent)
            resolution = item['id'] + ': ' + item['reason']
    return team, opponent, resolution
