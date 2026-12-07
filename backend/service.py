from image_formats import read_path
"""共享业务层。所有入口均须传入操作人；原始证据保持在案件库外。"""
import json, os, sqlite3, time, uuid, hashlib, subprocess, threading
from pathlib import Path
from contextlib import contextmanager
from legacy_core import Case, TSK, canonical, now

class Service:
    def __init__(self, root, tsk_folder=None):
        self.root = Path(root).resolve(); self.root.mkdir(parents=True, exist_ok=True)
        self.tsk = TSK(tsk_folder); self.lock = threading.RLock()
        with self.db() as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS cases(id TEXT PRIMARY KEY, owner TEXT, hypothesis TEXT);
            CREATE TABLE IF NOT EXISTS grants(case_id TEXT, user TEXT, PRIMARY KEY(case_id,user));
            CREATE TABLE IF NOT EXISTS files(case_id TEXT, inode TEXT, path TEXT, body TEXT, PRIMARY KEY(case_id,inode,path));
            CREATE INDEX IF NOT EXISTS file_case ON files(case_id,path);
            CREATE TABLE IF NOT EXISTS index_health(case_id TEXT PRIMARY KEY, needs_reindex INTEGER, indexed_at TEXT);
            CREATE TABLE IF NOT EXISTS index_records(case_id TEXT,seq INTEGER,kind TEXT,inode TEXT,path TEXT,body TEXT,raw BLOB,raw_sha256 TEXT,PRIMARY KEY(case_id,seq));
            CREATE INDEX IF NOT EXISTS record_kind ON index_records(case_id,kind,seq);
            CREATE TABLE IF NOT EXISTS index_publications(case_id TEXT PRIMARY KEY,stats TEXT);
            CREATE TRIGGER IF NOT EXISTS files_health_insert AFTER INSERT ON files
              WHEN instr(NEW.path, '�')>0 BEGIN UPDATE index_health SET needs_reindex=1 WHERE case_id=NEW.case_id; END;
            CREATE TRIGGER IF NOT EXISTS files_health_delete AFTER DELETE ON files
              BEGIN DELETE FROM index_health WHERE case_id=OLD.case_id; END;
            CREATE TRIGGER IF NOT EXISTS files_health_update AFTER UPDATE ON files
              BEGIN DELETE FROM index_health WHERE case_id=OLD.case_id OR case_id=NEW.case_id; END;
            CREATE TABLE IF NOT EXISTS clues(id TEXT PRIMARY KEY,case_id TEXT,kind TEXT,value TEXT,source TEXT,locator TEXT,method TEXT);
            CREATE INDEX IF NOT EXISTS clue_match ON clues(kind,value);
            CREATE TABLE IF NOT EXISTS links(id TEXT PRIMARY KEY,left_id TEXT,right_id TEXT,actor TEXT,reason TEXT,created TEXT);
            CREATE TABLE IF NOT EXISTS metrics(operation TEXT,seconds REAL,created TEXT);
            ''')
    @contextmanager
    def db(self):
        db=sqlite3.connect(self.root/'index.sqlite', timeout=30)
        db.row_factory=sqlite3.Row; db.execute('PRAGMA journal_mode=WAL')
        try:
            yield db; db.commit()
        except Exception:
            db.rollback(); raise
        finally: db.close()
    def case_lock(self,cid):
        from case_locks import case_lock
        return case_lock(self.root/cid)
    @contextmanager
    def io_slot(self,operation):
        if operation not in ('load','load_index','index','verify','export','export_batch','review','report'):
            yield;return
        from filelock import FileLock,Timeout
        from legacy_core import check_cancelled
        from task_feedback import report
        gate=FileLock(str(self.root.parent/'.heavy-io.lock'))
        while True:
            check_cancelled()
            try:gate.acquire(timeout=.2);break
            except Timeout:report('等待磁盘任务槽位',detail='同一数据目录的全盘扫描按队列执行；索引查询可继续')
        try:yield
        finally:gate.release()
    def access(self, cid, actor):
        with self.db() as db:
            r=db.execute('SELECT * FROM cases WHERE id=? AND (owner=? OR EXISTS(SELECT 1 FROM grants WHERE case_id=cases.id AND user=?))',(cid,actor,actor)).fetchone()
        if not r: raise PermissionError('案件不存在或无权访问')
        return dict(r)
    def case(self,cid,actor):
        info=self.access(cid,actor)
        case=Case(self.root/cid,self.tsk)
        # 原创建者与本次操作主体分别保存，协作操作不能误记成案件所有者。
        case.meta.setdefault('created_by',info['owner']);case.meta['operator']=actor
        return case
    def create(self,number,actor,target,hypothesis=''):
        with self.lock:
            c=Case.create(self.root,number,actor,target,self.tsk)
            with self.db() as db: db.execute('INSERT INTO cases VALUES(?,?,?)',(c.path.name,actor,hypothesis))
            return c.path.name
    def list_cases(self,actor):
        with self.db() as db:
            return [dict(r) for r in db.execute('SELECT * FROM cases WHERE owner=? OR EXISTS(SELECT 1 FROM grants WHERE case_id=cases.id AND user=?)',(actor,actor))]
    def share(self,cid,actor,user):
        with self.case_lock(cid):
            if self.access(cid,actor)['owner']!=actor: raise PermissionError('仅案件所有者可授权')
            c=self.case(cid,actor); c.audit('授权协作',user,'由所有者授权访问')
            with self.db() as db: db.execute('INSERT OR IGNORE INTO grants VALUES(?,?)',(cid,user))
    def operate(self,cid,actor,operation,**args):
        # 同案写入串行化，防止 GUI、MCP 并发破坏 JSON 与哈希链。
        self.access(cid,actor)
        from verification_scope import verification_scope
        with self.case_lock(cid),self.io_slot(operation),verification_scope(enabled=operation=='load_index') as verified:
            c=self.case(cid,actor); c.meta['operator']=actor
            started=time.perf_counter()
            if operation=='load_index':
                from index_engine import build_index
                c.load(args['image'],args.get('offset',0))
                result={'evidence':c.meta['evidence'],'index':build_index(self,c,continuous=True)}
            elif operation=='load':
                c.load(args['image'],args.get('offset',0));result=c.meta['evidence']
            elif operation=='index':
                from index_engine import build_index
                result=build_index(self,c)
            elif operation=='verify':
                # 显式复核永远完整重算，即使受信插件在另一个保护区间内嵌套调用。
                from verification_scope import fresh_verification
                with fresh_verification():result=c.verify()
            elif operation=='review': result=c.review_case()
            elif operation=='export': result=c.export(args['inode'])
            elif operation=='export_batch':
                # 批次前后完整校验；副本逐份登记。中途失败不登记成功，并保留异常产物供检查。
                inodes=args['inodes']
                if not isinstance(inodes,list) or not 1<=len(inodes)<=1000:raise ValueError('每批须包含1至1000个文件')
                wanted=set(map(str,inodes));paths=args.get('paths') or {}
                if not isinstance(paths,dict):raise ValueError('来源路径映射无效')
                with self.db() as db:
                    candidates=db.execute('SELECT body FROM files WHERE case_id=? AND inode IN ('+','.join('?' for _ in wanted)+') ORDER BY path',(cid,*wanted))
                    selected={}
                    for record in candidates:
                        r=json.loads(record[0]);inode=r['inode']
                        from index_engine import is_filename_record
                        if inode not in selected and r['mode'].startswith('r/') and not is_filename_record(r) and (inode not in paths or r['path']==paths[inode]):selected[inode]=r
                rows=list(selected.values())
                if {r['inode'] for r in rows}!=wanted:raise ValueError('选择中含有不在清单内的文件、目录或内部记录。请刷新列表并选择普通文件；目录应进入浏览，不能按文件导出。')
                c.verify();e=c.meta['evidence'];entries=[]
                try:
                    for row in rows:
                        import re
                        from legacy_core import sha256
                        name=re.sub(r'[^\w.\-]','_',Path(row['path']).name)[:100]
                        out=c.path/'exports'/f'{uuid.uuid4().hex[:8]}_{name}'
                        with out.open('xb') as f:c.tsk.run('icat',['-i','raw','-o',e['offset'],read_path(e),row['inode']],f)
                        if out.stat().st_size!=row['size']:raise ValueError('副本大小异常')
                        entries.append(dict(inode=row['inode'],source=row['path'],copy=str(out),size=out.stat().st_size,sha256=sha256(out),time=now()))
                    c.verify();c.meta['exports'].extend(entries);c.persist()
                    c.audit('批量导出',cid,canonical(entries));result={'exports':entries,'integrity':'本批次前后完整SHA-256验证通过，未对每个文件重复扫描整份镜像'}
                except Exception as error:
                    c.audit('批量导出失败',cid,str(error));raise
            elif operation=='timeline':
                limit=int(args.get('limit',1000))
                if not 1<=limit<=10000:raise ValueError('时间线预览上限须为1至10000')
                result=c.timeline(limit=limit)
            elif operation=='audit': result=c.audit_rows()
            elif operation=='search_text': result=c.search_text(args['keyword'])
            else: raise ValueError('未知业务操作')
            elapsed=time.perf_counter()-started
            with self.db() as db: db.execute('INSERT INTO metrics VALUES(?,?,?)',(operation,elapsed,now()))
            response={'result':result,'seconds':elapsed}
            if verified is not None:response['verification_scope']=verified.summary()
            if operation=='timeline':response['timeline_info']=c.last_timeline_info
            return response
    def files(self,cid,actor,query='',page=1,limit=50,suffix=''):
        self.access(cid,actor)
        if page<1 or not 1<=limit<=200: raise ValueError('分页范围错误')
        # 已登记索引查询不声称重新验证镜像；完整复核由独立接口执行。
        with self.db() as db:
            # 空筛选走(case_id,path)索引，避免无意义地对每个路径执行lower/instr。
            where='case_id=?';params=[cid]
            if query:where+=' AND instr(lower(path),lower(?))>0';params.append(query)
            if suffix:where+=' AND substr(lower(path),-length(?))=lower(?)';params.extend([suffix,suffix])
            rows=db.execute('SELECT body FROM files WHERE '+where+' ORDER BY path LIMIT ? OFFSET ?',(*params,limit,(page-1)*limit))
            items=[json.loads(r[0]) for r in rows]
            health=db.execute('SELECT needs_reindex FROM index_health WHERE case_id=?',(cid,)).fetchone()
            if health is None:
                broken=bool(db.execute('SELECT 1 FROM files WHERE case_id=? AND instr(path,?)>0 LIMIT 1',(cid,'\ufffd')).fetchone())
                db.execute('INSERT OR REPLACE INTO index_health VALUES(?,?,?)',(cid,int(broken),now()))
            else:broken=bool(health[0])
            if not broken and not db.execute('SELECT 1 FROM index_publications WHERE case_id=?',(cid,)).fetchone():
                legacy_metadata=db.execute("SELECT 1 FROM files WHERE case_id=? AND inode LIKE '%-48-%' AND path LIKE '%($FILE_NAME)' LIMIT 1",(cid,)).fetchone()
                if legacy_metadata:broken=True;db.execute('UPDATE index_health SET needs_reindex=1 WHERE case_id=?',(cid,))
            return {'items':items,'needs_reindex':broken,'integrity':'索引查询，本次未重算原镜像 SHA-256'}
    def index_stats(self,cid,actor):
        self.access(cid,actor)
        with self.db() as db:
            r=db.execute('SELECT stats FROM index_publications WHERE case_id=?',(cid,)).fetchone()
            return json.loads(r[0]) if r else {}
    def records(self,cid,actor,after=0,limit=100,variants=False):
        self.access(cid,actor)
        if after<0 or not 1<=limit<=200:raise ValueError('分页范围错误')
        where="case_id=? AND kind='ntfs_filename' AND seq>?";params=[cid,after]
        if variants:
            where+=" AND (inode,path) IN (SELECT inode,path FROM index_records WHERE case_id=? AND kind='ntfs_filename' GROUP BY inode,path HAVING count(*)>1)";params.append(cid)
        with self.db() as db:
            rows=db.execute('SELECT seq,body,raw_sha256 FROM index_records WHERE '+where+' ORDER BY seq LIMIT ?',(*params,limit)).fetchall()
        items=[dict(json.loads(r['body']),raw_sha256=r['raw_sha256']) for r in rows]
        return dict(items=items,next_after=rows[-1]['seq'] if len(rows)==limit else None,stats=self.index_stats(cid,actor),note='NTFS文件名属性记录，非普通文件正文；同组变体全部保留。')
    def record(self,cid,actor,seq):
        import base64
        self.access(cid,actor)
        with self.db() as db:r=db.execute('SELECT body,raw,raw_sha256 FROM index_records WHERE case_id=? AND seq=?',(cid,seq)).fetchone()
        if r is None:raise ValueError('记录不存在')
        if hashlib.sha256(r['raw']).hexdigest()!=r['raw_sha256']:raise ValueError('原始记录摘要不一致，拒绝展示为已验证原文')
        from index_engine import parse_row
        body=json.loads(r['body']);expected,_=parse_row(r['raw'],seq,self.index_stats(cid,actor).get('volume_offset',body.get('volume_offset',0)))
        if expected!=body:raise ValueError('记录解析字段与保存的原文不一致，请复核索引')
        return dict(record=body,raw_base64=base64.b64encode(r['raw']).decode(),raw_sha256=r['raw_sha256'])
    def clue(self,cid,actor,kind,value,source,locator,*,method='人工标注'):
        with self.case_lock(cid):
            c=self.case(cid,actor)
            # 人工线索也必须有文件来源和定位；禁止无来源地输入身份判断。
            if not value.strip() or not locator.strip(): raise ValueError('线索和定位不能为空')
            rows=c.files()
            if source not in {r['path'] for r in rows if r['mode'].startswith('r/')}: raise ValueError('来源不是本案件清单中的正常文件')
            if kind not in ('account','phone','email','domain','sha256'): raise ValueError('不支持的线索类型')
            ident=uuid.uuid4().hex; normalized=value.strip().casefold()
            with self.db() as db:
                existing=db.execute('SELECT id FROM clues WHERE case_id=? AND kind=? AND value=? AND source=? AND locator=? AND method=?',(cid,kind,normalized,source,locator,method)).fetchone()
                if existing:return existing['id']
            c.audit('登记线索',source,canonical(dict(id=ident,kind=kind,value=normalized,locator=locator,method=method)))
            with self.db() as db: db.execute('INSERT INTO clues VALUES(?,?,?,?,?,?,?)',(ident,cid,kind,normalized,source,locator,method))
            return ident
    def related(self,cid,actor):
        self.access(cid,actor)
        allowed={r['id'] for r in self.list_cases(actor)}
        with self.db() as db:
            rows=db.execute('''SELECT a.kind,a.value,a.id AS left_clue,a.source AS left_source,a.locator AS left_locator,
                b.case_id,b.id AS right_clue,b.source AS right_source,b.locator AS right_locator
                FROM clues a JOIN clues b ON a.kind=b.kind AND a.value=b.value
                WHERE a.case_id=? AND b.case_id!=?''',(cid,cid))
            return {'candidates':[dict(r) for r in rows if r['case_id'] in allowed], 'meaning':'精确线索重合，不代表同一人；需要人工审查'}
    def confirm_link(self,cid,other,actor,reason):
        with self.case_lock(cid):
            c=self.case(cid,actor); self.access(other,actor)
            if cid==other or not reason.strip(): raise ValueError('须指定另一案件和确认依据')
            ident=uuid.uuid4().hex
            c.audit('确认关联案件',other,reason)
            with self.db() as db: db.execute('INSERT INTO links VALUES(?,?,?,?,?,?)',(ident,cid,other,actor,reason,now()))
            return ident
    def revoke_link(self,cid,ident,actor,reason):
        with self.case_lock(cid):
            c=self.case(cid,actor)
            if not reason.strip():raise ValueError('须填写撤销依据')
            with self.db() as db:
                row=db.execute('SELECT * FROM links WHERE id=? AND left_id=?',(ident,cid)).fetchone()
                if not row:raise ValueError('关联不存在')
                self.access(row['right_id'],actor)
                c.audit('撤销关联',ident,reason)
                db.execute('DELETE FROM links WHERE id=?',(ident,))
            return {'revoked':ident,'reason':reason}
    def links(self,cid,actor):
        self.access(cid,actor);allowed={r['id'] for r in self.list_cases(actor)}
        with self.db() as db:
            return [dict(r) for r in db.execute('SELECT * FROM links WHERE left_id=? OR right_id=?',(cid,cid)) if r['left_id'] in allowed and r['right_id'] in allowed]
    def snapshot(self,cid,actor):
        """兼容旧入口。签名实现由独立 Git 插件运行时维护。"""
        from git_runtime import signed_snapshot
        return signed_snapshot(self,cid,actor)
    def report(self,cid,actor,use_model=False,consent=False,model_settings=None):
        from verification_scope import verification_scope
        with self.case_lock(cid),self.io_slot('report'),verification_scope():
            c=self.case(cid,actor); review=c.review_case(); info=self.access(cid,actor)
            with self.db() as db: clues=[dict(r) for r in db.execute('SELECT * FROM clues WHERE case_id=? ORDER BY id',(cid,))]
            # 确定性草稿：事实与假设分开；不使用无来源的叙事填补证据空白。
            lines=['# 案情经过与证据分析报告','', '## 用户初步判断',info['hypothesis'] or '用户未提供初步判断','',
                '## 完整性检查', '通过' if review['valid'] else '未通过，当前材料不能作为已通过交付复核的版本','',
                '## 有来源的线索']
            for r in clues: lines.append(f"- 〔{r['id']}〕{r['kind']}：{r['value']}；来源 {r['source']}；位置 {r['locator']}；方法 {r['method']}")
            lines+=['','## 分析边界','线索重合不等于身份相同。本报告为规则模板草稿，未经大语言模型处理，需人工审定。']
            provenance=None
            if use_model:
                if not review['valid']: raise ValueError('复核未通过，拒绝生成模型分析草稿')
                if not clues: raise ValueError('请先登记有来源的线索')
                from enrichment import narrative_from_model
                evidence=[dict(id=r['id'],text=f"{r['kind']}={r['value']}",source=r['source'],locator=r['locator'],method=r['method']) for r in clues]
                if model_settings is None: provenance=narrative_from_model(evidence,info['hypothesis'],consent=consent)
                else:
                    from ai_runtime import narrative
                    provenance=narrative(evidence,info['hypothesis'],model_settings,consent)
                lines[-1]='本报告包含模型组织的草稿，引用存在性经过程序检查，事实支持程度须人工核对。线索重合不等于身份相同。'
                lines+=['','## 模型辅助分析']
                for claim in provenance['draft']['claims']:
                    lines.append(f"- [{claim['category']}] {claim['text']} 〔{'，'.join(claim['evidence_ids'])}〕")
            # 教师要求的基础字段保持完整：镜像摘要、文件/审计摘要、校验结论与确认栏。
            if review['valid']:
                baseline=c.report().read_text(encoding='utf-8')
                lines+=['','## 取证基础记录',baseline]
            else:
                lines+=['','## 原始证据登记',canonical(c.meta['evidence']),'','## 取证人员确认','签名：________________ 日期：________________']
            out=c.path/'reports'/f'narrative_{uuid.uuid4().hex[:8]}.md'
            from plugin_reporting import save_snapshot,markdown
            plugin_data,plugin_path=save_snapshot(c,out)
            lines+=['',markdown(plugin_data)]
            out.write_text('\n'.join(lines),encoding='utf-8')
            if provenance: (out.with_suffix('.json')).write_text(json.dumps(provenance,ensure_ascii=False,indent=2),encoding='utf-8')
            c.audit('生成叙事草稿',out.name,'模型辅助，未签发' if use_model else '模板生成，未签发')
            return {'path':str(out),'text':out.read_text(encoding='utf-8'),'review_valid':review['valid'],'llm_used':bool(provenance),'references':clues,'plugin_snapshot_path':str(plugin_path)}
    def extract_clues(self,cid,actor):
        """从正常 UTF-8 TXT/CSV 提取可定位线索，严格限制读取大小。"""
        import re
        with self.case_lock(cid):
            c=self.case(cid,actor);c.verify(); e=c.meta['evidence']; found=[];skipped=[]
            patterns={'email':r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}',
                'phone':r'(?<!\d)1[3-9]\d{9}(?!\d)',
                'account':r'(?:收款账号|账号|account)\s*[:：=]\s*([A-Za-z0-9_-]{4,64})'}
            for row in c.files():
                if not row['mode'].startswith('r/') or Path(row['path']).suffix.lower() not in ('.txt','.csv'):continue
                if row['size']>4*1024*1024:skipped.append(row['path']);continue
                try:
                    text=c.tsk.run('icat',['-i','raw','-o',e['offset'],read_path(e),row['inode']],capture_bytes=True).decode('utf-8')
                except UnicodeDecodeError:skipped.append(row['path']);continue
                for line_no,line in enumerate(text.splitlines(),1):
                    for kind,pattern in patterns.items():
                        for hit in re.finditer(pattern,line,re.I):
                            value=hit.group(1) if kind=='account' else hit.group()
                            ident=self.clue(cid,actor,kind,value,row['path'],f'第{line_no}行',method='规则提取，需人工核实')
                            found.append(dict(id=ident,kind=kind,value=value,source=row['path'],locator=f'第{line_no}行'))
            c.verify();c.audit('自动线索提取',cid,f'{len(found)} 条；跳过 {len(skipped)} 文件')
            return {'items':found,'skipped':skipped,'meaning':'规则命中，不能证明账号归属或犯罪身份'}
