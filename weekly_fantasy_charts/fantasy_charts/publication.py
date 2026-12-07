"""Project-local immutable publications, with a verified fresh current copy.

Only publish complete output generated in the yielded empty staging directory.
This helper has no dependency on another Den Fantasy project.
"""
from contextlib import contextmanager, suppress
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import uuid

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def writable_path(path):
    """All publication writes and cleanup must stay in the authorized project."""
    path = Path(path).absolute()
    if not path.resolve().is_relative_to(PROJECT_ROOT):
        raise ValueError('Writes must stay inside weekly_fantasy_charts.')
    for ancestor in (path, *path.parents):
        if ancestor.exists() and _reparse(ancestor):
            raise ValueError('Writable paths cannot traverse symlinks or junctions.')
        if ancestor == PROJECT_ROOT:
            break
    return path


def _reparse(path):
    return path.is_symlink() or bool(getattr(path.lstat(), 'st_file_attributes', 0) & 0x400)


def version_number(name):
    match = re.fullmatch(r'v([0-9]{3,})', name)
    if not match:
        return None
    value = int(match[1])
    return value if value > 0 and name == f'v{value:03d}' else None


def next_version(base):
    base = Path(base)
    numbers = [version_number(p.name) for p in base.iterdir()
               if p.is_dir() and not _reparse(p)] if base.exists() else []
    return f'v{max((n for n in numbers if n is not None), default=0) + 1:03d}'


def week_output(root, season, week, scope=None):
    if not isinstance(season, int) or not 2000 <= season <= 2100 or not isinstance(week, int) or not 1 <= week <= 18:
        raise ValueError('Publication requires an explicit valid season and week.')
    root = Path(root)
    if any(part.lower() == 'current' or version_number(part.lower()) is not None for part in root.parts):
        raise ValueError('Publication root must not be inside current or a version directory.')
    base = root / str(season) / f'week_{week:02d}'
    if scope is not None:
        if not re.fullmatch(r'[a-z0-9]+(?:_[a-z0-9]+)*', scope) or scope == 'current' or version_number(scope) is not None:
            raise ValueError('Invalid publication scope.')
        base /= scope
    return base


def publication_season(season=None):
    value = season if season is not None else os.environ.get('DEN_FANTASY_SEASON')
    if value is None:
        raise ValueError('Pass season=2026 / --season 2026, or set DEN_FANTASY_SEASON; legacy week-only source folders do not identify a season.')
    result = int(value)
    if not 2000 <= result <= 2100:
        raise ValueError('Invalid publication season.')
    return result


def cli_season():
    import argparse
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument('--season', type=int)
    args, _ = parser.parse_known_args()
    return publication_season(args.season)


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def source_hashes(paths):
    return {str(Path(p).resolve()): file_hash(p) for p in paths}


def _tree(folder):
    files, directories = {}, []
    for path in sorted(folder.rglob('*')):
        if _reparse(path):
            raise ValueError('Publication cannot contain symlinks or junctions.')
        relative = path.relative_to(folder).as_posix()
        if path.is_file():
            files[relative] = file_hash(path)
        elif path.is_dir():
            directories.append(relative)
        else:
            raise ValueError('Unsupported publication entry.')
    return files, directories


def _remove_owned(path, parent):
    if path is not None and path.exists():
        writable_path(path)
        if _reparse(path) or path.resolve().parent != parent.resolve():
            raise ValueError(f'Unsafe publication cleanup: {path}')
        shutil.rmtree(path)


@contextmanager
def _lock(base):
    path = base / '.publication.lock'
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise RuntimeError(f'Another publication is committing in {base}; retry after it finishes. A crash may require manual lock recovery.') from exc
    try:
        with os.fdopen(descriptor, 'w') as file:
            file.write(str(os.getpid()))
        yield
    finally:
        with suppress(OSError):
            path.unlink()


def _rename(source, target):
    source.rename(target)


@contextmanager
def staged_publication(base, *, project, season, week, scope=None, expected=(), inputs=None, renderer=None, metadata=None):
    """Handled generation/copy/install failures leave old publication intact.

    Commit is locked per season/week/scope. Both copies are ready and hash-checked
    before renaming. Windows directory swaps use two renames with rollback; this
    is not a power-loss transaction. History is never deleted automatically.
    """
    week_output(Path('.'), season, week, scope)  # Validate metadata before creating output.
    base = writable_path(base)
    if any(part.lower() == 'current' or version_number(part.lower()) is not None for part in base.parts):
        raise ValueError('Publication base must not be inside current or a version directory.')
    base.mkdir(parents=True, exist_ok=True)
    if _reparse(base):
        raise ValueError('Publication base cannot be a symlink or junction.')
    staging = Path(tempfile.mkdtemp(prefix='.staging_', dir=base))
    replacement = backup = version = None
    installed = False
    try:
        yield staging
        if (staging / 'render_manifest.json').exists():
            raise ValueError('render_manifest.json is reserved for the publisher.')
        hashes, _ = _tree(staging)
        if not hashes or any(not (staging / name).is_file() or not (staging / name).stat().st_size for name in hashes):
            raise ValueError('Publication is empty or contains empty output files.')
        if any(name not in hashes for name in expected):
            raise ValueError('Publication is missing a required output file.')
        with _lock(base):
            name = next_version(base)
            version = base / name
            current = base / 'current'
            if os.path.lexists(version):
                raise FileExistsError(f'Publication version is already occupied: {version}')
            if os.path.lexists(current) and (not current.is_dir() or _reparse(current)):
                raise ValueError('current must be a normal directory.')
            manifest = {'schema_version': 1, 'project': project, 'version': name,
                        'season': season, 'week': week, 'scope': scope,
                        'published_at': datetime.now(timezone.utc).isoformat(),
                        'generated_file_count': len(hashes), 'generated_filenames': list(hashes),
                        'files_sha256': hashes, 'input_sha256': inputs or {},
                        'renderer_sha256': source_hashes(renderer or []),
                        'chart_metadata': metadata or {}}
            (staging / 'render_manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
            replacement = Path(tempfile.mkdtemp(prefix='.current_', dir=base))
            shutil.copytree(staging, replacement, dirs_exist_ok=True)
            if _tree(staging) != _tree(replacement):
                raise ValueError('Fresh current copy does not match staged publication.')
            try:
                _rename(staging, version)
                installed = True
                if current.exists():
                    backup = base / ('.previous_' + uuid.uuid4().hex)
                    _rename(current, backup)
                _rename(replacement, current)
                if _tree(current) != _tree(version):
                    raise ValueError('Installed current does not match canonical version.')
            except BaseException:
                # A signal can arrive just after rename succeeds. Remove only
                # this run's installed current copy before restoring the backup.
                if installed and not replacement.exists() and current.exists():
                    _remove_owned(current, base)
                if backup is not None and backup.exists():
                    _rename(backup, current)
                if installed:
                    _remove_owned(version, base)
                raise
            # Cleanup failure after commit must not report a failed render. The
            # immutable version and current are already complete and identical.
            with suppress(OSError):
                _remove_owned(backup, base)
    finally:
        for temporary in (staging, replacement):
            with suppress(OSError):
                _remove_owned(temporary, base)


def validate_png(path, size=None):
    from PIL import Image
    with Image.open(path) as image:
        if image.format != 'PNG' or (size is not None and image.size != size):
            raise ValueError('Rendered PNG has incorrect format or dimensions.')
        image.verify()
