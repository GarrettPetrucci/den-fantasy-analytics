"""Hash-pinned local inputs and explicit network acquisition. No fallback source."""
import csv
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import gzip
import hashlib
from http.client import HTTPException
import io
import json
from pathlib import Path
from time import sleep
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from uuid import uuid4

from .scoring import ValidationHold

BASE = 'https://github.com/nflverse/nflverse-data/releases/download/'
_RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504, 618}
_ASSET_HOSTS = {'release-assets.githubusercontent.com', 'objects.githubusercontent.com'}
_ATTEMPTS = 3
_MAX_ASSET_BYTES = 200 * 1024 * 1024


class AssetDownloadError(OSError):
    def __init__(self, detail, *, status, attempts):
        super().__init__(f'nflverse download failed after {attempts} attempt(s): {detail}')
        self.status = status
        self.attempts = attempts


def download_asset(url, *, user_agent='DenFantasyWeekly/1', timeout=90):
    """Resolve each attempt from the public release route, never reuse a signed URL."""
    if not url.startswith(BASE) or urlsplit(url).query or urlsplit(url).fragment:
        raise ValueError('Expected a canonical nflverse release URL')
    for attempt in range(1, _ATTEMPTS + 1):
        status = None
        retry = False
        request = Request(url + '?den_fantasy_download=' + uuid4().hex, headers={
            'User-Agent': user_agent, 'Cache-Control': 'no-cache, no-store', 'Pragma': 'no-cache',
        })
        try:
            with urlopen(request, timeout=timeout) as response:
                status = response.status
                if status != 200:
                    detail = f'HTTP {status}'
                    retry = status in _RETRYABLE_STATUS
                else:
                    raw = response.read(_MAX_ASSET_BYTES + 1)
                    length = response.headers.get('Content-Length')
                    if len(raw) > _MAX_ASSET_BYTES:
                        detail = 'asset exceeds the size limit'
                    elif length is not None and (not length.isdecimal() or len(raw) != int(length)):
                        detail, retry = 'invalid or incomplete response body', True
                    elif not raw:
                        detail, retry = 'empty response body', True
                    else:
                        return raw, datetime.now(timezone.utc).isoformat(), response.headers, attempt
        except HTTPError as exc:
            with exc:
                status = exc.code
                detail = f'HTTP {status}'
                # GitHub may also report an expired asset signature as a generic denial.
                retry = status in _RETRYABLE_STATUS or (
                    status in (401, 403) and urlsplit(exc.geturl()).hostname in _ASSET_HOSTS)
        except (OSError, HTTPException):
            detail, retry = 'transport or interrupted response', True
        if not retry or attempt == _ATTEMPTS:
            # urllib exceptions can include signed URLs or remote error text.
            raise AssetDownloadError(detail, status=status, attempts=attempt) from None
        sleep(attempt)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False)+'\n', encoding='utf-8')


def routes(season):
    return {f'stats_player_week_{season}.csv':BASE+f'stats_player/stats_player_week_{season}.csv',
            f'stats_team_week_{season}.csv':BASE+f'stats_team/stats_team_week_{season}.csv',
            'schedules.csv':BASE+'schedules/games.csv', 'players.csv':BASE+'players/players.csv',
            f'roster_{season}.csv':BASE+f'rosters/roster_{season}.csv',
            f'pbp_{season}.csv.gz':BASE+f'pbp/play_by_play_{season}.csv.gz',
            f'snap_counts_{season}.csv':BASE+f'snap_counts/snap_counts_{season}.csv'}


class Sources:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.manifest = json.loads((self.root/'sources.json').read_text(encoding='utf-8'))
        if self.manifest.get('schema_version') != 1:
            raise ValidationHold('Unsupported source manifest')
        self.raw = {}
        for name, info in self.manifest['files'].items():
            p = (self.root/name).resolve()
            if not p.is_relative_to(self.root) or not info.get('url') or not info.get('retrieved_at'):
                raise ValidationHold('Invalid source path/provenance')
            clock = datetime.fromisoformat(info['retrieved_at'])
            if clock.utcoffset() is None:
                raise ValidationHold('Source retrieval timestamp must be aware')
            raw = p.read_bytes()
            if digest(raw) != info['sha256']:
                raise ValidationHold(f'Source hash mismatch: {name}')
            self.raw[name] = raw

    def rows(self, name):
        raw = self.raw[name]
        if name.endswith('.gz'):
            raw = gzip.decompress(raw)
        reader = csv.DictReader(io.StringIO(raw.decode('utf-8-sig'), newline=''))
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValidationHold(f'Missing/duplicate source columns: {name}')
        rows = list(reader)
        if any(None in r or None in r.values() for r in rows):
            raise ValidationHold(f'Malformed source rows: {name}')
        return rows


def acquire(root, season, fetch=None):
    """Explicit capture into an exclusive directory. A failed capture has no manifest."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=False)
    files, unavailable = {}, {}
    for name, url in routes(season).items():
        try:
            if fetch:
                raw, clock = fetch(url)
            else:
                raw, clock, _, _ = download_asset(url)
        except (OSError,URLError) as exc:
            if not name.startswith('snap_counts_'):
                raise
            unavailable[name] = dict(url=url,reason=str(exc),attempted_at=datetime.now(timezone.utc).isoformat())
            continue
        if not raw:
            raise ValidationHold(f'Empty nflverse response: {url}')
        (root/name).write_bytes(raw)
        files[name] = dict(url=url, retrieved_at=clock, sha256=digest(raw))
    write_json(root/'sources.json', dict(schema_version=1, season=season, files=files, unavailable=unavailable))
    return Sources(root)


def import_audit(audit, root, season=2026):
    """Preserve the recovered audit's authenticated bytes, not its calculated totals."""
    audit, root = Path(audit), Path(root)
    receipts = {}
    for n in ('downloads.json','downloads_current.json','downloads_extra.json'):
        for row in json.loads((audit/n).read_text()):
            if row.get('status') == 200:
                receipts[row['name']] = row
    snap = json.loads((audit/'followup/snap_download_receipt.json').read_text())
    receipts[f'snap_counts_{season}.csv'] = snap
    root.mkdir(parents=True, exist_ok=False)
    files = {}
    for name in routes(season):
        receipt = receipts[name]
        source = audit/('followup/'+name if name.startswith('snap_counts') else name)
        raw = source.read_bytes()
        if digest(raw) != receipt['sha256']:
            raise ValidationHold(f'Audit receipt mismatch: {name}')
        clock = (receipt.get('retrieved_at') or
                 (parsedate_to_datetime(receipt['date']).isoformat() if receipt.get('date') else
                  datetime.fromtimestamp(source.stat().st_mtime,timezone.utc).isoformat()))
        (root/name).write_bytes(raw)
        files[name] = dict(url=receipt['url'], retrieved_at=clock, sha256=digest(raw),
                           timestamp_basis='audit retrieval receipt' if receipt.get('retrieved_at') else
                           'audit HTTP Date' if receipt.get('date') else 'source file mtime estimate; original receipt has no clock')
    # Direct ESPN records authenticate the six formerly absent roster IDs and Deguara.
    current = json.loads((audit/'followup/espn_current_receipts.json').read_text())
    for receipt in current:
        if receipt.get('status',200) != 200 or receipt.get('error') or not receipt.get('sha256'):
            continue
        name = 'espn_athlete_'+str(receipt['id'])+'.json'
        source = audit/'followup'/name
        if source.exists() and digest(source.read_bytes()) == receipt['sha256']:
            (root/name).write_bytes(source.read_bytes())
            files[name] = dict(url=receipt['url'], retrieved_at=receipt['retrieved_at'], sha256=receipt['sha256'])
    write_json(root/'sources.json', dict(schema_version=1, season=season, files=files))
    return Sources(root)
