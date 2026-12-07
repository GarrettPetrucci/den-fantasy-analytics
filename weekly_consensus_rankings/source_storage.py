"""Period-scoped source storage and recoverable replacement of saved artifacts."""
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import shutil
import tempfile

try:
    from .storage_paths import ROOT, DATA_ROOT
except ImportError:
    from storage_paths import ROOT, DATA_ROOT


def period_folder(season, week, root=None):
    if not 2000 <= season <= 2100 or not 1 <= week <= 18:
        raise ValueError('Season must be 2000-2100; regular-season week must be 1-18.')
    return Path(root or DATA_ROOT) / str(season) / f'week_{week:02d}'


def backup_files(paths):
    paths = [Path(p) for p in paths if Path(p).is_file()]
    if not paths:
        return None
    folder = paths[0].parent / 'backups' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    folder.mkdir(parents=True)
    for path in paths:
        shutil.copy2(path, folder / path.name)
    return folder


def save_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent,
                                         suffix='.tmp', delete=False) as file:
            temporary = Path(file.name)
            json.dump(value, file, indent=2)
            file.write('\n')
        os.replace(temporary, path)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()
