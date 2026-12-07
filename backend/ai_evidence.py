"""AI分析资料包与带来源问答。资料整理离线；模型发送必须单次授权。"""
import hashlib,json,uuid
from pathlib import Path
from legacy_core import check_cancelled,now
from task_feedback import report

TEXT_SUFFIX={'.txt','.csv','.tsv','.md','.log','.json','.xml','.eml','.srt','.vtt','.doc','.docx','.pdf'}
MAX_FILE=2*1024*1024
MAX_ITEMS=36
MAX_TEXT=16000

def _sha(data):return hashlib.sha256(data).hexdigest()
def _encode(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2).encode('utf-8')
def _folder(context,create=True):
    case=context.service.case(context.case_id,context.actor)
    root=case.path.resolve();folder=(root/'plugin_outputs/ai_assistant').resolve()
    if not folder.is_relative_to(root):raise ValueError('AI输出目录越界')
    if create:folder.mkdir(parents=True,exist_ok=True)
    return case,folder
def _path(folder,name):
    target=(folder/name).resolve()
    if not target.is_relative_to(folder) or target==folder:raise ValueError('AI记录路径越界')
    return target
def _read(path,default):
    if not path.exists():return default
    if path.stat().st_size>3*1024*1024:raise ValueError('AI记录超过读取上限')
    return json.loads(path.read_text(encoding='utf8'))
def _write(path,data):
    temporary=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:temporary.write_bytes(data);temporary.replace(path)
    finally:temporary.unlink(missing_ok=True)

def sources(context):
    from plugin_support import scan_candidates
    result=scan_candidates(context,TEXT_SUFFIX)
    result['note']='完整扫描文本与文档候选；最多选择8份，每份不超过2 MiB。整理资料时批次导出并校验；本次候选扫描未重算镜像摘要。'
    return result

def _text(path):
    suffix=path.suffix.lower()
    if suffix in ('.doc','.docx'):
        # 后端/MCP的工作目录可能不含项目根目录，按受信代码路径加载纯文本解析器。
        import importlib.util
        module_path=Path(__file__).resolve().parents[1]/'word_preview.py'
        spec=importlib.util.spec_from_file_location('forensic_ai_word_preview',module_path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        return module.extract_word(path)
    if suffix=='.pdf':
        try:from pypdf import PdfReader
        except ImportError:raise ValueError('缺少PDF文字解析依赖；可先选TXT/CSV/Word或已有OCR结果') from None
        reader=PdfReader(str(path))
        return '\n'.join((p.extract_text() or '') for p in reader.pages[:20])
    raw=path.read_bytes()
    if raw.startswith((b'\xff\xfe',b'\xfe\xff')):return raw.decode('utf-16')
    for encoding in ('utf-8-sig','gb18030'):
        try:return raw.decode(encoding)
        except UnicodeDecodeError:pass
    raise ValueError('不能可靠解码为文本，未把乱码发送给模型')

def prepare(context,args):
    selected=args.get('inodes')
    if not isinstance(selected,list) or not 1<=len(selected)<=8 or not all(isinstance(i,str) for i in selected):
        raise ValueError('请选择1至8份文档整理分析资料')
    selected=list(dict.fromkeys(selected))
    service=context.service;cid=context.case_id;actor=context.actor
    with service.case_lock(cid):
        case,folder=_folder(context)
        with service.db() as db:
            rows=[json.loads(r[0]) for r in db.execute('SELECT body FROM files WHERE case_id=? AND inode IN ('+','.join('?' for _ in selected)+') ORDER BY path',(cid,*selected))]
            known={}
            for row in rows:
                inode=str(row['inode'])
                if inode in known:raise ValueError('同一文件标识对应多条路径，请先核对硬链接路径后再整理')
                known[inode]=row
            if set(known)!=set(selected):raise ValueError('所选文件不属于当前案件的索引')
            clues=[dict(r) for r in db.execute('SELECT id,kind,value,source,locator,method FROM clues WHERE case_id=? ORDER BY id LIMIT 61',(cid,))]
        for row in rows:
            if not row.get('mode','').startswith('r/') or row['path'].startswith('/$') or Path(row['path']).suffix.lower() not in TEXT_SUFFIX:
                raise ValueError('资料只接受当前案件中的普通文本或文档：'+row['path'])
            if row['size']>MAX_FILE:raise ValueError('文档超过2 MiB资料处理上限：'+row['path'])
        from plugin_support import batch_copies
        report('准备AI分析资料',detail='批次导出所选文档并完整检查源镜像；尚未连接模型')
        copies=batch_copies(context,rows)
        evidence=[];skipped=[];budget=MAX_TEXT;omitted=0
        def add(kind,source,locator,text,method,**extra):
            nonlocal budget,omitted
            check_cancelled();text=str(text).strip()
            if not text:return
            if len(evidence)>=MAX_ITEMS or budget<=0:omitted+=1;return
            used=text[:min(2400,budget)];budget-=len(used)
            evidence.append(dict(id=f'E{len(evidence)+1:02}',kind=kind,source=source,locator=locator,text=used,
                                 method=method,truncated=len(used)<len(text),**extra))
        for row in rows:
            copy=copies[str(row['inode'])]
            try:
                text=_text(copy)
                lines=text.splitlines();portion='\n'.join(lines[:120])
                add('document',row['path'],f'导出正文第1—{min(len(lines),120)}行',portion,'已校验导出副本的正文提取',
                    inode=str(row['inode']),copy_sha256=_sha(copy.read_bytes()),source_text_truncated=len(lines)>120)
                if not portion.strip():skipped.append(dict(source=row['path'],reason='没有提取到正文；扫描PDF可先OCR'))
            except Exception as exc:
                check_cancelled()
                skipped.append(dict(source=row['path'],reason=str(exc)[:180]))
        for clue in clues[:60]:
            add('clue',clue['source'],clue['locator'],clue['kind']+'：'+clue['value'],clue['method'],original_id=clue['id'])
        if len(clues)>60:omitted+=len(clues)-60
        # 只纳入本案件中已存在的处理记录，绝不把模型生成文字回填为原始证据。
        plugin_sources=[('media_transcribe','transcripts.json','segments'),('browser_traces','findings.json',None),('media_deepfake','verdicts.json',None)]
        for pid,name,field in plugin_sources:
            path=(case.path/'plugin_outputs'/pid/name).resolve()
            if not path.is_relative_to(case.path.resolve()):raise ValueError('插件处理记录路径越界')
            records=_read(path,[])
            if not isinstance(records,list):continue
            for record in records[:50]:
                source=record.get('source','')
                with service.db() as db:found=db.execute('SELECT 1 FROM files WHERE case_id=? AND path=?',(cid,source)).fetchone()
                if not found:continue
                if field:
                    for seg in record.get('segments',[])[:10]:
                        add('transcript',source,seg.get('locator','记录未提供精确定位'),seg.get('text',''),'已有OCR/ASR处理结果，需人工核对')
                else:
                    summary={k:record[k] for k in ('url','title','time','visited_at','timestamp','score','threshold','verdict','status','reason','coverage') if k in record}
                    add('plugin_result',source,'处理记录 '+str(record.get('id','')),json.dumps(summary,ensure_ascii=False),'已有'+pid+'处理结果，非事实认定')
            if len(records)>50:omitted+=len(records)-50
        if not evidence:raise ValueError('没有可用文字或线索，请先OCR或选择有正文的文档')
        info=service.access(cid,actor);stats=service.index_stats(cid,actor)
        bundle=dict(schema=1,case_id=cid,created=now(),hypothesis=info.get('hypothesis',''),evidence=evidence,
                    source_summary=dict(selected_documents=len(rows),index_items=stats.get('indexed'),source_sha256=(case.meta.get('evidence') or {}).get('sha256')),
                    scope=dict(max_items=MAX_ITEMS,max_text_chars=MAX_TEXT,used_text_chars=MAX_TEXT-budget,omitted_items=omitted,
                               clipped_items=sum(bool(e['truncated'] or e.get('source_text_truncated')) for e in evidence)),
                    skipped=skipped,limitation='这是有界分析资料，不是全案穷尽分析；来源内容与OCR、筛查结果均需人工核实。')
        ident=uuid.uuid4().hex[:12];name='context_'+ident+'.json';data=_encode(bundle);digest=_sha(data)
        _write(_path(folder,name),data)
        lines=['# AI分析资料包','','本操作离线整理，尚未发送给模型。',f'案件：{cid}',f'用户初步判断（待核查）：{bundle["hypothesis"]}',
               f'材料：{len(evidence)}项；正文截取/裁剪：{bundle["scope"]["clipped_items"]}项；超出范围：{omitted}项。','']
        for e in evidence:lines.extend([f'## [{e["id"]}] {e["source"]}',f'位置：{e["locator"]}；方法：{e["method"]}',e['text'],''])
        lines.extend(['## 未纳入内容',*['- '+s['source']+'：'+s['reason'] for s in skipped],bundle['limitation']])
        md=name.replace('.json','.md');_write(_path(folder,md),'\n'.join(lines).encode('utf8'))
        context.audit('AI资料包登记',name+'|'+digest)
        index=_read(_path(folder,'contexts.json'),[])
        index.append(dict(file=name,sha256=digest,created=bundle['created'],items=len(evidence)))
        _write(_path(folder,'contexts.json'),_encode(index[-50:]))
        return dict(path=str(_path(folder,md)),context_path=str(_path(folder,name)),context_sha256=digest,
                    evidence_count=len(evidence),sources=[dict(id=e['id'],source=e['source'],locator=e['locator'],kind=e['kind']) for e in evidence],
                    scope=bundle['scope'],skipped=skipped,network_used=False,note='先预览资料包，确认发送范围，再使用证据问答。源校验发生在所选文档批次导出前后。')

def load_latest(context):
    with context.service.case_lock(context.case_id):
        case,folder=_folder(context,create=False);index=_read(_path(folder,'contexts.json'),[])
        if not index:raise ValueError('请先选择文档并生成AI分析资料包，预览后再提问')
        entry=index[-1];path=_path(folder,entry['file'])
        data=path.read_bytes()
        if len(data)>3*1024*1024 or _sha(data)!=entry['sha256']:raise ValueError('分析资料包摘要已改变，请重新整理后再发送')
        status=case.audit_status()
        if not status['valid']:raise ValueError('案件审计链异常，请先复核；本次不发送资料')
        marker=entry['file']+'|'+entry['sha256']
        if not any(r.get('action')=='AI资料包登记' and r.get('result')==marker for r in case.audit_rows()):
            raise ValueError('分析资料包缺少对应审计登记，请重新整理')
        bundle=json.loads(data)
        if bundle.get('case_id')!=context.case_id:raise PermissionError('分析资料包不属于当前案件')
        return bundle,entry

def question(context,args):
    if args.get('consent') is not True:raise ValueError('请先授权将当前分析资料包发送给模型')
    prompt=str(args.get('prompt','')).strip()
    if not prompt or len(prompt)>6000:raise ValueError('请输入不超过6000字的分析问题')
    bundle,entry=load_latest(context)
    from ai_runtime import completion
    from ai_workbench import prompt as system_prompt
    system=system_prompt(context.settings,'qa')
    msg=completion(context.settings,[dict(role='system',content=system),dict(role='user',content=json.dumps(dict(question=prompt,hypothesis=bundle['hypothesis'],evidence=bundle['evidence'],scope=bundle['scope']),ensure_ascii=False))],json_mode=True)
    try:answer=json.loads(msg.get('content') or '{}')
    except json.JSONDecodeError:raise ValueError('模型没有返回可解析的JSON，请重试或关闭深度思考；没有保存为分析结论') from None
    if not isinstance(answer,dict):raise ValueError('模型问答必须是JSON对象，未保存为分析结论')
    claims=answer.get('claims');ids={r['id'] for r in bundle['evidence']}
    if not isinstance(claims,list) or not 1<=len(claims)<=20:raise ValueError('模型问答格式无效，未保存')
    for claim in claims:
        if not isinstance(claim,dict) or claim.get('category') not in ('observation','inference','unknown') or not isinstance(claim.get('text'),str) or not claim['text'].strip() or len(claim['text'])>4000:
            raise ValueError('模型断言字段无效，未保存')
        refs=claim.get('evidence_ids')
        if not isinstance(refs,list) or not all(isinstance(x,str) and x in ids for x in refs) or (claim['category']!='unknown' and not refs):
            raise ValueError('模型引用缺失或不存在，已拒绝保存；请重新提问')
    steps=answer.get('next_steps',[])
    if not isinstance(steps,list) or len(steps)>12 or not all(isinstance(s,str) and len(s)<=2000 for s in steps):raise ValueError('模型核查建议格式无效')
    by_id={e['id']:e for e in bundle['evidence']};used=sorted({i for c in claims for i in c['evidence_ids']})
    refs=[dict(id=i,source=by_id[i]['source'],locator=by_id[i]['locator'],method=by_id[i]['method'],excerpt=by_id[i]['text'][:360]) for i in used]
    result=dict(question=prompt,claims=claims,next_steps=steps,references=refs,model=context.settings.get('model'),
                created=now(),context_sha256=entry['sha256'],context_scope=bundle['scope'],usage=msg.get('_usage',{}),
                requires_human_review=True,limitation='编号可核对不表示语义已获证明。当前问答使用生成资料时的已校验副本，不重新计算源镜像摘要。')
    with context.service.case_lock(context.case_id):
        case,folder=_folder(context);ident=uuid.uuid4().hex[:12];name='answer_'+ident
        lines=['# 证据问答记录','',prompt,f'模型：{result["model"]}；时间：{result["created"]}','']
        labels={'observation':'材料观察','inference':'分析推测','unknown':'待核查'}
        for c in claims:lines.append('- '+labels[c['category']]+'：'+c['text']+' '+''.join('['+r+']' for r in c['evidence_ids']))
        lines.extend(['','## 来源',*['- ['+r['id']+'] '+r['source']+'；'+r['locator'] for r in refs],'','## 建议核查',*['- '+s for s in steps],'',result['limitation']])
        result['path']=str(_path(folder,name+'.md'));result['record_path']=str(_path(folder,name+'.json'))
        _write(Path(result['path']),'\n'.join(lines).encode('utf8'));_write(Path(result['record_path']),_encode(result))
        context.audit('AI证据问答',name+'；引用'+str(len(refs))+'项；需人工核对')
    return result

def history(context):
    case,folder=_folder(context,create=False)
    paths=sorted(folder.glob('answer_*.json'),key=lambda p:p.stat().st_mtime,reverse=True)
    items=[]
    for path in paths[:30]:
        check_cancelled();value=_read(_path(folder,path.name),{})
        items.append({k:value.get(k) for k in ('question','created','model','context_sha256','path')})
    return dict(items=items,count=len(paths),shown=len(items),note='显示最近30次已通过引用编号检查的问答；内容仍需人工核对。')
