from __future__ import annotations
import fcntl, os, tempfile
from contextlib import contextmanager
from pathlib import Path
from .errors import PathJailViolation, RuntimeGuardError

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


def retain_exact_file(root: Path, target: Path, content: bytes) -> None:
    """Create private exact bytes in the existing workspace without overwrite."""
    target = jailed_path(root, target)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    def fsync_dir(path):
        fd = os.open(path, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    fsync_dir(target.parent.parent)
    fd, temp_name = tempfile.mkstemp(prefix=".result-", dir=target.parent)
    temp = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temp, target)
        except FileExistsError:
            if target.read_bytes() != content:
                raise RuntimeGuardError("LOCAL_RESULT_ID_CONFLICT")
        fsync_dir(target.parent)
    finally:
        temp.unlink(missing_ok=True)
