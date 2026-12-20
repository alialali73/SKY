"""Build a review candidate from original IERS files. No signing or publishing."""
from pathlib import Path
import csv, argparse, json, math, hashlib, re, datetime as dt, urllib.request, sys
EPOCH=dt.date(1858,11,17)
def day(i): return EPOCH+dt.timedelta(days=i)
def check(x,msg):
    if not x: raise ValueError(msg)
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def write(p,obj): p.write_text(json.dumps(obj,allow_nan=False,separators=(',',':')),encoding='utf8')
def sources(c):
    return dict(c04='https://datacenter.iers.org/data/csv/eopc04_20u24.1962-now.csv',
        rapid='https://datacenter.iers.org/products/eop/rapid/standard/csv/finals2000A.all.csv',
        leaps='https://hpiers.obspm.fr/iers/bul/bulc/Leap_Second.dat',
        bulletin=f'https://datacenter.iers.org/data/16/bulletinc-{c:03d}.txt',
        usno='https://maia.usno.navy.mil/ser7/finals2000A.all')
def rows(p,c04):
    prev=None
    with p.open(encoding='ascii') as f:
        rd=csv.reader(f,delimiter=';')
        check(next(rd)[:27]==('MJD;Year;Month;Day;Type;x_pole;sigma_x_pole;y_pole;sigma_y_pole;x_rate;sigma_x_rate;y_rate;sigma_y_rate;Type;UT1-UTC;sigma_UT1-UTC;LOD;sigma_LOD;Type;dPsi;sigma_dPsi;dEpsilon;sigma_dEpsilon;dX;sigma_dX;dY;sigma_dY').split(';'),'columns')
        for a in rd:
            i=int(float(a[0]))
            check(i==float(a[0]) and day(i)==dt.date(*map(int,a[1:4])) and (prev==None or i==prev+1),f'gap or date {i}')
            prev=i
            if i<41317: continue
            v=[(float(a[j])*(.001 if j>=23 and not c04 else 1)) if a[j] else None for j in [5,7,14,23,25,6,8,15,24,26]]
            q=[a[j] for j in [4,13,18]]
            if c04:
                check(q==['','',''] and None not in v,f'C04 {i}')
                q=['published_c04_unflagged']*3
            yield [i,*v,*q]
def build(args):
    paths=dict(c04='c04.csv',rapid='rapid.csv',leaps='leaps.dat',bulletin=f'c{args.bulletin}.txt',usno='usno.txt')
    urls=sources(args.bulletin)
    root=args.source
    if args.fetch:
        root.mkdir(parents=True,exist_ok=False)
        for k,url in urls.items():
            with urllib.request.urlopen(url,timeout=60) as resp:
                check(resp.geturl().startswith('https://') and resp.status==200,'source')
                data=resp.read(15000001)
                check(100<len(data)<=15000000,k)
                (root/paths[k]).write_bytes(data)
    src={k:root/f for k,f in paths.items()}
    dig={k:sha(p) for k,p in src.items()}
    leap=src['leaps'].read_text()
    bulletin=' '.join(src['bulletin'].read_text().split())
    c=args.bulletin
    check(re.search(fr'Bulletin C 0*{c}\b',bulletin) and re.search(fr'Bulletin (?:C )?0*{c}\b',leap),'Bulletin C identity')
    # Conservative exclusive expiry. An actual newly scheduled leap needs review.
    expiry=dt.datetime.strptime(re.search('File expires on (.*)',leap)[1].strip(),'%d %B %Y').date()
    end=(expiry-EPOCH).days-1
    leaps=[]
    for li in leap.splitlines():
        if li.strip() and not li.lstrip().startswith('#'):
            m,d,mo,y,v=li.split()
            check(float(m).is_integer() and day(int(float(m)))==dt.date(int(y),int(mo),int(d)),'leap date')
            leaps.append([int(float(m)),int(v)])
    check(re.search(fr'UTC-TAI\s*=\s*-{leaps[-1][1]}\s*s',bulletin),'leap / Bulletin C offset')
    prev=json.loads(args.previous.read_bytes())
    check(prev['leaps']==leaps[:len(prev['leaps'])] and end>=prev['leapCoverage'][1],'leap regression')
    if len(leaps)>len(prev['leaps']) or 'NO leap second' not in bulletin:
        check(args.review_leap==f'{leaps[-1][0]}:{leaps[-1][1]}' and 'NO leap second' not in bulletin and leaps[-1][0]>prev['leapCoverage'][1],'new leap requires review of MJD:offset')
    main=list(rows(src['c04'],True)); join=main[-1][0]
    check(main[0][0]==41317 and join>=prev['c04'][-1][0],'C04 coverage')
    full=[];tail=[]
    for r in rows(src['rapid'],False):
        if r[0]<join or r[0]>end: continue
        if None in r[1:11]:
            check(all(r[j] is None for j in (4,5,9,10)) and not r[13],f'partial CIP {r[0]}')
            part=[r[j] for j in (0,1,2,3,6,7,8,11,12)]
            check(None not in part and part[-2:]==['prediction','prediction'],f'partial UT1 {r[0]}')
            tail.append(part)
        else:
            check(not tail and set(r[11:])<={'prediction','final'},'Rapid quality')
            full.append(r)
    check(full[0][0]==join and full[-1][0]>=prev['rapid'][-1][0],'Rapid coverage')
    check((tail or full)[-1][0]>= (prev.get('tail') or prev['rapid'])[-1][0],'UT1 coverage')
    # Independent format / unit check against the matching USNO weekly issue.
    raw={int(float(s[7:15])):s for s in src['usno'].read_text().splitlines() if s.strip()}
    ix=[(18,27),(37,46),(58,68),(97,106),(116,125),(27,36),(46,55),(68,78),(106,115),(125,134)]
    for r in full+tail:
        s=raw[r[0]]
        indices=range(10) if len(r)==14 else [0,1,2,5,6,7]
        values=[float(s[slice(*ix[j])])*(.001 if j in [3,4,8,9] else 1) for j in indices]
        flags=[dict(I='final',P='prediction')[s[j]] for j in ([16,57,95] if len(r)==14 else [16,57])]
        check(r[1:]==values+flags,f'USNO mismatch at {r[0]} (weekly issues must match)')
    obj=dict(format='SKY_EARTH_R2_V2',columns=prev['columns'],sourceSha256=dig,bulletin=c,
        leapCoverage=[41317,end],leaps=leaps,c04=main,rapid=full,tail=tail)
    def flat(a):
        return {r[0]:r for r in a['c04']+a['rapid'][1:]+a.get('tail',[])}
    a,b=flat(prev),flat(obj)
    overlap=sorted(a.keys()&b.keys())
    delta=[max(abs(a[m][j]-b[m][j]) for m in overlap if j<=3 or min(len(a[m]),len(b[m]))==14) for j in range(1,6)]
    check(all(x<=y for x,y in zip(delta,[.3,.3,.3,.01,.01])),'large overlap difference: review sources')
    result=args.out;result.mkdir(exist_ok=True,parents=True)
    path=result/'earth.json';write(path,obj)
    report=dict(inputs=dig,urls=urls,previous=sha(args.previous),sha256=sha(path),bytes=path.stat().st_size,
        c04=join,complete=full[-1][0],polarUT1=(tail or full)[-1][0],expiryExclusive=str(expiry),qualityEdges=[x[0] for x,y in zip(full,full[1:]) if x[11:]!=y[11:]],
        weeklyUsnoComparisons=len(full)+len(tail),overlap=len(overlap),maxDifferences=dict(zip(obj['columns'][1:6],delta)),
        changedRows=sum(a[i]!=b[i] for i in overlap))
    write(result/'review.json',report); print(json.dumps(report,indent=2))
if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for name in ['source','out','previous']:parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--bulletin',type=int,required=True)
    parser.add_argument('--review-leap')
    parser.add_argument('--fetch',action='store_true')
    build(parser.parse_args())
