from image_formats import read_path
"""课程取证原型。AI 辅助实现，实际贡献在 docs/贡献记录.md 中登记。"""
import hashlib, json, os, re, shutil, subprocess, uuid, threading,time
from pathlib import Path
from datetime import datetime, timezone
from contextlib import contextmanager

def now(): return datetime.now(timezone.utc).isoformat()
def canonical(x): return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'))
TASK_CONTEXT=threading.local()
@contextmanager
def hash_phase(label):
    previous=getattr(TASK_CONTEXT,'hash_label',None);TASK_CONTEXT.hash_label=label
    try:yield
    finally:TASK_CONTEXT.hash_label=previous
def check_cancelled():
    event=getattr(TASK_CONTEXT,'cancel',None)
    if event is not None and event.is_set():raise RuntimeError('任务已在安全检查点取消')
def sha256(path):
    """只读计算文件内容摘要，固定缓冲区避免大镜像整体进入内存。"""
    # 固定双缓冲，读盘与OpenSSL计算重叠；小文件避免创建预读线程。
    from task_feedback import report
    from stream_hash import sha256_file
    label=getattr(TASK_CONTEXT,'hash_label',None) or '计算文件 SHA-256'
    name=Path(path).name
    return sha256_file(path,lambda done,total:report(label,done,total,'bytes',name),check_cancelled)
def inspect_digest(path, expected):
    """在同一次读取中区分文件缺失、读取错误和内容改变。"""
    try:
        current = sha256(path)
    except FileNotFoundError:
        return dict(valid=False, status='missing', reason='文件缺失', expected=expected, current=None)
    except OSError as error:
        return dict(valid=False, status='unreadable', reason=f'文件无法读取：{error}',
                    expected=expected, current=None)
    valid = current == expected
    return dict(valid=valid, status='match' if valid else 'mismatch',
                reason='SHA-256 一致' if valid else 'SHA-256 不一致', expected=expected, current=current)

def review_diagnosis(item):
    """只解释可能原因，已证实的结果仍由摘要或日志检查决定。"""
    status = item['status']
    if item['name'] == '审计链':
        explanations = {
            'sequence': (
                ('中间的记录可能被删除、插入或重排。', '部分日志也可能从其他副本恢复，造成序号跳跃。'),
                '保留现有日志，核对异常行及相邻行的序号，并与之前保存的日志副本比较。'),
            'previous': (
                ('本条保存的前序摘要与上一条的摘要不一致。', '可能是上一条被替换、附近记录被删减或重排，或从不同副本拼接了日志。'),
                '保留现有日志，核对本条及上一条的摘要，再与之前保存的日志副本比较。'),
            'digest': (
                ('该行的时间、对象、结果等字段可能被编辑，或者记录字节在保存或传输中发生变化。', '本次结果只能定位出现摘要差异的记录。'),
                '保留现有日志，核查该行的字段及其备份，并对照对应操作的原始记录。'),
            'format': (
                ('该行的 JSON 或必需字段不完整，可能与写入中断、手动编辑或文本格式转换有关。',),
                '保留原日志，检查报告所列行号的原始内容，并与备份比较。'),
            'missing': (
                ('日志可能被移动、重命名或删除，或者迁移时未复制 audit.jsonl。',),
                '核对案件目录和备份中是否存在 audit.jsonl，保留现状和找到的副本。'),
            'unreadable': (
                ('可能是读取权限不足、文件被独占、存储读取错误，或日志未能按 UTF-8 解码。',),
                '查看检查结果中的系统错误，核对权限、存储连接及日志编码。'),
            'empty': (
                ('日志可能被清空、被替换为空文件，或案件迁移时复制了空日志。',),
                '核对案件目录和之前保存的日志副本，确认是否缺失案件创建及后续记录。'),
        }
        return explanations[status]
    if status == 'mismatch':
        if item['name'] == '原镜像':
            return (
                ('镜像加载后可能被编辑，或登记路径上的文件被同名文件替换。',
                 '复制或传输过程中的内容变化也会造成当前文件与固定时不一致。'),
                '保留当前镜像，核对设备、采集摘要和传输记录。使用有独立校验依据的镜像副本重新核对。')
        return (
            ('副本可能被编辑后保存，或者同一路径上的文件被同名文件覆盖。',
             '保存或传输过程中的内容变化，也可能导致摘要差异。'),
            '先保留异常副本，检查编辑或传输记录。原镜像校验通过后，可另导出一份并与原登记摘要比较。')
    if status == 'missing':
        if item['name'] == '原镜像':
            return (
                ('镜像可能被移动、重命名或删除。', '外接设备未连接、盘符发生变化，也会使登记路径失效。'),
                '核对设备连接、盘符和登记路径，找到镜像后与加载时的摘要核对。')
        return (
            ('副本可能被移动、重命名或删除。', '案件目录迁移后，原登记位置可能已经失效。'),
            '检查登记位置、当前案件的 exports 目录和备份，找到文件后与原登记摘要核对。')
    if status == 'invalid_path':
        return (
            ('登记路径可能指向案件目录之外，或其链接目标发生了变化。',),
            '核对登记路径和案件 exports 目录，检查路径链接及案件迁移记录。')
    return (
        ('当前账户可能没有读取权限，文件也可能被其他程序独占。',
         '存储设备的连接异常或读取错误也可能导致失败。'),
        '查看检查结果中的系统错误，核对权限、设备连接及文件占用情况。')


class AuditIntegrityError(ValueError):
    def __init__(self, result):
        self.result = result
        where = f"第 {result['line']} 行：" if result['line'] else ''
        super().__init__(f"审计链损坏，拒绝打开案件（{where}{result['reason']}）")


def save(path,data):
    tmp=path.with_suffix('.tmp'); tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8'); os.replace(tmp,path)
def within(a,b): return a==b or b in a.parents

class TSK:
    def __init__(self,folder=None):
        root=Path(__file__).resolve().parents[1]
        candidates=list((root/'vendor').rglob('fls.exe')) if (root/'vendor').exists() else []
        self.folder=Path(folder) if folder else (candidates[0].parent if candidates else None)
    def executable(self,name):
        p=self.folder/(name+'.exe') if self.folder else shutil.which(name)
        if not p or not Path(p).exists(): raise RuntimeError('未找到 Sleuth Kit，请运行 tools/setup_tsk.ps1')
        return str(p)
    def run(self,name,args,output=None,*,capture_bytes=False):
        # 参数数组与 shell=False 防止路径被解释成命令；只允许固定的只读 TSK 工具。
        if name not in ('mmls','fsstat','fls','icat'): raise ValueError('工具不在白名单')
        from tool_text import decode
        from task_feedback import report
        report({'mmls':'识别磁盘分区','fsstat':'读取文件系统信息','fls':'读取目录和文件','icat':'读取证据文件'}[name])
        p=subprocess.run([self.executable(name),*map(str,args)],stdout=output or subprocess.PIPE,stderr=subprocess.PIPE,timeout=180,shell=False,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if p.returncode: raise RuntimeError('底层读取工具未成功，请核对镜像完整性、分区或加密状态。技术详情：'+decode(p.stderr)[:2000])
        if capture_bytes:
            return p.stdout
        return '' if output else decode(p.stdout)

class Case:
    def __init__(self,path,tsk=None):
        from case_locks import case_lock
        self.path=Path(path).resolve();self.tsk=tsk or TSK()
        with case_lock(self.path):
            self.meta=json.loads((self.path/'case.json').read_text(encoding='utf-8'));status=self.audit_status()
        if not status['valid']:
            raise AuditIntegrityError(dict(name='审计链', path=str(self.path / 'audit.jsonl'), **status))
    @classmethod
    def create(cls,root,number,operator,target,tsk=None):
        """建立独立案件目录；编号只作元数据，不参与目录路径拼接。"""
        if not number.strip() or not operator.strip(): raise ValueError('案件编号和操作人不能为空')
        # 随机目录隔离案件；用户输入仅作为元数据，避免编号带来的目录穿越。
        p=Path(root).resolve()/uuid.uuid4().hex; p.mkdir(parents=True)
        for d in ('exports','reports'): (p/d).mkdir()
        save(p/'case.json',dict(number=number,operator=operator,target=target,created=now(),evidence=None,exports=[]))
        (p/'audit.jsonl').touch()
        c=cls(p,tsk)
        # 审计埋点：目录和元数据创建成功后，记录案件创建人、时间及案件编号。
        c.audit('案件创建',number,'成功')
        return c
    def audit_rows(self): return [json.loads(s) for s in (self.path/'audit.jsonl').read_text(encoding='utf-8').splitlines()]
    def audit_status(self):
        from case_locks import case_lock
        with case_lock(self.path):return self._audit_status_unlocked()
    def _audit_status_unlocked(self):
        """从起始摘要验证审计链，给出首个失败记录的行号及原因。"""
        prev = '0' * 64
        count = 0
        try:
            with (self.path / 'audit.jsonl').open('r', encoding='utf-8') as log:
                for count, line in enumerate(log, 1):
                    try:
                        row = json.loads(line)
                        digest = row.pop('hash')
                        if row['seq'] != count:
                            return dict(valid=False, line=count, status='sequence', reason='记录序号不连续')
                        if row['prev'] != prev:
                            return dict(valid=False, line=count, status='previous', reason='前序摘要不匹配')
                        if hashlib.sha256(canonical(row).encode()).hexdigest() != digest:
                            return dict(valid=False, line=count, status='digest', reason='记录摘要不匹配')
                        prev = digest
                    except (ValueError, KeyError, TypeError, AttributeError):
                        return dict(valid=False, line=count, status='format', reason='记录格式错误')
        except FileNotFoundError:
            return dict(valid=False, line=None, status='missing', reason='审计日志文件缺失')
        except (OSError, UnicodeError) as error:
            return dict(valid=False, line=None, status='unreadable', reason=f'无法读取审计日志：{error}')
        return dict(valid=True, line=None, reason='链内一致', records=count)

    def audit_valid(self):
        return self.audit_status()['valid']

    def audit(self,action,obj,result):
        from case_locks import case_lock
        with case_lock(self.path):return self._audit_unlocked(action,obj,result)
    def _audit_unlocked(self,action,obj,result):
        """统一审计入口：调用者提供操作、对象与结果，本方法补齐主体和 UTC 时间。"""
        if not self.audit_valid(): raise ValueError('审计链异常')
        rows=self.audit_rows(); row=dict(seq=len(rows)+1,time=now(),operator=self.meta['operator'],action=action,object=str(obj),result=str(result),prev=rows[-1]['hash'] if rows else '0'*64)
        row['hash']=hashlib.sha256(canonical(row).encode()).hexdigest()
        # 仅追加且 fsync；程序不提供修改删除接口。哈希链可检出中间改写，不能抵御整体重写或尾截断。
        with (self.path/'audit.jsonl').open('a',encoding='utf-8') as f: f.write(canonical(row)+'\n'); f.flush(); os.fsync(f.fileno())
    def persist(self):
        from case_locks import case_lock
        with case_lock(self.path):save(self.path/'case.json',self.meta)
    def load(self,image,offset=0):
        """校验源与案件库隔离，固定 SHA-256，再用只读 TSK 工具解析镜像。"""
        image=Path(image).resolve()
        try:
            if self.meta['evidence']: raise ValueError('每个案件固定一个镜像，请另建案件加载其他证据')
            if not image.is_file(): raise ValueError('请选择存在的镜像普通文件')
            # 证据禁止位于案件库根目录之内。输出均固定在案件目录，原始镜像绝不作为写入目标。
            if within(image,self.path.parent): raise ValueError('原始镜像必须位于案件库以外')
            offset=int(offset)
            if offset<0: raise ValueError('分区起始扇区无效')
            # 在解析之前流式计算基准摘要；后续复核只比较它，不自动覆盖它。
            from image_formats import prepare
            before=image.stat();adapted=prepare(image,self.path,self.tsk);digest=adapted['sources'][0]['sha256'];parsed=adapted['read_path']
            if offset*512>=Path(parsed).stat().st_size:raise ValueError('分区起始扇区超出解析数据范围')
            try: partitions=self.tsk.run('mmls',['-i','raw',parsed])
            except RuntimeError as e: partitions='未识别分区表（可能为裸文件系统）；TSK 信息：'+str(e)
            from partitions import parse_partitions,probe
            partition_options=[]
            if offset==0 and parse_partitions(partitions,Path(parsed).stat().st_size):
                partition_info=probe(parsed,self.tsk);partition_options=partition_info['items']
                if partition_info['recommended_offset'] is None:raise ValueError('未发现可读数据分区；加密分区须先解锁，未完成取证')
                offset=partition_info['recommended_offset'];fs=next(r['fsstat'] for r in partition_options if r['offset']==offset)
            else:fs=self.tsk.run('fsstat',['-i','raw','-o',offset,parsed])
            after=image.stat()
            if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns): raise ValueError('加载期间镜像发生变化')
            from image_formats import checks
            candidate=dict(path=str(image),sha256=digest,size=after.st_size,logical_size=Path(parsed).stat().st_size,offset=offset,loaded=now(),partitions=partitions,partition_options=partition_options,fsstat=fs,**adapted)
            with hash_phase('加载末次完整性复核'):
                if not all(r['valid'] for r in checks(candidate)):raise ValueError('解析期间原件或工作副本发生变化')
            self.meta['evidence']=candidate
            self.persist()
            # 审计埋点：分别记录镜像加载与基准摘要固定，便于查清摘要来源。
            self.audit('镜像加载',image,'只读解析成功')
            self.audit('SHA256固定',image,digest)
            if adapted.get('working'):self.audit('镜像适配',image,canonical(adapted))
            # 仅供同一个业务调用中的连续导入/索引消费，不持久化、不从HTTP参数接受。
            paths={r['path'] for r in candidate.get('sources',[])}|{candidate.get('read_path',candidate['path'])}
            self._load_boundary=dict(evidence=candidate,created=time.monotonic(),stats={p:(Path(p).stat().st_size,Path(p).stat().st_mtime_ns) for p in paths})
        except Exception as e:
            if not self.meta.get('evidence') and locals().get('adapted',{}).get('working'):
                work=Path(adapted['working']['path'])
                if work.is_relative_to(self.path/'working'):work.unlink(missing_ok=True)
            self.audit('镜像加载',image,'失败：'+str(e));raise
    def verify(self):
        """重新计算并与加载时的摘要比较；任何不一致均阻断后续派生操作。"""
        e=self.meta['evidence']
        if not e: raise ValueError('请先加载镜像')
        from image_formats import checks
        components=checks(e);checked=dict(components[0]);checked['valid']=all(r['valid'] for r in components)
        if not checked['valid']:checked['reason']='；'.join(r['name']+' '+r['path']+'：'+r['reason'] for r in components if not r['valid'])
        current = checked['current']
        # 给界面保留成功、摘要差异及读取失败的明细，基准值仍来自 case.json。
        self.last_verification = dict(baseline=e['sha256'], time=now(), **checked)
        self.audit('完整性校验', e['path'],
                   f"{checked['valid']} SHA256={current}；{checked['reason']}")
        if not checked['valid']:
            if checked['status'] == 'mismatch':
                raise ValueError('镜像哈希改变，停止取证')
            raise ValueError(f"原镜像{checked['reason']}。请检查登记路径和存储设备。")
        return current
    def browse(self,suffix=''):
        """证据复核通过后递归读取正常目录，保存完整清单后执行显示筛选。"""
        self.verify(); e=self.meta['evidence']
        try:
            body=self.tsk.run('fls',['-i','raw','-o',e['offset'],'-r','-u','-p','-m','/',read_path(e)]); rows=[]
            for line in body.splitlines():
                v=line.split('|')
                if len(v)!=11: raise ValueError('TSK bodyfile 字段数异常')
                # bodyfile 索引 6 为大小，7/8/9/10 为 A/M/C/创建时间；C 不等同创建时间。
                rows.append(dict(path=v[1],inode=v[2],mode=v[3],size=int(v[6]),atime=int(v[7]),mtime=int(v[8]),ctime=int(v[9]),crtime=int(v[10])))
            save(self.path/'files.json',rows)
            # 审计埋点：记录源镜像、解析条数及用户筛选条件；异常在 except 中记录。
            self.audit('文件浏览',e['path'],f'{len(rows)} 条；筛选={suffix}')
            return [r for r in rows if not suffix or r['path'].lower().endswith(suffix.lower())]
        except Exception as ex: self.audit('文件浏览',e['path'],'失败：'+str(ex)); raise
    def files(self):
        dbpath=self.path.parent/'index.sqlite'
        if dbpath.exists():
            import sqlite3
            from contextlib import closing
            with closing(sqlite3.connect(dbpath.resolve().as_uri()+'?mode=ro',uri=True)) as db:
                if db.execute("SELECT 1 FROM sqlite_master WHERE name='index_publications'").fetchone() and db.execute('SELECT 1 FROM index_publications WHERE case_id=?',(self.path.name,)).fetchone():
                    return [json.loads(row[0]) for row in db.execute('SELECT body FROM files WHERE case_id=? ORDER BY path',(self.path.name,))]
        p=self.path/'files.json'; return json.loads(p.read_text(encoding='utf-8')) if p.exists() else []
    def filename_records(self):
        """完整保留的NTFS文件名属性，与普通数据流目录分开读取。"""
        import sqlite3
        from contextlib import closing
        dbpath=self.path.parent/'index.sqlite'
        if not dbpath.exists():return
        with closing(sqlite3.connect(dbpath.resolve().as_uri()+'?mode=ro',uri=True)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='index_records'").fetchone():
                for row in db.execute("SELECT body FROM index_records WHERE case_id=? AND kind='ntfs_filename' ORDER BY seq",(self.path.name,)):yield json.loads(row[0])
    def search_text(self, keyword):
        """在已分配 UTF-8 文本中搜索字面关键词，保留可导出的来源地址。"""
        keyword = keyword.strip()
        if not keyword or len(keyword) > 128 or any(c in keyword for c in '\r\n'):
            raise ValueError('请输入 1–128 字符的单行关键词')
        pattern = re.compile(re.escape(keyword), re.IGNORECASE)
        try:
            # 未浏览时先建完整索引，搜索不受界面后缀筛选影响。
            if (self.path / 'files.json').exists():
                self.verify()
                rows = self.files()
            else:
                rows = self.browse()
            evidence = self.meta['evidence']
            hits, skipped = [], []
            searched = 0
            truncated = False
            for row in rows:
                if not row['mode'].startswith('r/') or Path(row['path']).suffix.lower() not in ('.txt', '.csv'):
                    continue
                if row['size'] > 4 * 1024 * 1024:
                    skipped.append(dict(path=row['path'], reason='超过单文件 4 MiB 限制'))
                    continue
                if not re.fullmatch(r'\d+(?:-\d+)*', row['inode']):
                    skipped.append(dict(path=row['path'], reason='无效 inode'))
                    continue
                try:
                    raw = self.tsk.run('icat', ['-i', 'raw', '-o', evidence['offset'],
                                                 read_path(evidence), row['inode']], capture_bytes=True)
                    if len(raw) != row['size']:
                        skipped.append(dict(path=row['path'], reason='读取字节数与清单不一致'))
                        continue
                    content = raw.decode('utf-8-sig')
                except UnicodeDecodeError:
                    skipped.append(dict(path=row['path'], reason='无法按 UTF-8 解码'))
                    continue
                except (OSError, RuntimeError, subprocess.TimeoutExpired):
                    skipped.append(dict(path=row['path'], reason='TSK 读取失败'))
                    continue
                searched += 1
                for number, line in enumerate(content.splitlines(), 1):
                    match = pattern.search(line)
                    if match is None:
                        continue
                    if len(hits) == 200:
                        truncated = True
                        break
                    left, right = max(0, match.start() - 40), min(len(line), match.end() + 40)
                    snippet = ('…' if left else '') + line[left:right] + ('…' if right < len(line) else '')
                    hits.append(dict(path=row['path'], inode=row['inode'], line=number, snippet=snippet))
                if truncated:
                    break
            # 搜索期间原件变化时丢弃结果，不返回来源已失效的命中。
            self.verify()
            result = dict(keyword=keyword, hits=hits, skipped=skipped, searched=searched, truncated=truncated)
            self.audit('文本关键词搜索', keyword,
                       canonical(dict(hits=len(hits), searched=searched, skipped=len(skipped), truncated=truncated)))
            return result
        except Exception as error:
            self.audit('文本关键词搜索', keyword, '失败：' + str(error))
            raise

    def export(self,inode):
        """仅导出清单内正常文件；固定输出目录，复核大小、原件及副本摘要。"""
        from index_engine import is_filename_record
        row=next((r for r in self.files() if r['inode']==inode and r['mode'].startswith('r/')),None)
        if not row: raise ValueError('只能导出已浏览的正常文件')
        if is_filename_record(row):raise ValueError('NTFS文件名属性不是文件正文；请重建索引后通过属性记录查看')
        self.verify();e=self.meta['evidence']
        if not re.fullmatch(r'\d+(?:-\d+)*',inode): raise ValueError('非法 inode')
        # 只取文件名并过滤路径字符，加随机前缀，禁止原始文件名改变输出目录。
        name=re.sub(r'[^\w.\-]','_',Path(row['path']).name)[:100]; out=self.path/'exports'/f'{uuid.uuid4().hex[:8]}_{name}'
        try:
            with out.open('xb') as f: self.tsk.run('icat',['-i','raw','-o',e['offset'],read_path(e),inode],f)
            if out.stat().st_size!=row['size']: raise ValueError('导出大小与元数据不一致')
            self.verify(); entry=dict(inode=inode,source=row['path'],copy=str(out),size=out.stat().st_size,sha256=sha256(out),time=now())
            self.meta['exports'].append(entry); self.persist()
            # 审计埋点：成功导出绑定 inode、源路径、副本位置、大小和 SHA-256。
            self.audit('文件导出',row['path'],canonical(entry))
            return out
        except Exception as ex:
            if out.exists(): out.unlink()
            self.audit('文件导出',inode,'失败：'+str(ex)); raise
    def export_statuses(self):
        """逐个检查登记的副本，保留基准、重算值和失败原因。"""
        output_root = (self.path / 'exports').resolve()
        results = []
        for entry in self.meta['exports']:
            path = Path(entry['copy'])
            try:
                resolved = path.resolve()
                inside = resolved != output_root and within(resolved, output_root)
            except (OSError, RuntimeError):
                inside = False
            if inside:
                checked = inspect_digest(path, entry['sha256'])
            else:
                checked = dict(valid=False, status='invalid_path', reason='副本路径不在本案件 exports 内',
                               expected=entry['sha256'], current=None)
            results.append(dict(path=str(path), source=entry['source'], inode=entry['inode'], **checked))
        return results

    def verify_exports(self):
        result = self.export_statuses()
        self.audit('导出副本校验', 'exports', canonical(result))
        return result

    def review_case(self):
        """复核原件、所有登记副本和审计链，生成一次交付检查记录。"""
        evidence = self.meta['evidence']
        if not evidence:
            raise ValueError('请先加载并固定镜像')
        from image_formats import checks as image_checks
        image_components=image_checks(evidence)
        original=dict(image_components[0]);original['valid']=all(r['valid'] for r in image_components)
        copies = self.export_statuses()
        audit = self.audit_status()
        if audit['valid'] and audit['records'] == 0:
            audit = dict(valid=False, line=None, status='empty', reason='审计日志无记录')
        # 三项分别检查。缺少登记副本时标记为不适用，已有副本逐份参与判定。
        checks = image_components
        checks.extend(dict(name='导出副本', **copy) for copy in copies)
        checks.append(dict(name='审计链', path=str(self.path / 'audit.jsonl'), **audit))
        for check in checks:
            if not check['valid']:
                check['causes'], check['next_step'] = review_diagnosis(check)
        checks.sort(key=lambda check: check['valid'])
        problems = [check for check in checks if not check['valid']]
        valid = not problems
        stamp = now()
        verdict = '通过' if valid else '未通过'

        def display(value):
            return str(value).replace('\r', ' ').replace('\n', ' ').replace('|', '\\|')

        copy_count = sum(copy['valid'] for copy in copies)
        result_lines = [
            '# 案件交付复核记录', '',
            f"- 案件编号：{display(self.meta['number'])}",
            f"- 取证人员：{display(self.meta['operator'])}",
            f'- 复核时间（UTC）：{stamp}', '',
            f'**总评：{verdict}**', '',
            f'- 原镜像：{"通过" if original["valid"] else "未通过"}',
            f'- 登记副本：{copy_count}/{len(copies)} 份通过' if copies else '- 登记副本：未登记，本项不适用',
            f'- 审计链：{"通过" if audit["valid"] else "未通过"}', ''
        ]
        if problems:
            result_lines.extend(['## 异常摘要', '', f'共发现 {len(problems)} 项异常。', ''])
            for item in problems:
                target = item.get('source', item['name'])
                line = f"（第 {item['line']} 行）" if item.get('line') else ''
                result_lines.append(f"- {display(target)}{line}：{display(item['reason'])}")
            result_lines.append('')

        for item in checks:
            target = display(item.get('source', item['name']))
            label = '通过' if item['valid'] else '未通过'
            result_lines.extend([f"## {target}　{label}", '', f"- 位置：{display(item['path'])}"])
            if item.get('inode') is not None:
                result_lines.append(f"- inode：{display(item['inode'])}")
            if item.get('line') is not None:
                result_lines.append(f"- 日志位置：第 {item['line']} 行")
            if 'expected' in item:
                basis = '导出时' if item['name'] == '导出副本' else '加载时'
                result_lines.extend([f"- {basis} SHA-256：{item['expected']}",
                                     f"- 本次 SHA-256：{item['current'] or '无'}"])
            if 'records' in item:
                result_lines.append(f"- 复核时有效记录数：{item['records']}")
            result_lines.append(f"- 检查结果：{display(item['reason'])}")
            if not item['valid']:
                result_lines.extend(['', '可能原因', '', *[f'- {cause}' for cause in item['causes']],
                                     '', f"建议核查：{item['next_step']}"])
            result_lines.append('')

        result_lines.extend([
            '复核检查日志链内一致性。尾部截断或整链重算须借助独立保存的基准检查。', '',
            '## 取证人员确认', '签名：________________    日期：________________', '',
        ])
        out = self.path / 'reports' / f'review_{uuid.uuid4().hex[:8]}.md'
        staged = out.with_suffix('.tmp')
        # 落盘以后再记录动作；已损坏的链保持原样，诊断保存在复核记录内。
        try:
            staged.write_text('\n'.join(result_lines), encoding='utf-8')
            staged.replace(out)
        finally:
            staged.unlink(missing_ok=True)
        if audit['valid']:
            self.audit('案件交付复核', out.name, verdict)
        return dict(path=str(out), valid=valid, original=original, copies=copies, audit=audit,
                    time=stamp, checks=checks)

    def timeline(self,limit=None):
        """只整理有效时间值，0 表示不可用；不据此自动推断行为或因果。"""
        from timeline_stream import generate
        result=generate(self,limit)
        if result is not None:return result
        from itertools import chain
        events=sorted([dict(time=r[k],kind=k,path=r['path'],record_type=r.get('record_type','catalog'),record_seq=r.get('record_seq'),inode=r['inode']) for r in chain(self.files(),self.filename_records()) for k in ('mtime','atime','ctime','crtime') if r[k]>0],key=lambda e:e['time'])
        save(self.path/'timeline.json',events); self.audit('时间线生成','timeline.json',f'{len(events)} 事件')
        shown=events if limit is None else events[:limit];self.last_timeline_info=dict(total=len(events),shown=len(shown),truncated=len(shown)<len(events),path=str(self.path/'timeline.json'));return shown
    def report(self):
        """先重新验证原件，再生成课程 F7 规定的结构化 Markdown 报告。

        要素：案件信息、原始证据 SHA-256、完整性校验结论、文件清单摘要、
        审计日志摘要、取证人员确认栏；均为可核对字段，不以叙事替代证据。
        """
        self.verify(); self.audit('生成Markdown报告','reports','成功'); e=self.meta['evidence']; rows=self.files(); logs=self.audit_rows()
        def esc(x): return str(x).replace('|','\\|').replace('\n',' ').replace('\r',' ')
        def mac(value):
            return '不可用' if not value else datetime.fromtimestamp(value,timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
        lines=['# 电子数据取证报告','',
               '> 本报告由取证软件自动生成，事实字段来自案件记录与原始镜像校验；'
               '分析内容另见案情分析报告。报告未签发，需取证人员核对确认。','']
        lines+=['## 一、案件信息','',
                '| 项目 | 内容 |','|---|---|',
                f"| 案件编号 | {esc(self.meta['number'])} |",
                f"| 取证人员 | {esc(self.meta['operator'])} |",
                f"| 取证对象 | {esc(self.meta['target'])} |",
                f"| 生成时间（UTC） | {now()} |",'']
        lines+=['## 二、原始证据与完整性校验','',
                '| 项目 | 内容 |','|---|---|',
                f"| 镜像路径 | `{esc(e['path'])}` |",
                f"| 镜像格式 | {esc(e.get('format_label','RAW'))} |",
                f"| 源文件数量 | {len(e.get('sources',[])) or 1} |",
                f"| 解析数据位置 | `{esc(read_path(e))}` |",
                f"| 适配方法 | {esc(e.get('conversion','原文件直接解析'))} |",
                f"| 解析工作副本 SHA-256 | {esc(e.get('working',{}).get('sha256','不适用'))} |",
                f"| 原镜像主文件字节数 | {e['size']} |",
                f"| 解析数据字节数 | {e.get('logical_size',e['size'])} |",
                f"| 文件系统起始扇区 | {e['offset']}（512 字节/扇区） |",
                f"| 原始证据 SHA-256 | `{e['sha256']}` |",'']
        if e.get('sources'):
            lines+=['### 源文件与分段摘要','', '| 源文件 | 字节数 | SHA-256 |','|---|---|---|']
            lines += [f"| {esc(s['path'])} | {s.get('size','')} | `{s['sha256']}` |" for s in e['sources']]
            lines+=['','全部登记源文件及解析工作副本均参与本次完整性复核，容器摘要与派生RAW摘要分别保留。','']
        lines+=['**完整性校验结论**：生成报告前重新计算 SHA-256，与固定值一致；'
                f"审计链自洽校验：{'通过' if self.audit_valid() else '未通过'}。"
                '该结论仅覆盖本次校验时点；哈希链不等同于数字签名，'
                '不能证明日志被整体重写或尾部删除。','']
        lines+=['## 三、文件清单摘要','',
                '| 路径 | inode | 字节 | 修改时间(M) | 访问时间(A) | 元数据变化(C) |',
                '|---|---|---|---|---|---|']
        lines += [f"| {esc(r['path'])} | {r['inode']} | {r['size']} | {mac(r['mtime'])} | {mac(r['atime'])} | {mac(r['ctime'])} |" for r in rows[:100]]
        lines += ['',f'> 共 {len(rows)} 条记录，此处最多展示 100 条；完整清单见案件目录 `files.json`。','']
        lines+=['## 四、导出副本','',
                '| 导出副本 |','|---|']
        for item in self.meta['exports']:
            lines.append('| '+esc(item.get('copy') or canonical(item))+' |')
        if not self.meta['exports']:lines.append('| （本案件暂无导出副本） |')
        lines.append('')
        lines+=['## 五、审计日志摘要','',
                '| 序号 | 时间（UTC） | 操作 | 对象 | 结果 |','|---|---|---|---|---|']
        for row in logs[-100:]:
            lines.append('| %s | %s | %s | %s | %s |' % (
                esc(row.get('seq','')),esc(row.get('time','')),esc(row.get('action','')),
                esc(row.get('object','')),esc(row.get('result',''))))
        lines += ['',f'> 展示最近 {min(len(logs),100)} 条，共 {len(logs)} 条；'
                  '完整链式摘要见案件目录 `audit.jsonl`。','']
        lines+=['## 六、边界说明','',
                '- 应用层只读约束不替代硬件写保护；案件目录与镜像目录的物理分离须由实际部署确认。',
                '- FAT 文件系统的 ctime 可能为 0，不能据此推断不存在修改活动。',
                '- 本报告为规则化事实记录，不含推断性结论；MAC 时间以 UTC 呈现。','']
        lines+=['## 七、取证人员确认','',
                '确认人（签名）：________________    日期：________________','',
                '复核意见：____________________________________________________________','']
        p=self.path/'reports'/f'report_{uuid.uuid4().hex[:8]}.md'; p.write_text('\n'.join(lines),encoding='utf-8'); return p
