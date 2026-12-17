"""Use the existing cache location; drop privileges before serving."""
import os,pwd,sys
from pathlib import Path
mount=os.environ.get('RAILWAY_VOLUME_MOUNT_PATH')
account=pwd.getpwnam('scanner')
if mount:
    directory=Path(mount)/'scanner-cache'
    if directory.is_symlink(): raise RuntimeError('Cache path must not be a symlink')
    directory.mkdir(mode=0o700,exist_ok=True)
    if os.geteuid()==0: os.chown(directory,account.pw_uid,account.pw_gid); directory.chmod(0o700)
    os.environ.setdefault('SCANNER_CACHE_PATH',str(directory/'ohlcv.sqlite3'))
if os.geteuid()==0:
    os.initgroups(account.pw_name,account.pw_gid); os.setgid(account.pw_gid); os.setuid(account.pw_uid); os.environ['HOME']=account.pw_dir
os.execv(sys.executable,[sys.executable,str(Path(__file__).with_name('research_server.py'))])
