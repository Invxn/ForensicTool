"""自带插件的确定性离线流水线；复用公开接口、案件授权及原件校验。"""
import json,time,uuid
from contextlib import contextmanager
from pathlib import Path

DEFINITIONS={
 'browser_traces':dict(title='浏览器痕迹',steps='发现历史/下载文件 → 批量解析 → 风险标注 → 分析报告'),
 'media_transcribe':dict(title='OCR与语音转写',steps='引擎自检 → 发现图片/录音 → 分批识别 → 提取线索 → 可检索索引'),
 'media_deepfake':dict(title='音视频筛查',steps='引擎自检 → 发现音视频 → 批量筛查 → 汇总报告'),
 'report_redact':dict(title='报告脱敏',steps='选择最新报告 → 规则预览 → 生成脱敏副本 → 保留处理记录'),
 'git_snapshot':dict(title='签名快照',steps='创建本地签名快照 → 核验签名 → 导出摘要交接文件')}
ORDER=tuple(DEFINITIONS)
IMAGE_SUFFIX={'.png','.jpg','.jpeg','.bmp','.tif','.tiff','.webp','.gif'}

def item_lines(item):
    """将各插件记录统一成可读的来源、结果和定位，不把JSON直接堆给用户。"""
    labels=dict(ok='已完成',completed='已完成',needs_engine='引擎未就绪',empty='没有识别出文字',error='处理失败',high='高',medium='中',low='低')
    lines=[]
    for key,title in [('source','来源'),('url','网址'),('target_path','下载位置'),('time','记录时间')]:
        if item.get(key):lines.append(title+'：'+str(item[key]))
    if item.get('status'):lines.append('结果：'+labels.get(item['status'],item['status']))
    if item.get('risk'):lines.append('风险提示：'+labels.get(item['risk'],item['risk']))
    if item.get('reasons'):lines.append('提示依据：'+'；'.join(map(str,item['reasons'])))
    if item.get('score') is not None:lines.append('模型分数：'+str(round(float(item['score']),4))+'；阈值：'+str(item.get('threshold','见检测报告')))
    if item.get('reason'):lines.append('说明：'+str(item['reason']))
    if item.get('preview'):lines.append('识别文字：\n'+item['preview'])
    return lines

@contextmanager
def pipeline_guard(path):
    from filelock import FileLock,Timeout
    guard=FileLock(str(path))
    try:guard.acquire(timeout=0)
    except Timeout:raise ValueError('当前案件已有流水线正在运行，请等待完成后重试') from None
    try:yield
    finally:guard.release()

def run(service,host,cid,actor,token,body):
    from filelock import FileLock
    from legacy_core import check_cancelled,now
    from task_feedback import report
    service.access(cid,actor)
    selected=body.get('plugins',[])
    if not isinstance(selected,list) or not selected or any(not isinstance(p,str) or p not in DEFINITIONS for p in selected):raise ValueError('请选择至少一个支持的自带插件流程')
    if body.get('media_kind','all') not in ('all','image','audio'):raise ValueError('媒体范围应为全部、仅图片或仅音频')
    selected=[p for p in ORDER if p in selected]
    installed=host.discover()
    if any(p not in installed for p in selected):raise ValueError('所选插件已卸载，请刷新插件清单')
    if body.get('auto_enable') is not True and any(not host.slot(p,actor)['enabled'] for p in selected):raise ValueError('所选插件尚未启用，请到插件中心启用，或勾选自动启用本次所选插件')
    case=service.case(cid,actor);folder=case.path/'plugin_outputs/workflows';folder.mkdir(parents=True,exist_ok=True)
    ident=uuid.uuid4().hex[:12];record=folder/('pipeline_'+ident+'.json');readable=record.with_suffix('.md')
    steps=[];artifacts=[];counts={};start=time.perf_counter();state='running';processed=0;processed_ids=set()
    def save():
        data=dict(id=ident,case_id=cid,status=state,plugins=selected,steps=steps,counts=counts,seconds=round(time.perf_counter()-start,3),network_used=False)
        temp=record.with_suffix('.tmp');temp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8');temp.replace(record)
        return data
    def step(title,fn):
        check_cancelled();report('插件流水线：'+title,detail='已结束 '+str(len(steps))+' 个步骤')
        t=time.perf_counter();row=dict(title=title,status='completed')
        try:
            value=fn();row['result']=value
            if isinstance(value,dict):
                if value.get('pipeline_status'):row['status']=value['pipeline_status']
                bad=[r for r in value.get('added',[]) if 'status' in r and r.get('status') not in ('ok','completed','success')]
                if bad or value.get('skipped'):row['status']='partial'
                for key in ('path','record_file','redacted_path','context_path'):
                    if value.get(key):artifacts.append(dict(path=value[key],title=title))
        except Exception as exc:
            check_cancelled();row.update(status='failed',error=str(exc)[:1000]);value=None
        row['seconds']=round(time.perf_counter()-t,3);steps.append(row);save();return value
    def call(pid,action,args=None):return host.execute(pid,action,cid,actor,token,args or {})
    def prepare():
        current=service.case(cid,actor).meta.get('evidence') or {};image=str(body.get('image') or current.get('path') or '')
        if current and body.get('image') and Path(image).resolve()!=Path(current['path']).resolve():raise ValueError('所选镜像与当前案件检材不同，请先新建案件或重新核对路径')
        if not current:
            if not image:raise ValueError('请先选择镜像')
            return service.operate(cid,actor,'load_index',image=image,offset=0)
        if not service.index_stats(cid,actor) or service.files(cid,actor,limit=1).get('needs_reindex'):
            return service.operate(cid,actor,'index')
        return dict(note='复用已有索引；后续文件导出仍执行原件完整性检查。')
    def candidates(pid,action):
        result=call(pid,action);items=result.get('items',[])
        if pid=='media_transcribe':
            kind=body.get('media_kind','all')
            if kind!='all':items=[r for r in items if (Path(r['path']).suffix.lower() in IMAGE_SUFFIX)==(kind=='image')]
        if pid=='browser_traces':
            # 自动模式只选择常见浏览器库或有浏览/历史/下载语义的导出文件，避免把财务CSV当历史。
            words=('history','download','places','browser','url','浏览','历史','访问','下载')
            items=[r for r in items if any(w in Path(r['path']).name.casefold() for w in words)]
        counts[pid]=len(items)
        return dict(items=items,count=len(items),pipeline_status='completed' if items else 'skipped',note=result.get('reason','') if not items else '已自动选择全部匹配文件，按插件批量上限分组处理。')
    def batches(pid,action,items,limit):
        nonlocal processed
        for offset in range(0,len(items),limit):
            chunk=items[offset:offset+limit]
            step(DEFINITIONS[pid]['title']+' · '+str(offset+1)+'—'+str(offset+len(chunk))+' / '+str(len(items)),lambda:call(pid,action,dict(inodes=[str(r['inode']) for r in chunk])))
            processed+=len(chunk);processed_ids.update(str(r['inode']) for r in chunk)
    with pipeline_guard(case.path/'.plugin-pipeline.lock'):
        try:
            check_cancelled();case.audit('插件流水线开始',ident,','.join(selected));save()
            analysis=any(p in selected for p in ('browser_traces','media_transcribe','media_deepfake'))
            if analysis and step('核对检材与索引',prepare) is None:raise ValueError('检材或索引准备失败，请查看流程记录')
            for pid in selected:
                if pid in ('report_redact','git_snapshot'):continue
                check_cancelled()
                if not host.slot(pid,actor)['enabled']:step('启用 '+DEFINITIONS[pid]['title'],lambda pid=pid:host.configure(pid,actor,dict(enabled=True)))
                if pid=='browser_traces':
                    found=step('发现浏览器来源',lambda:candidates(pid,'list_sources'))
                    if found and found['items']:batches(pid,'analyze',found['items'],50);step('生成浏览器分析报告',lambda:call(pid,'report'))
                else:
                    step(DEFINITIONS[pid]['title']+'引擎自检',lambda:call(pid,'engine_status'))
                    found=step('发现 '+DEFINITIONS[pid]['title']+'候选文件',lambda:candidates(pid,'list_media'))
                    if found and found['items']:
                        batches(pid,'transcribe' if pid=='media_transcribe' else 'detect',found['items'],50 if pid=='media_transcribe' else 30)
                        if pid=='media_transcribe':step('提取识别文字线索',lambda:call(pid,'extract_clues'));step('生成可检索文字索引',lambda:call(pid,'index'))
                        else:step('生成音视频筛查报告',lambda:call(pid,'report'))
            if analysis or 'report_redact' in selected:
                step('生成案件汇总报告',lambda:service.report(cid,actor))
            if 'report_redact' in selected:
                pid='report_redact'
                if not host.slot(pid,actor)['enabled']:step('启用报告脱敏',lambda:host.configure(pid,actor,dict(enabled=True)))
                listing=step('查找可脱敏报告',lambda:call(pid,'list_reports'))
                available=(listing or {}).get('items',[]);name=body.get('report_name')
                if name and name not in {r['name'] for r in available}:raise ValueError('所选报告不在当前案件可脱敏清单中')
                if not name and available:name=max(available,key=lambda r:(case.path/'reports'/r['name']).stat().st_mtime_ns)['name']
                if name:step('预览报告脱敏规则',lambda:call(pid,'preview',dict(report=name)));step('生成脱敏副本',lambda:call(pid,'redact',dict(report=name)))
                else:step('报告脱敏',lambda:dict(pipeline_status='skipped',note='当前案件没有可脱敏的Markdown或文本报告。'))
            if 'git_snapshot' in selected:
                pid='git_snapshot'
                if not host.slot(pid,actor)['enabled']:step('启用签名快照',lambda:host.configure(pid,actor,dict(enabled=True)))
                snap=step('创建本地签名快照',lambda:call(pid,'create_snapshot'))
                if snap is not None:step('核验快照签名',lambda:call(pid,'verify_latest'));step('导出摘要交接文件',lambda:call(pid,'anchor_payload'))
            state='partial' if any(r['status'] in ('failed','partial') for r in steps) else 'completed'
            case=service.case(cid,actor);case.audit('插件流水线结束',ident,state)
        except Exception as exc:
            state='cancelled_or_failed';save();raise RuntimeError('流水线未完成：'+str(exc)+'；执行记录：'+str(record)) from None
        finally:save()
    labels=dict(completed='完成',partial='部分完成',failed='失败',skipped='跳过')
    lines=['# 插件流水线结果','','案件：'+cid,'状态：'+labels.get(state,state),'耗时：'+str(round(time.perf_counter()-start,2))+'秒','','## 执行过程']
    for r in steps:
        lines+=['','### '+r['title']+' · '+labels.get(r['status'],r['status']),'耗时：'+str(r['seconds'])+'秒']
        if r.get('error'):lines.append('原因：'+r['error'])
        payload=r.get('result') or {}
        for key in ('note','reason'):
            if payload.get(key):lines.append(str(payload[key]))
        for added in payload.get('added',[]):lines+=['']+item_lines(added)
        for skipped in payload.get('skipped',[]):lines.append('- 跳过：'+str(skipped.get('source',skipped.get('inode','')))+'；'+str(skipped.get('reason','')))
    readable.write_text('\n'.join(lines),encoding='utf8')
    return dict(save(),path=str(readable),record_path=str(record),artifacts=artifacts,processed_files=len(processed_ids),file_operations=processed)
