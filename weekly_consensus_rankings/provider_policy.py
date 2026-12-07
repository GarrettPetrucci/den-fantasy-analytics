"""Explicit current provider admission, distinct from archived CSV compatibility."""
import hashlib
import json
from pathlib import Path

POLICY_ID = 'den-rankings-fp-ds-v1'
REQUIRED = ('FantasyPros', 'Draft Sharks')
INACTIVE = ('Yahoo Fantasy',)
POLICY_COLUMN = 'Provider Policy'


def current():
    return dict(schema_version=1, policy_id=POLICY_ID, required=list(REQUIRED),
                accepted=list(REQUIRED), inactive=list(INACTIVE),
                positions=['QB', 'RB', 'WR', 'TE', 'K', 'DST'],
                point_sources=list(REQUIRED))


def require_current(value):
    if value != current():
        raise ValueError('Rankings provider policy differs from required FP + Draft Sharks policy')
    return value


def describe_rows(rows):
    """Never infer current admission merely because a historical column is blank."""
    rows = list(rows)
    if not rows:
        raise ValueError('Empty rankings cannot establish provider policy')
    markers = {r.get(POLICY_COLUMN, '') for r in rows}
    if markers == {POLICY_ID}:
        for row in rows:
            if any(value not in ('', None) for key, value in row.items()
                   if key.startswith('Yahoo Fantasy ')):
                raise ValueError('Inactive Yahoo values in current rankings')
            names = [s.strip() for s in row.get('Websites', '').split('|') if s.strip()]
            if (not names or len(set(names)) != len(names) or not set(names) <= set(REQUIRED)
                    or str(len(names)) != str(row.get('Website Count'))
                    or not 0 <= int(row['Rank Source Count']) <= len(names)):
                raise ValueError('Invalid active rank-provider counts')
        represented = {s.strip() for r in rows for s in r['Websites'].split('|')}
        if represented != set(REQUIRED):
            raise ValueError('Both required providers must be represented')
        return current()
    if markers != {''}:
        raise ValueError('Unknown or mixed rankings provider policy')
    represented = [s for s in (*REQUIRED, *INACTIVE) if any(
        r.get(s + ' Rank', '') not in ('', None) or s in [v.strip() for v in r.get('Websites', '').split('|')]
        for r in rows)]
    return dict(schema_version=1, policy_id='historical-published-providers',
                accepted=represented, historical=True, point_sources=list(REQUIRED))


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def export_evidence(folder):
    folder = Path(folder)
    names = ('consensus_rankings.csv', 'source_comparison.csv', 'flex_rankings.csv', 'matching_review.csv')
    return dict(provider_policy=current(), files_sha256={name: file_hash(folder/name) for name in names})


def validate_export(folder, rows):
    description = describe_rows(rows)
    if description.get('policy_id') == POLICY_ID:
        path = Path(folder)/'provider_policy.json'
        if not path.is_file() or json.loads(path.read_bytes()) != export_evidence(folder):
            raise ValueError('Missing or changed provider-policy export evidence')
    return description
