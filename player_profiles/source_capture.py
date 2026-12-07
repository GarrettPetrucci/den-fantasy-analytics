"""Roster and supplemental profile acquisition extracted from the player master."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
from urllib.request import Request, urlopen

from .adapters.espn import parse_time
from .exports import digest, json_bytes
from .identity import ContractError

NFLVERSE = 'https://github.com/nflverse/nflverse-data/releases/download/'


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def safe(root, relative):
    root = Path(root).absolute()
    p = root / relative
    if Path(relative).is_absolute() or '..' in Path(relative).parts:
        raise ContractError('Path escapes profile storage')
    for part in (root, *p.parents, p):
        if part.exists() and (part.is_symlink() or (hasattr(part, 'is_junction') and part.is_junction()) or
                              getattr(part.stat(), 'st_file_attributes', 0) & 0x400):
            raise ContractError('Profile storage cannot contain symlinks or junctions')
    if not p.resolve().is_relative_to(root.resolve()):
        raise ContractError('Path escapes profile storage')
    return p


def fetch_url(url):
    with urlopen(Request(url, headers={'User-Agent': 'DenFantasyPlayerProfiles/1',
                                      'Cache-Control': 'no-cache'}), timeout=45) as response:
        if response.status != 200:
            raise ContractError(f'Unexpected HTTP status: {response.status}')
        return response.read(), dict(response.headers.items()), utcnow()


def capture(root, season, teams, *, fetch, clock=utcnow):
    """Require all configured ESPN rosters; report supplemental nflverse failures."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=False)
    urls = {f'espn_roster_{code}.json':
            f'https://site.api.espn.com/apis/site/v2/sports/football/nfl/teams/{team["espn_id"]}/roster?season={season}'
            for code, team in teams.items()}
    urls.update({'players.csv': NFLVERSE + 'players/players.csv',
                 f'roster_{season}.csv': NFLVERSE + f'rosters/roster_{season}.csv'})
    manifest = dict(schema_version=1, mode='capture', season=season, started_at=clock(),
                    status='collecting', teams=teams, files={}, errors={})
    with ThreadPoolExecutor(max_workers=4) as pool:
        pending = {pool.submit(fetch, url): (name, url) for name, url in urls.items()}
        for future in as_completed(pending):
            name, url = pending[future]
            try:
                raw, headers, retrieved = future.result()
                parse_time(retrieved)
                if not raw:
                    raise ContractError('Empty response')
                (root / name).write_bytes(raw)
                h = {k.lower(): v for k, v in headers.items()}
                effective, basis = retrieved, 'retrieval; provider observation time unavailable'
                if name.endswith('.json'):
                    data = json.loads(raw)
                    if data.get('timestamp'):
                        effective, basis = data['timestamp'], 'ESPN payload timestamp'
                elif h.get('last-modified'):
                    effective = parsedate_to_datetime(h['last-modified']).isoformat()
                    basis = 'HTTP Last-Modified'
                if parse_time(effective) > parse_time(retrieved):
                    raise ContractError('Source effective clock follows retrieval')
                manifest['files'][name] = dict(url=url, sha256=digest(raw), retrieved_at=retrieved,
                    effective_at=effective, effective_basis=basis, http_date=h.get('date'),
                    cache_age=h.get('age'), last_modified=h.get('last-modified'))
            except Exception as exc:
                manifest['errors'][name] = dict(url=url, attempted_at=clock(), error=str(exc))
    required = {n for n in urls if n.startswith('espn_roster_')}
    manifest.update(completed_at=clock(), status='complete' if required <= manifest['files'].keys() else 'failed')
    (root / 'sources.json').write_bytes(json_bytes(manifest))
    if manifest['status'] != 'complete':
        raise ContractError(f'Roster capture incomplete: {len(required & manifest["files"].keys())}/{len(required)}; see {root / "sources.json"}')
    return root


def load_capture(root):
    root = Path(root)
    raw = (root / 'sources.json').read_bytes()
    manifest = json.loads(raw)
    if manifest.get('schema_version') != 1 or manifest.get('status') != 'complete' or manifest.get('mode') not in ('capture', 'live', 'historical_seed'):
        raise ContractError('Source capture is incomplete or unsupported')
    payloads = {}
    for name, info in manifest['files'].items():
        payload = safe(root, name).read_bytes()
        if digest(payload) != info['sha256']:
            raise ContractError(f'Source hash mismatch: {name}')
        for key in ('retrieved_at', 'effective_at'):
            parse_time(info[key])
        payloads[name] = payload
    return manifest, payloads
