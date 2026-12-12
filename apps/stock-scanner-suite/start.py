"""Prepare writable Railway storage while keeping the HTTP server unprivileged."""
import os
import pwd
import sys
from pathlib import Path

mount = os.environ.get('RAILWAY_VOLUME_MOUNT_PATH')
if mount:
    directory = Path(mount)/'scanner-cache'
    directory.mkdir(mode=0o700, exist_ok=True)
    if directory.is_symlink():
        raise RuntimeError('Cache directory must not be a symlink')
    if os.geteuid() == 0:
        account = pwd.getpwnam('scanner')
        os.chown(directory, account.pw_uid, account.pw_gid)
        directory.chmod(0o700)
    os.environ.setdefault('SCANNER_CACHE_PATH', str(directory/'ohlcv.sqlite3'))
if os.geteuid() == 0:
    account = pwd.getpwnam('scanner')
    os.initgroups(account.pw_name, account.pw_gid)
    os.setgid(account.pw_gid)
    os.setuid(account.pw_uid)
    os.environ['HOME'] = account.pw_dir
os.execv(sys.executable, [sys.executable, str(Path(__file__).with_name('server.py')), *sys.argv[1:]])
