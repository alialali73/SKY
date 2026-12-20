"""Read-only candidate job in the SKY repository. No publisher key. No automatic commit."""
from pathlib import Path
import base64,os,sys,re,json,shutil,urllib.request,subprocess
from prepare import sha,check,sources
root=Path('sky_r2/updates/v1');last=root/'latest.json'
work=Path(os.environ.get('RUNNER_TEMP','work'))/'sky-candidate'
def monitor():
    check(last.exists(),'First publish the founding signed release')
    work.mkdir(parents=True,exist_ok=False)
    # Read only a content address. The offline signing tool verifies this signed parent.
    env=json.loads(last.read_bytes());m=json.loads(base64.b64decode(env['body'],validate=True))
    check(m['contract']==2 and m['channel']=='SKY_EARTH_V1' and re.fullmatch('[0-9a-f]{64}',m['sha']),'header')
    prev=root/'objects'/(m['sha']+'.json')
    check(sha(prev)==m['sha'],'wrong parent bytes')
    with urllib.request.urlopen(sources(0)['leaps'],timeout=30) as resp:
        text=resp.read(65536).decode('ascii')
    num=int(re.search(r'Updated through IERS Bulletin (?:C )?(\d+)',text)[1])
    check(num>=m['bounds']['bulletin'],'old bulletin')
    out=work/'candidate'
    subprocess.run([sys.executable,str(Path(__file__).with_name('prepare.py')),'--source',str(work/'sources'),
        '--out',str(out),'--previous',str(prev),'--bulletin',str(num),'--fetch'],check=True)
    new=json.loads((out/'review.json').read_bytes())
    changed=new['sha256']!=m['sha']
    if changed:shutil.copyfile(last,out/'previous.json')
    if 'GITHUB_OUTPUT' in os.environ:
        with open(os.environ['GITHUB_OUTPUT'],'a') as f: print('changed='+str(changed).lower(),file=f)
    print('REVIEW REQUIRED' if changed else 'UNCHANGED')
if __name__=='__main__':monitor()
