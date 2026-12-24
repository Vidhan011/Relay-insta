"""Daily consistent SQLite snapshots on the persistent volume."""
import os
import sqlite3
from .db import DATA, db, stamp


def snapshot():
    folder = DATA / 'snapshots'
    folder.mkdir(mode=0o700, exist_ok=True)
    target = folder / (stamp()[:10] + '.sqlite')
    if target.exists():
        return
    temp = target.with_suffix('.partial')
    with db() as source, sqlite3.connect(temp) as dest:
        source.backup(dest)
        if dest.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise RuntimeError('Snapshot integrity check failed')
    dest.close()
    os.chmod(temp, 0o600)
    os.replace(temp, target)
    for old in sorted(folder.glob('????-??-??.sqlite'))[:-7]:
        old.unlink()
