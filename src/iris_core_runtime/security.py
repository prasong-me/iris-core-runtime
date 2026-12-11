from __future__ import annotations
import fcntl, os
from contextlib import contextmanager
from pathlib import Path
from .errors import PathJailViolation

def jailed_path(root: Path, target: str | Path) -> Path:
    base=root.resolve(); raw=Path(target)
    candidate=(base/raw).resolve() if not raw.is_absolute() else raw.resolve()
    if candidate != base and base not in candidate.parents:
        raise PathJailViolation(f'PATH_JAIL_VIOLATION: {candidate} escapes {base}')
    return candidate

@contextmanager
def exclusive_lock(lock_path: Path):
    lock_path.parent.mkdir(parents=True,exist_ok=True)
    with lock_path.open('a+',encoding='utf-8') as stream:
        fcntl.flock(stream.fileno(),fcntl.LOCK_EX)
        try: yield
        finally: fcntl.flock(stream.fileno(),fcntl.LOCK_UN)

def atomic_write(root: Path, relative: str, content: str) -> Path:
    target=jailed_path(root,relative); target.parent.mkdir(parents=True,exist_ok=True)
    temp=jailed_path(root,relative+'.tmp'); temp.write_text(content,encoding='utf-8'); os.replace(temp,target)
    return target
