"""真实教学许可链验证，不使用模拟网关或伪造交易号。"""
import sys,json
from pathlib import Path
BASE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(BASE/'backend'))
from api import service
from enrichment import submit_anchor
scenario=json.loads((BASE/'docs/scenario-result.json').read_text(encoding='utf-8'))
snapshot=service.snapshot(scenario['cases'][0]['id'],'本机用户')
result=submit_anchor(snapshot['commit'],snapshot['manifest_sha256'],consent=True)
assert result['receipt']['confirmed'] is True
assert result['queried']['manifest_sha256']==snapshot['manifest_sha256']
(BASE/'docs/anchor-e2e.json').write_text(json.dumps({'snapshot':snapshot,'chain':result,'scope':'同一台电脑上的两组织教学网络，非独立机构部署'},ensure_ascii=False,indent=2),encoding='utf-8')
print('Signed Git snapshot, real Fabric commit and read-back: OK')
