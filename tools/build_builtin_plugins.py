"""维护自带插件清单及从旧 Service 迁移签名实现。仅开发时执行。"""
import json
from pathlib import Path
BASE=Path(__file__).resolve().parents[1]
def manifest(pid,name,description,capabilities,actions,settings=[]):
    root=BASE/'plugins'/pid;root.mkdir(parents=True,exist_ok=True)
    data=dict(id=pid,name=name,version='1.0.0',api_version=1,entry='plugin.py',description=description,capabilities=capabilities,
        actions=[dict(id=i,label=label,**opts) for i,label,opts in actions],settings=settings)
    (root/'manifest.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
manifest('ai_assistant','AI 案件助手','可选模型报告与 MCP 案件代理；关闭后核心取证继续离线运行。',
    ['model.network','case.read','audit.append','report.write','mcp.scoped'],
    [('test_connection','测试模型连接',{}),('report_draft','模型辅助报告',{'consent':True}),('agent_analyze','MCP 代理分析',{'consent':True,'prompt':True})],
    [dict(id='base_url',label='模型 API 根地址（含 /v1，按服务要求）',default='http://127.0.0.1:11434/v1'),
     dict(id='model',label='模型名称',default=''),dict(id='api_key',label='API 密钥（加密保存，留空保留原值）',secret=True)])
manifest('git_snapshot','Git 签名与存证桥接','本机签名快照、历史与签名核验；导出区块链交接摘要，不自动推送仓库或上链。',
    ['case.read','git.local','audit.append','handoff.write'],
    [('create_snapshot','创建签名快照',{}),('history','查看版本历史',{}),('verify_latest','核验最新签名与清单',{}),('anchor_payload','导出区块链交接文件',{})])
path=BASE/'backend/service.py';text=path.read_text(encoding='utf-8')
start=text.index('    def snapshot(');end=text.index('    def report(',start)
body=text[start:end]
if 'signed_snapshot' not in body:
    lines=body.splitlines()[1:]
    implementation='\n'.join(line[4:] for line in lines).replace('self.','service.')
    (BASE/'backend/git_runtime.py').write_text('"""Git 自带插件签名实现；核心保留兼容委托入口。"""\nimport hashlib,subprocess\nfrom legacy_core import now,canonical\n\ndef signed_snapshot(service,cid,actor):\n'+implementation+'\n',encoding='utf-8')
    text=text[:start]+'''    def snapshot(self,cid,actor):
        """兼容旧入口。签名实现由独立 Git 插件运行时维护。"""
        from git_runtime import signed_snapshot
        return signed_snapshot(self,cid,actor)
'''+text[end:]
text=text.replace('def report(self,cid,actor,use_model=False,consent=False):','def report(self,cid,actor,use_model=False,consent=False,model_settings=None):')
text=text.replace('provenance=narrative_from_model(evidence,info[\'hypothesis\'],consent=consent)',
    "if model_settings is None: provenance=narrative_from_model(evidence,info['hypothesis'],consent=consent)\n                else:\n                    from ai_runtime import narrative\n                    provenance=narrative(evidence,info['hypothesis'],model_settings,consent)")
path.write_text(text,encoding='utf-8')
