"""本机发布隐私审计。实际凭据只在内存中匹配，不输出值或指纹；检查结果不包含凭据值。"""
import argparse,json,mmap,sys,zipfile
from pathlib import Path
BASE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE/'backend'))

def signatures():
    from plugin_host import protect
    values=[];decrypted=0;failures=0
    def take(value,kind):
        if isinstance(value,str) and len(value)>=12:values.append((kind,value))
    def visit(value):
        nonlocal decrypted,failures
        if isinstance(value,dict):
            for key,item in value.items():
                if key=='_key' and isinstance(item,str) and item:
                    take(item,'encrypted_credential')
                    try:take(protect(item,True),'actual_credential');decrypted+=1
                    except Exception:failures+=1
                elif key.lower() in ('api_key','token','secret','password','private_key','access_token','authorization'):take(item,'actual_credential')
                visit(item)
        elif isinstance(value,list):
            for item in value:visit(item)
    for name in ('ai_workbench.json','plugins.json','anchor.json'):
        p=BASE/'data'/name
        if p.is_file():visit(json.loads(p.read_text(encoding='utf8')))
    users=BASE/'data/users.json'
    if users.is_file():
        for key in json.loads(users.read_text(encoding='utf8')):take(key,'actual_credential')
    private=BASE/'data/signing/application_ed25519'
    if private.is_file():take(private.read_text(encoding='utf8'),'private_signing_key')
    # Optional local signatures are read only when the operator explicitly supplies a path.
    import os
    custom=os.environ.get('FORENSIC_PRIVACY_SIGNATURES')
    if custom:
        owner=json.loads(Path(custom).read_text(encoding='utf8'))
        for value in owner.get('personal_identifiers',[]):values.append(('personal_identifier',value))
        for value in owner.get('personal_paths',[]):values.append(('personal_path',value))
    patterns={}
    for kind,value in values:
        for encoding in ('utf8','utf-16-le','gb18030'):
            try:patterns[value.encode(encoding)]=kind
            except UnicodeError:pass
        patterns[json.dumps(value,ensure_ascii=True)[1:-1].encode('ascii')]=kind
    return patterns,dict(decrypted_entries=decrypted,decryption_failures=failures,credential_patterns=sum(kind.endswith('credential') for kind,_ in values))

def audit(root):
    root=Path(root).resolve();patterns,coverage=signatures();findings=[];count=0;total=0;archive_count=0
    forbidden={'users.json','ai_workbench.json','plugins.json','launcher.json','application_ed25519','allowed_signers','audit.jsonl','pyvenv.cfg','direct_url.json'}
    def scan(data,rel):
        found=set()
        for value,kind in patterns.items():
            if data.find(value)>=0:found.add(kind)
        if found:findings.append(dict(file=rel,categories=sorted(found)))
    paths=[root] if root.is_file() else sorted(p for p in root.rglob('*') if p.is_file())
    for file in paths:
        rel=file.name if root.is_file() else file.relative_to(root).as_posix();count+=1;total+=file.stat().st_size
        if file.name in forbidden or file.suffix in ('.pyc','.pyo') or '__pycache__' in file.parts or (root.is_dir() and rel.startswith('app/data/')):
            findings.append(dict(file=rel,categories=['forbidden_release_artifact']))
        if file.stat().st_size:
            with file.open('rb') as stream,mmap.mmap(stream.fileno(),0,access=mmap.ACCESS_READ) as data:scan(data,rel)
        if file.suffix.lower() in ('.zip','.whl','.egg','.pt') and zipfile.is_zipfile(file):
            archive_count+=1
            with zipfile.ZipFile(file) as archive:
                for member in archive.infolist():
                    if member.is_dir():continue
                    # 模型权重的随机张量不作文本解压；pickle及元数据仍逐项核查。
                    if file.suffix.lower()=='.pt' and '/data/' in member.filename:continue
                    if member.file_size>32*1024*1024:
                        findings.append(dict(file=rel+'!'+member.filename,categories=['archive_member_requires_review']));continue
                    scan(archive.read(member),rel+'!'+member.filename)
    summary=dict(files=count,bytes=total,archives_checked=archive_count,findings=findings,coverage=coverage,passed=not findings and not coverage['decryption_failures'])
    return summary

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root');p.add_argument('--report',required=True);args=p.parse_args()
    result=audit(args.root);path=Path(args.report);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(dict(files=result['files'],findings=len(result['findings']),categories=sorted({c for f in result['findings'] for c in f['categories']}),coverage=result['coverage'],passed=result['passed']),ensure_ascii=False))
