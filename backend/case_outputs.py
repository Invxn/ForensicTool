"""案件成果归集：可交付副本集中保存，内部登记与审计路径保持稳定。"""
import os,json,html,hashlib,shutil,uuid,time
from pathlib import Path
from urllib.parse import quote

CATEGORIES={'reports':'报告','exports':'导出副本','plugin_outputs':'插件结果'}
EXCLUDED={'.git','.runtime','__pycache__','.cache','cache','tmp'}

def location(service,cid,actor):
    service.access(cid,actor);case=(service.root/cid).resolve();root=(case/'成果').resolve()
    if not root.is_relative_to(case) or root==case:raise ValueError('成果目录必须位于当前案件内')
    return root

def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def collect(service,cid,actor,force=True):
    from legacy_core import now,check_cancelled
    from task_feedback import report
    from filelock import FileLock
    root=location(service,cid,actor);case=service.root/cid;root.mkdir(exist_ok=True)
    with service.case_lock(cid),FileLock(str(case/'.outputs.lock'),timeout=30):
        ledger=root/'成果清单.json';old={}
        if ledger.exists():
            try:old={r['relative_path']:r for r in json.loads(ledger.read_text(encoding='utf8'))['items']}
            except (OSError,ValueError,KeyError):pass
        paths=[];errors=[]
        for name,title in CATEGORIES.items():
            source=case/name
            if not source.exists():continue
            if not source.resolve().is_relative_to(case.resolve()):errors.append(dict(file=title,reason='来源目录不在当前案件内'));continue
            for current,dirs,files in os.walk(source,followlinks=False):
                dirs[:]=[d for d in dirs if d not in EXCLUDED and not (Path(current)/d).is_symlink() and not (Path(current)/d).is_junction()]
                for name in files:
                    p=Path(current)/name
                    if p.suffix in ('.lock','.tmp','.part','.pyc'):continue
                    if p.resolve().is_relative_to(case.resolve()):paths.append((p,Path(title)/p.relative_to(source)))
        for p in case.iterdir():
            if p.is_file() and p.resolve().is_relative_to(case.resolve()) and p.name not in ('users.json','ai_workbench.json','plugins.json','launcher.json','allowed_signers') and p.suffix in ('.json','.jsonl','.csv','.md','.txt','.html'):
                group='审计与时间线' if p.name in ('audit.jsonl','timeline.json') else '案件与索引记录'
                paths.append((p,Path(group)/p.name))
        manifest=case/'versions/manifest.json'
        if manifest.is_file():paths.append((manifest,Path('签名快照')/'manifest.json'))
        rows=[];copied=0;retained_edits=[];total=sum(p.stat().st_size for p,_ in paths);done=0
        for source,relative in paths:
            check_cancelled();dest=root/relative;dest.parent.mkdir(parents=True,exist_ok=True);key=relative.as_posix();entry=old.get(key,{})
            try:
                if not dest.resolve().is_relative_to(root):raise ValueError('成果目标越出当前案件目录')
                stat=source.stat();dst=dest.stat() if dest.exists() else None
                unchanged=not force and entry.get('source_size')==stat.st_size and entry.get('source_mtime_ns')==stat.st_mtime_ns and dst and entry.get('published_mtime_ns')==dst.st_mtime_ns and entry.get('size')==dst.st_size
                if unchanged:rows.append(entry)
                else:
                    sha=digest(source)
                    published_sha=digest(dest) if dst else ''
                    if not dst or dst.st_size!=stat.st_size or published_sha!=sha:
                        # 归集不能抹掉用户对成果副本的编辑，先保留修改版本再更新归集副本。
                        if dst and published_sha!=entry.get('sha256'):
                            retained=root/'保留修改副本'/uuid.uuid4().hex[:8]/relative;retained.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(dest,retained);retained_edits.append(str(retained.relative_to(root)))
                        temp=dest.with_name('.'+dest.name+'.'+uuid.uuid4().hex+'.tmp')
                        try:
                            shutil.copyfile(source,temp)
                            if digest(temp)!=sha:raise ValueError('文件在归集期间变化，请稍后更新成果目录')
                            temp.replace(dest);copied+=1
                        finally:temp.unlink(missing_ok=True)
                    rows.append(dict(relative_path=key,source=str(source),size=stat.st_size,sha256=sha,source_size=stat.st_size,source_mtime_ns=stat.st_mtime_ns,published_mtime_ns=dest.stat().st_mtime_ns,collected_at=now()))
                done+=stat.st_size;report('整理案件成果',done,total or 1,'bytes',detail='归集报告、副本与插件结果：'+key)
            except OSError as exc:errors.append(dict(file=str(relative),reason=str(exc)[:300]))
            except ValueError as exc:errors.append(dict(file=str(relative),reason=str(exc)))
        # 保留历史归集副本和用户在成果目录另存的报告，并纳入可点击目录。
        listed={r['relative_path'] for r in rows}
        for p in root.rglob('*'):
            if not p.is_file() or p.name in ('成果清单.json','成果目录.html') or p.suffix in ('.tmp','.lock') or not p.resolve().is_relative_to(root):continue
            key=p.relative_to(root).as_posix()
            if key in listed:continue
            stat=p.stat();previous=old.get(key,{})
            rows.append(dict(relative_path=key,source=previous.get('source','成果目录内另存文件'),origin='published_only',size=stat.st_size,sha256=digest(p),published_mtime_ns=stat.st_mtime_ns,collected_at=now()))
        info=dict(schema=1,case_id=cid,updated=now(),items=rows,errors=errors,note='归集副本供查看和交付；原始工作记录保留用于复核。清单摘要对应各文件最近归集时间；自动增量整理不作为完整性校验。')
        temp=ledger.with_suffix('.tmp');temp.write_text(json.dumps(info,ensure_ascii=False,indent=2),encoding='utf8');temp.replace(ledger)
        title='案件成果目录';parts=['<!doctype html><meta charset="utf-8"><title>'+title+'</title><style>body{font:15px "Microsoft YaHei",sans-serif;max-width:1150px;margin:35px auto;color:#243d52;background:#f6f9fc}main{background:white;padding:28px;border-radius:12px}h1{color:#146c94}table{width:100%;border-collapse:collapse}td,th{padding:10px;border-bottom:1px solid #dce6ef;text-align:left}a{color:#147fa8}small{color:#63788b}</style><main><h1>'+title+'</h1><p>报告、导出副本、插件结果、审计与时间线统一汇集在本文件夹。原始镜像保留原位置，内部工作记录保留用于复核。</p><p>文件数：'+str(len(rows))+'；更新时间：'+html.escape(info['updated'])+'</p>']
        if errors:parts.append('<p>有 '+str(len(errors))+' 项未能归集，请在软件中点击“打开案件成果”重新整理。</p>')
        parts.append('<table><tr><th>成果文件（点击打开）</th><th>大小</th><th>归集时间</th></tr>')
        for row in sorted(rows,key=lambda r:r['relative_path']):parts.append('<tr><td><a href="'+quote(row['relative_path'])+'">'+html.escape(row['relative_path'])+'</a></td><td>'+str(row['size'])+' 字节</td><td>'+html.escape(row['collected_at'])+'</td></tr>')
        parts.append('</table><p><small>SHA-256及来源详见成果清单.json。不要把个人密钥或软件配置放入此目录。</small></p></main>')
        index=root/'成果目录.html';temporary=index.with_suffix('.tmp');temporary.write_text(''.join(parts),encoding='utf8');temporary.replace(index)
        return dict(directory=str(root),index_path=str(index),manifest_path=str(ledger),files=len(rows),bytes=sum(x['size'] for x in rows),copied=copied,retained_edits=retained_edits,errors=errors,updated=info['updated'])
