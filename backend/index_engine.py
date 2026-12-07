"""流式暂存目录和原始属性记录；校验通过后短事务发布，不丢弃NTFS属性变体。"""
import base64,hashlib,json,os,sqlite3,subprocess,tempfile,threading,time
from pathlib import Path

SCHEMA='''CREATE TABLE files(inode TEXT,path TEXT,body TEXT,raw_sha256 TEXT,PRIMARY KEY(inode,path));
CREATE TABLE records(seq INTEGER PRIMARY KEY,kind TEXT,inode TEXT,path TEXT,body TEXT,raw BLOB,raw_sha256 TEXT);
'''
def is_filename_record(row):
    address=str(row.get('inode','')).split('-')
    return row.get('record_type')=='ntfs_filename' or (len(address)>1 and address[1]=='48' and row.get('path','').endswith(' ($FILE_NAME)'))
def parse_row(raw,seq,offset):
    from tool_text import decode
    v=decode(raw).rstrip('\r\n').split('|')
    if len(v)!=11:raise ValueError('TSK bodyfile 字段数异常')
    r=dict(path=v[1],inode=v[2],mode=v[3],size=int(v[6]),atime=int(v[7]),mtime=int(v[8]),ctime=int(v[9]),crtime=int(v[10]))
    metadata=is_filename_record(r)
    kind='ntfs_filename' if metadata else 'catalog'
    r.update(record_type=kind,record_seq=seq,volume_offset=offset)
    if metadata:r['file_path']=r['path'][:-13]  # 删除显示用的“ ($FILE_NAME)”后缀
    return r,kind

def stage_rows(db,rows,offset):
    from legacy_core import check_cancelled
    from task_feedback import report
    total=0;metadata=0;exact=0;record_batch=[];file_batch=[]
    def flush():
        nonlocal exact
        db.executemany('INSERT INTO records VALUES(?,?,?,?,?,?,?)',record_batch);record_batch.clear()
        for inode,path,body,raw_sha256 in file_batch:
            try:db.execute('INSERT INTO files VALUES(?,?,?,?)',(inode,path,body,raw_sha256))
            except sqlite3.IntegrityError:
                previous=db.execute('SELECT raw_sha256 FROM files WHERE inode=? AND path=?',(inode,path)).fetchone()[0]
                if previous!=raw_sha256:raise ValueError('普通文件目录项存在不同元数据，已停止发布；原索引保留：'+path)
                exact+=1
        file_batch.clear();db.commit()
    for total,raw in enumerate(rows,1):
        check_cancelled();r,kind=parse_row(raw,total,offset);body=json.dumps(r,ensure_ascii=False,separators=(',',':'))
        raw_sha256=hashlib.sha256(raw).hexdigest();record_batch.append((total,kind,r['inode'],r['path'],body,raw,raw_sha256))
        if kind=='ntfs_filename':metadata+=1
        else:file_batch.append((r['inode'],r['path'],body,raw_sha256))
        if total%1000==0:flush();report('暂存目录与NTFS属性',total,None,'files','校验完成后才切换正式索引')
    if record_batch:flush()
    variants=db.execute("SELECT coalesce(sum(n-1),0) FROM (SELECT count(*) n FROM records WHERE kind='ntfs_filename' GROUP BY inode,path HAVING count(*)>1)").fetchone()[0]
    return dict(input_records=total,indexed=db.execute('SELECT count(*) FROM files').fetchone()[0],ntfs_metadata=metadata,ntfs_variants=variants,exact_catalog_duplicates=exact)

def build_index(service,case,continuous=False):
    from legacy_core import check_cancelled,now,hash_phase
    from tool_text import decode,encoding
    from task_feedback import report
    evidence=case.meta['evidence']
    boundary=getattr(case,'_load_boundary',None);case._load_boundary=None
    reuse=continuous and boundary and boundary['evidence'] is evidence and time.monotonic()-boundary['created']<5
    if reuse:
        reuse=all((Path(p).stat().st_size,Path(p).stat().st_mtime_ns)==stat for p,stat in boundary['stats'].items())
    if reuse:case.audit('连续导入校验边界',evidence['path'],'同案锁内直接复用刚完成的整盘校验作为索引前置，索引后仍执行完整SHA-256')
    else:
        with hash_phase('索引前置完整校验'):case.verify()
    start=time.perf_counter()
    timeout=max(60,min(86400,int(os.environ.get('FORENSIC_INDEX_TIMEOUT','3600'))))
    idle=max(30,min(timeout,int(os.environ.get('FORENSIC_INDEX_IDLE_TIMEOUT','180'))))
    with tempfile.TemporaryDirectory(prefix='index-stage-',dir=case.path) as folder:
        stage=Path(folder)/'index.sqlite';db=sqlite3.connect(stage);db.executescript(SCHEMA)
        heartbeat=[time.monotonic()];reason=[];done=threading.Event()
        with tempfile.TemporaryFile() as errors:
            process=subprocess.Popen([service.tsk.executable('fls'),'-i','raw','-o',str(evidence['offset']),'-r','-u','-p','-m','/',evidence.get('read_path',evidence['path'])],stdout=subprocess.PIPE,stderr=errors,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            began=time.monotonic()
            from legacy_core import TASK_CONTEXT
            cancel=getattr(TASK_CONTEXT,'cancel',None)
            def watchdog():
                while not done.wait(.5):
                    if process.poll() is not None:return
                    if cancel is not None and cancel.is_set():reason.append('任务已在安全检查点取消');process.kill();return
                    if time.monotonic()-began>timeout or time.monotonic()-heartbeat[0]>idle:
                        reason.append('目录扫描超过总时长或无进展限制，可配置FORENSIC_INDEX_TIMEOUT/FORENSIC_INDEX_IDLE_TIMEOUT');process.kill();return
            watcher=threading.Thread(target=watchdog,daemon=True);watcher.start()
            def stream():
                for raw in process.stdout:heartbeat[0]=time.monotonic();yield raw
            try:
                stats=stage_rows(db,stream(),evidence['offset'])
                if process.wait(timeout=10):
                    errors.seek(0);raise RuntimeError(reason[0] if reason else '目录读取失败：'+decode(errors.read(2000)))
            finally:
                done.set()
                if process.poll() is None:process.kill();process.wait()
                process.stdout.close();watcher.join();db.close()
        stats['parse_stage_seconds']=time.perf_counter()-start
        # 暂存文件不占用正式数据库写锁，完整复核失败时原正式索引完全不动。
        from verification_scope import fresh_verification
        with fresh_verification(),hash_phase('索引后置完整校验'):case.verify()
        check_cancelled();stats.update(verified_at=now(),schema=2,source_sha256=evidence['sha256'],volume_offset=evidence['offset'],encoding=encoding())
        publish=time.perf_counter()
        with service.db() as live:
            live.execute('ATTACH DATABASE ? AS staging',(str(stage),))
            live.execute('DELETE FROM files WHERE case_id=?',(case.path.name,));live.execute('DELETE FROM index_records WHERE case_id=?',(case.path.name,))
            live.execute('INSERT INTO files SELECT ?,inode,path,body FROM staging.files',(case.path.name,))
            live.execute('INSERT INTO index_records SELECT ?,seq,kind,inode,path,body,raw,raw_sha256 FROM staging.records',(case.path.name,))
            broken=bool(live.execute('SELECT 1 FROM files WHERE case_id=? AND instr(path,?)>0 LIMIT 1',(case.path.name,'\ufffd')).fetchone())
            live.execute('INSERT OR REPLACE INTO index_health VALUES(?,?,?)',(case.path.name,int(broken),now()))
            live.execute('INSERT OR REPLACE INTO index_publications VALUES(?,?)',(case.path.name,json.dumps(stats,ensure_ascii=False)))
        stats['publish_seconds']=time.perf_counter()-publish
    # JSON是兼容导出；新版Case.files/时间线读取已发布数据库，不受兼容副本写入失败影响。
    try:
        with service.db() as live,(case.path/'files.json.tmp').open('w',encoding='utf8') as out:
            out.write('[')
            for i,row in enumerate(live.execute('SELECT body FROM files WHERE case_id=? ORDER BY path',(case.path.name,))):out.write((',' if i else '')+row[0])
            out.write(']')
        os.replace(case.path/'files.json.tmp',case.path/'files.json')
    except OSError as error:stats['compatibility_warning']='兼容JSON未刷新，数据库索引有效：'+str(error)
    case.meta['index_encoding']=encoding();case.persist();case.audit('发布目录与NTFS属性索引',evidence['path'],json.dumps(stats,ensure_ascii=False));report('索引已发布',stats['input_records'],stats['input_records'] or 1,'files')
    return stats
