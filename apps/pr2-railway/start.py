"""Prepare persistent storage then drop privileges before serving."""
import os
import pwd
import sys
from pathlib import Path

account=pwd.getpwnam('scanner')
mount=os.environ.get('RAILWAY_VOLUME_MOUNT_PATH')
if mount:
    directory=Path(mount)/'pr2-dashboard'
    directory.mkdir(mode=0o700,exist_ok=True)
    if directory.is_symlink():
        raise RuntimeError('Invalid scanner storage directory')
    if os.geteuid()==0:
        os.chown(directory,account.pw_uid,account.pw_gid)
        directory.chmod(0o700)
    os.environ.setdefault('PR2_SCAN_PATH',str(directory/'saved.json'))
if os.geteuid()==0:
    os.initgroups(account.pw_name,account.pw_gid)
    os.setgid(account.pw_gid)
    os.setuid(account.pw_uid)
    os.environ['HOME']=account.pw_dir
os.execv(sys.executable,[sys.executable,str(Path(__file__).with_name('pr2_host.py'))])
