import json,time
from pathlib import Path
import httpx
BASE=Path(__file__).resolve().parents[1]
users=json.loads((BASE/'data/users.json').read_text(encoding='utf-8'))
token=next(k for k,v in users.items() if v=='本机用户')
cid=json.loads((BASE/'docs/scenario-result.json').read_text(encoding='utf-8'))['cases'][0]['id']
results=[]
with httpx.Client(base_url='http://127.0.0.1:8765',headers={'Authorization':'Bearer '+token},timeout=30) as client:
    assert httpx.get('http://127.0.0.1:8765/api/cases',timeout=10).status_code==401
    rows=client.get(f'/api/cases/{cid}/files',params={'suffix':'.txt'}).json()['items']
    assert rows and all(r['path'].lower().endswith('.txt') for r in rows)
    for operation,body in [('timeline',{}),('audit',{}),('export_batch',{'inodes':[r['inode'] for r in rows]}),('report',{}),('snapshot',{}),('anchor',{'consent':True})]:
        r=client.post(f'/api/cases/{cid}/tasks/{operation}',json=body);r.raise_for_status();task=r.json()['task_id']
        deadline=time.monotonic()+120
        while True:
            value=client.get('/api/tasks/'+task).json()
            if value['status']!='running':break
            if time.monotonic()>deadline:raise TimeoutError(operation)
            time.sleep(.25)
        assert value['status']=='completed',(operation,value)
        results.append({'operation':operation,'status':value['status']})
(BASE/'docs/http-e2e.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
print('HTTP authentication, suffix filter, timeline, audit, batch export, report, signature, real anchor: OK')
