"""Retention for HamNavigator's own ADIF snapshots and Windows installer cache."""
import logging
from pathlib import Path
import re
import stat

LOG_LIMIT = 20
UPDATE_LIMIT = 2
INSTALLER = 'HamNavigator-MY-SHACK-Setup.exe'
_SNAPSHOT = re.compile(r'[0-9]{8}-[0-9]{6}-[a-f0-9]{8}-hamnavigator\.adi')
_RELEASE = re.compile(r'v([0-9]{1,9})\.([0-9]{1,9})\.([0-9]{1,9})')
log = logging.getLogger(__name__)


def regular(path, kind):
    """Never traverse a junction or symbolic link during cleanup."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return kind(info.st_mode) and not (
        getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def old_snapshots(path, newest=None):
    path = Path(path)
    folder = path.parent / 'backups'
    if path.name != 'hamnavigator.adi' or not regular(path.parent, stat.S_ISDIR) or not regular(folder, stat.S_ISDIR):
        return []
    files = [item for item in folder.iterdir()
             if _SNAPSHOT.fullmatch(item.name) and regular(item, stat.S_ISREG)]
    if len(files) <= LOG_LIMIT:
        return []
    # The snapshot made for this write wins even if the system clock went backwards.
    files.sort(key=lambda f: (f == newest, f.stat().st_mtime_ns, f.name))
    return files[:-LOG_LIMIT]


def old_installers(cache, newest=None):
    cache = Path(cache)
    if not regular(cache.parent, stat.S_ISDIR) or not regular(cache, stat.S_ISDIR):
        return []
    versions = []
    for directory in cache.iterdir():
        match = _RELEASE.fullmatch(directory.name)
        if not match or not regular(directory, stat.S_ISDIR):
            continue
        target = directory / INSTALLER
        if regular(target, stat.S_ISREG) and target.stat().st_size:
            versions.append((target == newest, tuple(map(int, match.groups())), target))
    return [item[-1] for item in sorted(versions)[:-UPDATE_LIMIT]]


def prune(paths, root, newest=None):
    # A locked old copy must not turn an already committed save into a failed save.
    try:
        candidates = paths(root, newest)
    except OSError as exc:
        log.warning("Cannot list old HamNavigator copies: %s", exc)
        return
    for path in candidates:
        try:
            if not regular(path.parent, stat.S_ISDIR) or not regular(path, stat.S_ISREG):
                continue
            path.unlink()
            if paths is old_installers and not any(path.parent.iterdir()):
                path.parent.rmdir()
        except OSError as exc:
            log.warning("Cannot remove old HamNavigator copy %s: %s", path, exc)
