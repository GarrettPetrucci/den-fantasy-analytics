"""Atomic write and OS writer lock extracted from coordinated statistics."""
from contextlib import contextmanager
import os
from pathlib import Path
from uuid import uuid4

def atomic(path,raw):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name('.'+path.name+'.'+uuid4().hex+'.tmp')
    try:
        with temporary.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
        os.replace(temporary,path)
    finally:
        if temporary.exists():temporary.unlink()


@contextmanager
def writer(base):
    """Kernel-enforced exclusion; no timeout or guessed stale-owner deletion."""
    base.mkdir(parents=True,exist_ok=True);stream=(base/'writer.lease').open('a+b')
    try:
        if stream.seek(0,2)==0:stream.write(b'0');stream.flush();os.fsync(stream.fileno())
        stream.seek(0)
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BaseException:
        stream.close();raise
    try:yield
    finally:
        stream.seek(0)
        if os.name=='nt':msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
        else:fcntl.flock(stream,fcntl.LOCK_UN)
        stream.close()


def safe_public(path):
    path = Path(path).absolute()
    for entry in (path, *path.parents):
        if entry.is_symlink() or entry.exists() and getattr(entry.lstat(), "st_file_attributes", 0) & 0x400:
            raise ValueError("Dashboard publication cannot traverse links or junctions")
    return path
