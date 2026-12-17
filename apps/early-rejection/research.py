"""Daily support rejection research. Independent of every archived weekly strategy."""
from math import isfinite
from statistics import mean, median

VERSION = 'daily-reversal-research-v2'
RANKING_VERSION = 'structural-retest-v2'
RANK_WEIGHTS = dict(structure=30,retests=25,supply_exhaustion=25,rejection=10,accumulation=5,entry_risk_reward=3,group_momentum=2)
STRONG = frozenset(('strong_near_support','strong_await_pullback'))

def positive(x):
    return isinstance(x,(int,float)) and isfinite(x) and x>0

def valid(b):
    return len(b)==6 and all(positive(x) for x in b[1:5]) and b[3]<=min(b[1],b[4])<=max(b[1],b[4])<=b[2]

def discover(bars):
    """Only completed daily bars, with support evidence strictly before the signal."""
    def no(reason,status='no_setup',**fields):
        return dict(status=status,timeframe='daily',reason=reason,**fields)
    if len(bars)<21 or any(not valid(x) for x in bars[-253:]) or any(a[0]>=b[0] for a,b in zip(bars,bars[1:])):
        return no('Insufficient or invalid daily history','unavailable')
    hist=bars[-253:-1]; d,o,h,l,c,v=bars[-1]; p=hist[-1]
    if h<=l:return no('Zero candle range')
    width=h-l; body=abs(c-o); lower=min(o,c)-l; upper=h-max(o,c); loc=(c-l)/width
    wick=lower/width; uw=upper/width
    pin=wick>=.50 and lower>=2*body and uw<=.25 and loc>=.65
    engulf=p[4]<p[1] and c>o and o<=p[4] and c>=p[1] and loc>=.75 and body/width>=.50
    outside=l<p[3] and h>p[2] and c>o and loc>=.80 and body/width>=.50
    moderate=wick>=.35 and loc>=.60 and uw<=.35
    patterns=[]
    if pin:patterns.append('Strong lower wick / pin bar' if body/width>.10 else 'Dragonfly-style rejection')
    if engulf:patterns.append('Bullish engulfing')
    if outside:patterns.append('Bullish outside bar')
    if not patterns and moderate:patterns.append('Moderate lower wick')
    atr=mean(max(b[2]-b[3],abs(b[2]-a[4]),abs(b[3]-a[4])) for a,b in zip(hist[-15:-1],hist[-14:]))
    if atr<=0:return no('Zero historical volatility')
    candidates=[]
    for j,b in enumerate(hist):
        floor=b[3]; tol=min(.04,max(.015,.5*atr/floor))
        if not floor*(1-tol)<=l<=floor*(1+tol) or c<=floor:continue
        touches=[k for k,x in enumerate(hist[j:],j) if abs(x[3]/floor-1)<=tol]
        pivot=2<=j<len(hist)-2 and floor==min(x[3] for x in hist[j-2:j+3]) and any(x[3]>floor for x in hist[j-2:j]) and any(x[3]>floor for x in hist[j+1:j+3])
        departures=[k for k in range(j+1,len(hist)) if hist[k][4]>=floor+max(.05*floor,1.5*atr)]
        separated=bool(departures) and not any(x[4]<floor*(1-tol) for x in hist[departures[-1]+1:])
        recent=[k for k in touches if k>=len(hist)-8]
        recent_base=len(recent)>=2 and not any(x[4]<floor*(1-tol) for x in hist[recent[0]:])
        if not ((pivot and separated) or recent_base):continue
        kind='established pivot' if pivot and separated else 'recent repeated support'
        independent=0; last=-10
        for k in touches:
            if k-last>=3:independent+=1;last=k
        quality=(2 if kind=='established pivot' else 1,min(independent,3),min(len(recent),3),-abs(l/floor-1),j)
        candidates.append((quality,floor,tol,touches,kind,departures[-1] if separated else None))
    evidence=dict(confirmation_date=d,lower_wick_pct=100*wick,upper_wick_pct=100*uw,wick_body_ratio=lower/body if body else None,close_position=loc,signal_ohlcv=dict(date=d,timeframe='daily',open=o,high=h,low=l,close=c,volume=v if positive(v) else None),atr14=atr,daily_change_pct=100*(c/p[4]-1))
    if not candidates:
        return no('Reversal shape without verified preceding support','unverified_support',setup=' / '.join(patterns),**evidence) if patterns else no('No verified support retest')
    quality,floor,tol,touches,kind,departure=max(candidates,key=lambda x:x[0])
    sweep=l<floor<c
    if sweep and loc>=.70 and (c>o or moderate):patterns.append('Support sweep and reclaim')
    strong=pin or engulf or outside
    distance=100*(c/floor-1); origin_distance=100*(c/l-1)
    extended=distance>5 or origin_distance>5 or c-l>1.5*atr
    status=('strong_await_pullback' if extended else 'strong_near_support') if strong else ('moderate_rejection' if patterns else 'developing_support')
    vv=[x[5] for x in hist[-20:] if positive(x[5])]
    rv=v/mean(vv) if len(vv)==20 and positive(v) else None
    resistance=[b[2] for i,b in enumerate(hist[2:-2],2) if b[2]>=max(x[2] for x in hist[i-2:i+3]) and b[2]>h]
    nearest=min(resistance) if resistance else None
    score=round((40 if strong else 15 if patterns else 0)+20*wick+15*loc+8*quality[0]+3*quality[1]+(5 if sweep else 0)+min(5,max(0,(rv or 0)-1)*5)-min(12,max(0,origin_distance-5)),2)
    return no('Verified preceding support; '+('strong reversal, await pullback' if extended and strong else 'strong reversal near support' if strong else 'secondary watchlist'),status,
        setup=' / '.join(patterns) or 'Developing support retest',support=floor,support_date=hist[touches[0]][0],support_dates=[hist[k][0] for k in touches],support_kind=kind,independent_touches=quality[1],support_departure_date=hist[departure][0] if departure is not None else None,
        support_tolerance_pct=100*tol,distance_pct=distance,distance_from_low_pct=origin_distance,
        volume_ratio=rv,entry_trigger=c,confirmation_above=h,invalidation=l,origin_low=l,entry_zone_high=h,
        pullback_zone=[max(l,floor*(1-tol)),min(c,max(floor,l)+.5*atr)],nearest_resistance=nearest,
        risk_reward_at_close=(nearest-c)/(c-l) if nearest and c>l else None,quality_score=score,structure_evidence=best_structural_sequence(bars[-81:],candidates,atr,rv),**evidence)

def number(value):
    return float(value) if isinstance(value,(int,float)) and isfinite(value) else None

def clamp(value):
    return min(1.,max(0.,value))

def structural_sequence(bars,floor,tol,atr,rv):
    """Confirmed prior swing break, distinct defended-support tests and thin stress candle.
    A deep support retest below the broken high is not a retest of that high.
    All pivots, breakout and first test must precede the signal.
    """
    result=dict(version='structural-retest-v2',stage='rejection_only',breakout_date=None,
        external_high=None,retest_dates=[],stress_confirmed=False,body_fraction=None,
        volume_ratio=rv,breakout_volume_ratio=None,retest_of_breakout_level=False)
    if len(bars)<21 or not positive(atr):return result
    last=len(bars)-1
    d,o,h,l,c,v=bars[-1]
    if h<=l:return result
    body=abs(c-o)/(h-l)
    lower=(min(o,c)-l)/(h-l); loc=(c-l)/(h-l)
    result['body_fraction']=round(body,4)
    candidates=[]
    for j in range(2,last-4):
        pivot=bars[j][2]
        if pivot!=max(b[2] for b in bars[j-2:j+3]) or not any(b[2]<pivot for b in bars[j-2:j]) or not any(b[2]<pivot for b in bars[j+1:j+3]):continue
        # A meaningful intervening decline, not a local wiggle.
        for k in range(j+3,last-2):
            if last-k>30:continue
            if bars[k-1][4]>pivot or bars[k][4]<=pivot+.10*atr:continue
            if pivot-min(b[3] for b in bars[j+1:k])<max(.08*pivot,1.5*atr):continue
            if any(b[4]>pivot+.10*atr for b in bars[j+1:k]):continue
            if bars[k][4]<floor+max(.05*floor,atr):continue
            # The defended floor must already exist in the base before the break.
            if not any(abs(b[3]/floor-1)<=tol for b in bars[j+1:k]):continue
            if any(b[4]<floor*(1-tol) for b in bars[k+1:]):continue
            tests=[];armed=True;rebound=None
            for t in range(k+1,last+1):
                b=bars[t]
                touch=floor*(1-tol)<=b[3]<=floor*(1+tol) and b[4]>=floor*(1-tol)
                if armed and touch:
                    tests.append(t);armed=False
                elif not armed and b[4]>=floor+max(.05*floor,atr):
                    armed=True;rebound=t
            # Latest candle must belong to the final test, not a runaway bounce.
            active=bool(tests) and last-tests[-1]<=3 and not armed and floor*(1-tol)<=l<=floor*(1+tol) and c>floor
            if not active:continue
            first=tests[0]
            breakout_vols=[b[5] for b in bars[k:first] if positive(b[5])]
            phase_ratio=v/mean(breakout_vols) if positive(v) and len(breakout_vols)>=2 else None
            earlier_vols=[b[5] for b in bars[tests[0]:tests[0]+2] if positive(b[5])] if len(tests)>=2 else []
            first_ratio=v/mean(earlier_vols) if positive(v) and len(earlier_vols)==2 else None
            stress=len(tests)>=2 and body<=.20 and lower>=.50 and loc>=.65 and rv is not None and rv<=.80 and phase_ratio is not None and phase_ratio<=.80 and first_ratio is not None and first_ratio<=.90
            stage='A+' if stress else 'double_retest' if len(tests)>=2 else 'first_retest'
            score=(int(stress),min(len(tests),2),pivot,k)
            candidates.append((score,dict(result,stage=stage,breakout_date=bars[k][0],external_high=pivot,
                breakout_close=bars[k][4],retest_dates=[bars[t][0] for t in tests],stress_confirmed=stress,
                breakout_volume_ratio=round(phase_ratio,4) if phase_ratio is not None else None,
                first_test_volume_ratio=round(first_ratio,4) if first_ratio is not None else None,
                retest_of_breakout_level=abs(floor/pivot-1)<=tol)))
            break
    if candidates:return max(candidates,key=lambda x:x[0])[1]
    return result

def best_structural_sequence(bars,candidates,atr,rv):
    """Choose the strongest chronological sequence among independently verified support levels.
    Never prefer an arbitrary support solely because it resembles a reference screenshot.
    """
    stages={'rejection_only':0,'first_retest':1,'double_retest':2,'A+':3}
    distinct={}
    for quality,floor,tol,*_ in candidates:
        key=(floor,tol)
        if key not in distinct or quality>distinct[key]:distinct[key]=quality
    evaluated=[]
    for (floor,tol),quality in distinct.items():
        e=structural_sequence(bars,floor,tol,atr,rv)
        e.update(defended_support=floor,support_tolerance_pct=100*tol)
        evaluated.append(((stages[e['stage']],quality),e))
    return max(evaluated,key=lambda x:x[0])[1]

def quality_components(row,s,peers):
    """Structural priority: every fully evidenced A+ scores at least 80; other setups <=75."""
    e=s.get('structure_evidence') or {}
    verified=e.get('version')==RANKING_VERSION and e.get('stage') in ('first_retest','double_retest','A+')
    tests=min(2,len(e.get('retest_dates',[]))) if verified else 0
    structure=30 if verified else 0
    retests=12.5*tests
    supply=25 if verified and tests==2 and e.get('stage')=='A+' and e.get('stress_confirmed') is True else 0
    wick=number(s.get('lower_wick_pct'))
    loc=number(s.get('close_position'))
    shape=clamp(wick/75) if wick is not None else 0.
    if 'Bullish engulfing' in s.get('setup','') or 'Bullish outside bar' in s.get('setup',''):
        ohlc=s.get('signal_ohlcv') or {}
        o,h,l,c=(number(ohlc.get(k)) for k in ('open','high','low','close'))
        if None not in (o,h,l,c) and h>l:shape=max(shape,clamp((c-o)/(h-l)/.75))
    rejection=6*shape+4*clamp(loc or 0)
    kind=s.get('support_kind')
    accumulation=(3 if kind=='established pivot' else 2 if kind=='recent repeated support' else 0)+2*clamp((number(s.get('independent_touches')) or 0)/3)
    distance=number(s.get('distance_pct'));origin=number(s.get('distance_from_low_pct'))
    rr=number(s.get('risk_reward_at_close'))
    entry=2*clamp(1-max(0,distance,origin)/20) if None not in (distance,origin) else 0.
    entry+=clamp(rr/3) if rr is not None else 0.
    momentum=max((1*clamp(p['strong']/p['evaluated']/.20)+
                  (clamp(p['median_daily_change_pct']/3) if p['median_daily_change_pct'] is not None else 0.)
                  for p in peers if p['evaluated']>=3),default=0.)
    values=(structure,retests,supply,rejection,accumulation,entry,momentum)
    return {k:round(min(RANK_WEIGHTS[k],max(0.,v)),2) for k,v in zip(RANK_WEIGHTS,values)}

def ranked(rows):
    """Only independently qualified strong setups; entry readiness is separate."""
    groups={}
    for row in rows:
        if row.get('status')!='evaluated':continue
        s=next(iter(row.get('setups',[])),{})
        if s.get('status')=='unavailable':continue
        for g in set(row.get('groups',[])):
            key=(row.get('market_cutoff'),g)
            n=groups.setdefault(key,[0,0,[]]);n[0]+=1;n[1]+=int(s.get('status') in STRONG)
            change=number(row.get('daily_change_pct',s.get('daily_change_pct')))
            if change is not None:n[2].append(change)
    out=[]
    for row in rows:
        for s in row.get('setups',[]):
            if row.get('status')!='evaluated' or s.get('status') not in STRONG:continue
            peers=[]
            for g in sorted(set(row.get('groups',[]))):
                key=(row.get('market_cutoff'),g)
                if key not in groups:continue
                n,k,changes=groups[key]
                peers.append(dict(group=g,evaluated=n,strong=k,return_samples=len(changes),
                    median_daily_change_pct=round(median(changes),4) if len(changes)>=3 else None))
            parts=quality_components(row,s,peers)
            out.append((row,dict(s,rank_score=round(sum(parts.values()),2),score_components=parts,
                ranking_version=RANKING_VERSION,group_context=peers)))
    return sorted(out,key=lambda x:(-x[1]['rank_score'],x[1]['status']!='strong_near_support',x[0].get('venue',''),x[0].get('code','')))

# Broad US sector ETF research proxies; explicit industry classifications, not ETF holdings.
SECTOR_GROUPS = {
 'XLK': ('Technology', 'Software - Application|Software - Infrastructure|Computer Hardware|Communication Equipment|Electronic Components|Information Technology Services|Semiconductors|Semiconductor Equipment & Materials|Scientific & Technical Instruments|Electronics & Computer Distribution|Consumer Electronics'),
 'XLF': ('Financials', 'Capital Markets|Financial Data & Stock Exchanges|Credit Services|Asset Management|Banks - Regional|Banks - Diversified|Insurance - Property & Casualty|Insurance - Diversified|Insurance - Life|Insurance - Reinsurance|Insurance - Specialty|Insurance Brokers|Financial Conglomerates|Mortgage Finance'),
 'XLV': ('Health Care', 'Health Information Services|Drug Manufacturers - General|Drug Manufacturers - Specialty & Generic|Biotechnology|Diagnostics & Research|Medical Devices|Medical Distribution|Medical Instruments & Supplies|Medical Care Facilities|Healthcare Plans'),
 'XLI': ('Industrials', 'Aerospace & Defense|Electrical Equipment & Parts|Specialty Industrial Machinery|Building Products & Equipment|Engineering & Construction|Waste Management|Airports & Air Services|Specialty Business Services|Railroads|Rental & Leasing Services|Industrial Distribution|Integrated Freight & Logistics|Farm & Heavy Construction Machinery|Airlines|Conglomerates|Consulting Services|Staffing & Employment Services|Security & Protection Services|Pollution & Treatment Controls|Marine Shipping|Business Equipment & Supplies|Metal Fabrication'),
 'XLB': ('Materials', 'Specialty Chemicals|Other Industrial Metals & Mining|Copper|Gold|Silver|Tin Mining|Other Precious Metals & Mining|Platinum Group Metals Mining|Gold & Silver Mining|Lithium Mining & Development|Rare Earths Mining & Development|Mining Royalties|Agricultural Inputs|Aluminum|Chemicals|Steel|Paper & Paper Products|Lumber & Wood Production|Packaging & Containers|Building Materials|Coking Coal'),
 'XLE': ('Energy', 'Oil & Gas Integrated|Oil & Gas Exploration & Production|Oil & Gas Drilling|Oil & Gas Equipment & Services|Oil & Gas Refining & Marketing|Oil & Gas Midstream|Thermal Coal'),
 'XLU': ('Utilities', 'Utilities - Independent Power Producers|Utilities - Regulated Electric|Utilities - Renewable|Utilities - Diversified|Utilities - Regulated Gas|Utilities - Regulated Water'),
 'XLC': ('Communication Services', 'Internet Content & Information|Telecom Services|Electronic Gaming & Multimedia|Entertainment|Advertising Agencies|Publishing|Broadcasting'),
 'XLY': ('Consumer Discretionary', 'Auto Manufacturers|Auto & Truck Dealerships|Restaurants|Internet Retail|Footwear & Accessories|Travel Services|Specialty Retail|Apparel Manufacturing|Luxury Goods|Home Improvement Retail|Resorts & Casinos|Leisure|Gambling|Lodging|Apparel Retail|Auto Parts|Recreational Vehicles|Department Stores|Residential Construction'),
 'XLP': ('Consumer Staples', 'Discount Stores|Packaged Foods|Beverages - Non-Alcoholic|Household & Personal Products|Beverages - Brewers|Beverages - Wineries & Distilleries|Grocery Stores|Tobacco|Confectioners|Farm Products|Food Distribution'),
 'XLRE': ('Real Estate', 'Real Estate Services|Real Estate - Development|Real Estate - Diversified|REIT - Specialty|REIT - Hotel & Motel|REIT - Retail|REIT - Office|REIT - Diversified|REIT - Industrial|REIT - Residential|REIT - Healthcare Facilities'),
}

def sector_focus(rows):
    """Top four sector proxies from the latest verified US session, not ETF returns."""
    eligible=[r for r in rows if r.get('venue') in {'NYSE','NASDAQ','NYSEAMERICAN','NYSEARCA','BATS'}
              and r.get('status')=='evaluated' and r.get('market_cutoff')]
    if not eligible:return []
    session=max(r['market_cutoff'] for r in eligible)
    # Only uniquely mapped groups; leave ambiguous and unclassified stocks out.
    memberships={}
    for etf,(_,groups) in SECTOR_GROUPS.items():
        for group in groups.split('|'):memberships.setdefault(group,set()).add(etf)
    buckets={}; seen=set()
    for r in sorted(eligible,key=lambda x:(x.get('symbol','').upper(),x.get('venue',''),x.get('code',''))):
        if r['market_cutoff']!=session:continue
        symbol=r.get('symbol','').upper()
        if not symbol or symbol in seen:continue
        matches=set().union(*(memberships.get(g,set()) for g in r.get('groups',[])))
        if len(matches)!=1:continue
        s=next(iter(r.get('setups',[])),{})
        change=number(r.get('daily_change_pct',s.get('daily_change_pct')))
        if change is None or s.get('status')=='unavailable':continue
        seen.add(symbol)
        buckets.setdefault(next(iter(matches)),[]).append((change,s.get('status') in STRONG))
    out=[]
    for etf,samples in buckets.items():
        n=len(samples); strong=sum(x[1] for x in samples); momentum=median(x[0] for x in samples)
        if n<5 or strong<1:continue
        breadth=strong/n
        score=round(60*clamp(breadth/.20)+40*clamp(momentum/3),2)
        out.append(dict(etf=etf,sector=SECTOR_GROUPS[etf][0],score=score,evaluated=n,strong=strong,
                        median_daily_change_pct=round(momentum,4),session=session))
    out.sort(key=lambda s:(-s['score'],-s['strong'],s['etf']))
    return [dict(s,rank=i) for i,s in enumerate(out[:4],1)]
