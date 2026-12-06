"""Build and verify the allowlisted Windows source distribution."""
import argparse
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent
FILES = ('AGENTS.md', 'README.md', 'Start_Watchlist.bat', 'app.py', 'dashboard.html',
         'feeds.py', 'requirements.txt', 'scanner.py', 'stock_groups_template.csv')
PREFIX = 'Weekly_Reversal_Watchlist/'


def digest(data):
    return sha256(data).hexdigest()


def build(output, revision):
    output.mkdir(parents=True, exist_ok=True)
    archive = output / 'Weekly_Reversal_Watchlist_Windows.zip'
    contents = {name: (ROOT / name).read_bytes() for name in FILES}
    bat = contents['Start_Watchlist.bat'].replace(b'\r\n', b'\n')
    contents['Start_Watchlist.bat'] = bat.replace(b'\n', b'\r\n')
    contents['BUILD_REVISION.txt'] = (revision + '\n').encode('utf-8')
    contents['SHA256SUMS.txt'] = ''.join(
        f'{digest(data)}  {name}\n' for name, data in sorted(contents.items())).encode('utf-8')
    with ZipFile(archive, 'w') as out:
        for name, data in sorted(contents.items()):
            out.writestr(ZipInfo(PREFIX + name), data, compress_type=ZIP_DEFLATED)
    with ZipFile(archive) as out:
        if (out.testzip() or set(out.namelist()) != {PREFIX + name for name in contents}
                or any(out.read(PREFIX + name) != data for name, data in contents.items())):
            raise RuntimeError('Package verification failed')
    archive.with_suffix('.zip.sha256').write_text(
        f'{digest(archive.read_bytes())}  {archive.name}\n', encoding='utf-8')
    return archive


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--revision', required=True)
    args = parser.parse_args()
    print(build(args.output, args.revision))
