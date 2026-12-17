"""Execute existing and new release gates; create a receipt only after all pass."""
import json
import re
import subprocess
import sys
from pathlib import Path
from research import VERSION, discover, STRONG, ranked, RANKING_VERSION
from research_examples import DATA, history

ROOT=Path(__file__).resolve().parents[2]
RECEIPT=Path(__file__).with_name('build_receipt.json')
def main():
    RECEIPT.unlink(missing_ok=True)
    steps=[
        ('archived_pr2',['-m','unittest','discover','-s','apps/weekly-reversal-pr2','-p','test_*.py']),
        ('archived_pr2_host',['-m','unittest','discover','-s','apps/pr2-railway','-p','test_*.py']),
        ('archived_wyckoff',['-m','unittest','discover','-v','-s','apps/wyckoff-trial','-p','test_*.py']),
        ('wyckoff_compile',['-m','compileall','-q','apps/wyckoff-trial']),
        ('wyckoff_replay',['apps/wyckoff-trial/validation_replay.py']),
        ('early_rejection_and_daily',['-m','unittest','discover','-v','-s','apps/early-rejection','-p','test_*.py']),
        ('early_rejection_compile',['-m','compileall','-q','apps/early-rejection']),
        ('early_rejection_replay',['apps/early-rejection/validation_replay.py']),
        ('a1_replay',['apps/early-rejection/a1_replay.py']),
    ]
    evidence=[]
    for name,args in steps:
        proc=subprocess.run([sys.executable,*args],cwd=ROOT,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        print(name,proc.stdout,flush=True)
        if proc.returncode:raise SystemExit(proc.returncode)
        m=re.search(r'Ran (\d+) tests? in',proc.stdout)
        if 'unittest' in args and (not m or int(m.group(1))==0):raise RuntimeError('No tests executed: '+name)
        item=dict(name=name,status='passed')
        if m:
            item['tests']=int(m.group(1))
            skipped=re.search(r'skipped=(\d+)',proc.stdout)
            item['skipped']=int(skipped.group(1)) if skipped else 0
        evidence.append(item)
    examples={}
    for name in DATA:
        r=discover(history(name))
        if r['status'] not in STRONG:raise RuntimeError('Reference not detected: '+name)
        examples[name]=dict(status=r['status'],support=r['support'],date=r['confirmation_date'],lower_wick_pct=round(r['lower_wick_pct'],2))
    ranked_examples=ranked([dict(symbol=t,venue='NASDAQ',code=t,groups=['Reference'],market_cutoff='2026-12-16',status='evaluated',setups=[discover(history(t))]) for t in DATA])
    for position,(row,setup) in enumerate(ranked_examples,1):
        examples[row['symbol']].update(reference_rank=position,score=setup['rank_score'],structure=setup['structure_evidence'])
    if ranked_examples[0][0]['symbol']!='HUT' or examples['HUT']['structure']['stage']!='A+':
        raise RuntimeError('Structural reference replay failed')
    receipt=dict(scanner=VERSION,ranking_version=RANKING_VERSION,gates=evidence,reference_replays=examples,reference_scope='Retrospective 21-session Stock Analysis examples; not market-wide validation')
    RECEIPT.write_text(json.dumps(receipt,allow_nan=False),encoding='utf-8')
    print('BUILD_RECEIPT',json.dumps(receipt),flush=True)
if __name__=='__main__':main()
