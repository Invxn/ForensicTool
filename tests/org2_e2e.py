import json,subprocess
from pathlib import Path
BASE=Path(__file__).resolve().parents[1]
expected=json.loads((BASE/'docs/anchor-e2e.json').read_text(encoding='utf-8'))
script='/mnt/'+str(BASE.drive[0]).lower()+BASE.as_posix()[2:]+'/integrations/query_org2.sh'
r=subprocess.run(['C:/Windows/System32/wsl.exe','-d','Ubuntu','-u','root','--','bash',script,expected['snapshot']['commit']],check=True,capture_output=True)
actual=json.loads(r.stdout.decode('utf-8'))
assert actual['manifest_sha256']==expected['snapshot']['manifest_sha256']
assert actual['transaction_id']==expected['chain']['receipt']['transaction_id']
(BASE/'docs/org2-query.json').write_text(json.dumps({'queried_organization':'Org2MSP','record':actual,'matches_org1':True},ensure_ascii=False,indent=2),encoding='utf-8')
print('Org2 independently queried identical transaction and manifest SHA-256: OK')
