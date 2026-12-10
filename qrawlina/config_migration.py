"""Non-destructive, byte-preserving migration of the canonical Crawlindo INI."""
from pathlib import Path
import os
import shutil
import stat
import tempfile


def migrate_config(source: Path, destination: Path) -> bool:
    """Publish a private complete copy only if the new name is absent.

    A same-directory hard link provides atomic no-clobber publication; on
    filesystems that cannot support it, fail safely and allow a later retry.
    The legacy file is never modified. No work occurs on module import.
    """
    if os.path.lexists(destination):
        return False
    try:
        info = source.stat()
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode):
        raise OSError("Legacy preferences are not a regular file")
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name == 'posix':
        destination.parent.chmod(0o700)
    staged = None
    try:
        with source.open('rb') as original:
            with tempfile.NamedTemporaryFile(mode='wb', dir=destination.parent,
                                             prefix='.qrawlina-migration-', delete=False) as target:
                staged = Path(target.name)
                if os.name == 'posix':
                    os.fchmod(target.fileno(), 0o600)
                shutil.copyfileobj(original, target)
                target.flush()
                os.fsync(target.fileno())
        try:
            os.link(staged, destination)
        except FileExistsError:
            return False
        return True
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)
