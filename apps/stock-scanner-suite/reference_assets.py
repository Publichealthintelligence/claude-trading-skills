"""Private reference asset registry; exact source bytes, not fabricated market data."""
import base64
import hashlib
import json
import os
from pathlib import Path

ASSET_ID='HEI-W-20261212-001'
SHA256='2ba3e0a04167d0698ae127c1440e2d6f146155150b43cd7bbd9397e7cd691efd'
SIZE=63094
PARTS=11
METADATA=dict(asset_id=ASSET_ID, ticker='HEI', timeframe='weekly',
    capture_date='2026-12-12', original_filename='1001690297.jpg',
    mime='image/webp', sha256=SHA256, byte_count=SIZE,
    validation='qualitative owner reference; exact historical signal dates unverified',
    description='Blue support accumulation and liquidity sweep followed by bullish engulfing. Green arrow marks bearish selling effort at resistance followed by bullish close above bearish open and lower rejection wick.',
    source_locator='private Library /HEI-W-20261212-001.sqlite3')

def import_reference(store, environ=None):
    env=os.environ if environ is None else environ
    parts=[env.get('HEI_REFERENCE_PART_'+str(i).zfill(2)) for i in range(PARTS)]
    if not any(parts):
        print('HEI reference not configured; numerical recognition remains available',flush=True)
        return False
    if not all(parts):
        raise ValueError('Incomplete HEI reference asset')
    data=base64.b64decode(''.join(parts),validate=True)
    if len(data)!=SIZE or hashlib.sha256(data).hexdigest()!=SHA256:
        raise ValueError('HEI reference asset fingerprint mismatch')
    with store.connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS reference_assets (asset_id TEXT PRIMARY KEY, sha256 TEXT NOT NULL, mime TEXT NOT NULL, metadata TEXT NOT NULL, image_bytes BLOB NOT NULL)')
        db.execute('INSERT OR IGNORE INTO reference_assets VALUES (?,?,?,?,?)',
                   (ASSET_ID,SHA256,METADATA['mime'],json.dumps(METADATA),data))
        row=db.execute('SELECT sha256,image_bytes FROM reference_assets WHERE asset_id=?',(ASSET_ID,)).fetchone()
        if row[0]!=SHA256 or hashlib.sha256(row[1]).hexdigest()!=SHA256:
            raise ValueError('Stored reference asset fingerprint mismatch')
    print(f'Private chart reference verified in database: {ASSET_ID}, {SIZE} bytes, SHA256 {SHA256}',flush=True)
    return True

SCHEMATICS={'ASA-entry-1.svg':'ASA-SCHEMATIC-ENTRY-1',
            'ASA-entry-2.svg':'ASA-SCHEMATIC-ENTRY-2'}

def import_schematics(store):
    with store.connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS reference_assets (asset_id TEXT PRIMARY KEY, sha256 TEXT NOT NULL, mime TEXT NOT NULL, metadata TEXT NOT NULL, image_bytes BLOB NOT NULL)')
        for filename,asset_id in SCHEMATICS.items():
            data=(Path(__file__).parent/'references'/filename).read_bytes()
            digest=hashlib.sha256(data).hexdigest()
            meta=dict(asset_id=asset_id,parent_asset=ASSET_ID,timeframe='weekly',
                validation='illustrative schematic, not historical OHLCV',
                source_locator='references/'+filename,sha256=digest,byte_count=len(data))
            db.execute('INSERT OR IGNORE INTO reference_assets VALUES (?,?,?,?,?)',
                       (asset_id,digest,'image/svg+xml',json.dumps(meta),data))
            row=db.execute('SELECT sha256,image_bytes FROM reference_assets WHERE asset_id=?',(asset_id,)).fetchone()
            if row[0]!=digest or hashlib.sha256(row[1]).hexdigest()!=digest:
                raise ValueError('Stored schematic fingerprint mismatch: '+asset_id)
            print(f'Chart schematic verified in database: {asset_id}, {len(data)} bytes, SHA256 {digest}',flush=True)
