"""本机 API。令牌映射身份，不接受调用者任意指定用户名。"""
import os,json,secrets,uuid,threading
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from fastapi import FastAPI,Depends,Header,HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from service import Service
from plugin_host import PluginHost
from version import APP_VERSION,BUILD_DATE

BASE=Path(__file__).resolve().parents[1]
DATA=Path(os.environ.get('FORENSIC_DATA_DIR',str(BASE/'data'))).resolve()
CONFIG=DATA/'users.json'
CONFIG.parent.mkdir(parents=True,exist_ok=True)
if not CONFIG.exists():
    CONFIG.write_text(json.dumps({secrets.token_urlsafe(32):'本机用户',secrets.token_urlsafe(32):'协作用户'},ensure_ascii=False),encoding='utf-8')
USERS=json.loads(CONFIG.read_text(encoding='utf-8'))
service=Service(DATA/'cases',os.environ.get('FORENSIC_TSK',str(BASE/'vendor'/'sleuthkit-4.15.0-win32'/'bin')))
plugins=PluginHost(BASE,service,next(iter(USERS.values())))
app=FastAPI(title='证迹协作工作台'); pool=ThreadPoolExecutor(max_workers=2); jobs={}
def task_progress():
    state={'progress':{'stage':'任务已排队，正在准备','percent':None},'events':[]}
    def update(value):
        state['progress']=value
        state['sequence']=state.get('sequence',0)+1
        state['events'].append(dict(seq=state['sequence'],**value))
        del state['events'][:-200]
    return state,update
@app.get('/health')
def health():return {'application':'ForensicTool-V2','version':APP_VERSION,'build_date':BUILD_DATE,'mode':'offline-core-optional-plugins','plugin_api':1}
def actor(authorization:str=Header(default='')):
    user=USERS.get(authorization.removeprefix('Bearer '))
    if not user: raise HTTPException(401,'访问令牌无效')
    return user
@app.exception_handler(PermissionError)
async def denied(request,error):
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=403,content={'detail':str(error)})
@app.exception_handler(ValueError)
async def invalid(request,error):
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=400,content={'detail':str(error)})
@app.get('/api/cases')
def cases(user=Depends(actor)): return service.list_cases(user)
@app.post('/api/cases')
def create(body:dict,user=Depends(actor)):
    return {'id':service.create(body['number'],user,body.get('target',''),body.get('hypothesis',''))}
@app.get('/api/cases/{cid}/files')
def files(cid:str,q:str='',suffix:str='',page:int=1,user=Depends(actor)): return service.files(cid,user,q,page,suffix=suffix)
@app.post('/api/images/partitions')
def image_partitions(body:dict,user=Depends(actor)):
    from image_formats import family
    from partitions import probe
    path=Path(body.get('image','')).resolve()
    fmt,_=family(path)
    if fmt not in ('raw','iso'):return {'items':[],'recommended_offset':None,'note':'此容器加载时完成适配后自动识别分区；未进行额外转换。'}
    return probe(path,service.tsk)
@app.get('/api/cases/{cid}/index-records')
def records(cid:str,after:int=0,limit:int=100,variants:bool=False,user=Depends(actor)):return service.records(cid,user,after,limit,variants)
@app.get('/api/cases/{cid}/index-records/{seq}')
def record(cid:str,seq:int,user=Depends(actor)):return service.record(cid,user,seq)
@app.get('/api/cases/{cid}/summary')
def summary(cid:str,user=Depends(actor)):
    case=service.case(cid,user)
    return {'number':case.meta['number'],'evidence':case.meta.get('evidence'),'exports':len(case.meta['exports']),'index_stats':service.index_stats(cid,user),
            'meaning':'已登记的基准信息，本次未重新计算原镜像摘要'}
@app.get('/api/cases/{cid}/exports')
def exports(cid:str,user=Depends(actor)):
    """只读列出已登记的导出副本（含来源、SHA-256），供界面预览时复用已验证的副本。"""
    case=service.case(cid,user)
    return {'items':[dict(source=e.get('source'),inode=e.get('inode'),copy=e.get('copy'),
                          size=e.get('size'),sha256=e.get('sha256'),time=e.get('time'))
                     for e in case.meta.get('exports',[])]}
@app.post('/api/cases/{cid}/share')
def share(cid:str,body:dict,user=Depends(actor)):
    service.share(cid,user,body['user']); return {'shared':True}
@app.post('/api/cases/{cid}/clues')
def clue(cid:str,body:dict,user=Depends(actor)): return {'id':service.clue(cid,user,body['kind'],body['value'],body['source'],body['locator'])}
@app.get('/api/cases/{cid}/related')
def related(cid:str,user=Depends(actor)): return service.related(cid,user)
@app.post('/api/cases/{cid}/links')
def link(cid:str,body:dict,user=Depends(actor)): return {'id':service.confirm_link(cid,body['other'],user,body['reason'])}
@app.get('/api/cases/{cid}/links')
def links(cid:str,user=Depends(actor)):return service.links(cid,user)
def with_case_outputs(cid,user,update,cancelled,fn,enabled=True):
    try:result=fn()
    except Exception:
        from legacy_core import TASK_CONTEXT
        TASK_CONTEXT.cancel=None;TASK_CONTEXT.progress=None;TASK_CONTEXT.pause=None
        raise
    if not cid or not enabled:return result
    from legacy_core import TASK_CONTEXT
    from case_outputs import collect
    TASK_CONTEXT.progress=update;TASK_CONTEXT.cancel=cancelled
    try:
        try:bundle=collect(service,cid,user,force=False)
        except Exception as exc:bundle=dict(error='成果归集未完成：'+str(exc)+'；内部原始结果已保留。')
        if isinstance(result,dict):result=dict(result,case_outputs=bundle)
        return result
    finally:TASK_CONTEXT.progress=None;TASK_CONTEXT.cancel=None

@app.post('/api/cases/{cid}/outputs/collect')
def collect_case_outputs(cid:str,user=Depends(actor)):
    service.access(cid,user)
    from case_outputs import collect
    ident=uuid.uuid4().hex;cancelled=threading.Event();feedback,update=task_progress()
    def run():
        from legacy_core import TASK_CONTEXT
        TASK_CONTEXT.progress=update;TASK_CONTEXT.cancel=cancelled
        try:return collect(service,cid,user,force=True)
        finally:TASK_CONTEXT.progress=None;TASK_CONTEXT.cancel=None
    jobs[ident]=(user,pool.submit(run),cancelled,feedback)
    return dict(task_id=ident)

@app.get('/api/plugins')
def plugin_list(user=Depends(actor)):return plugins.listing(user)
@app.get('/api/plugins/{pid}/docs')
def plugin_docs(pid:str,user=Depends(actor)):
    """读取已安装插件的包内说明书，供界面"查看说明书"按钮展示。"""
    return plugins.docs(pid,user)
@app.post('/api/plugins/inspect')
def plugin_inspect(body:dict,user=Depends(actor)):
    """安装前只读预览插件包（清单+说明书），不安装、不执行代码。"""
    return plugins.inspect(body.get('archive',''),user)
@app.post('/api/plugins/install')
def plugin_install(body:dict,user=Depends(actor)):
    return plugins.install(body.get('archive',''),user,body.get('trust') is True)
@app.post('/api/plugins/{pid}/uninstall')
def plugin_uninstall(pid:str,user=Depends(actor)):
    return plugins.uninstall(pid,user)
@app.post('/api/plugins/{pid}/settings')
def plugin_settings(pid:str,body:dict,user=Depends(actor)):return plugins.configure(pid,user,body)
@app.get('/api/ai/config')
def ai_configuration(user=Depends(actor)):
    from ai_workbench import WorkbenchStore
    return WorkbenchStore(DATA).get(user,plugins.settings('ai_assistant',user),True)
@app.post('/api/ai/config')
def save_ai_configuration(body:dict,user=Depends(actor)):
    from ai_workbench import WorkbenchStore
    result=WorkbenchStore(DATA).save(user,body,plugins.settings('ai_assistant',user))
    # 新配置成功持久化后移除旧槽中的密钥，避免迁移后保留第二份旧凭据。
    if plugins.settings('ai_assistant',user,True).get('key_configured'):plugins.configure('ai_assistant',user,dict(clear_key=True))
    return result
@app.get('/api/assistant/knowledge')
def assistant_knowledge(q:str,user=Depends(actor)):
    from software_help import search
    return search(q,plugins,user)
@app.post('/api/assistant/tasks')
def assistant_task(body:dict,user=Depends(actor),authorization:str=Header(default='')):
    from software_help import respond
    cid=body.get('case_id','')
    if cid:service.access(cid,user)
    ident=uuid.uuid4().hex;cancelled=threading.Event();paused=threading.Event()
    feedback,update=task_progress();feedback['paused']=paused
    def run():
        from legacy_core import TASK_CONTEXT
        TASK_CONTEXT.cancel=cancelled;TASK_CONTEXT.progress=update;TASK_CONTEXT.pause=paused
        try:return respond(service,plugins,user,authorization.removeprefix('Bearer '),body)
        finally:
            TASK_CONTEXT.pause=None;TASK_CONTEXT.cancel=None;TASK_CONTEXT.progress=None
    jobs[ident]=(user,pool.submit(with_case_outputs,cid,user,update,cancelled,run,body.get('mode')=='agent'),cancelled,feedback)
    return {'task_id':ident}

@app.get('/api/assistant/history')
def assistant_report_history(case_id:str,user=Depends(actor)):
    from software_help import latest_report
    return latest_report(service,user,case_id)

@app.get('/api/assistant/status')
def assistant_status(user=Depends(actor)):
    from software_help import status
    return status(service,plugins,user)
@app.post('/api/tasks/{ident}/pause')
def pause_assistant(ident:str,body:dict,user=Depends(actor)):
    if ident not in jobs or jobs[ident][0]!=user:raise PermissionError('任务不存在或无权限')
    event=jobs[ident][3].get('paused')
    if event is None:raise ValueError('此任务不支持暂停')
    if jobs[ident][1].done():return {'status':'already_finished'}
    event.set() if body.get('paused',True) else event.clear()
    return {'status':'pause_requested' if event.is_set() else 'resumed'}
@app.get('/api/ai/prompts/{kind}')
def ai_prompt_preview(kind:str,user=Depends(actor)):
    from ai_workbench import WorkbenchStore,prompt,PROMPTS
    if kind not in PROMPTS:raise ValueError('未知提示词模板')
    cfg=WorkbenchStore(DATA).get(user,plugins.settings('ai_assistant',user),False)
    return dict(kind=kind,text=prompt(dict(prompts=cfg['prompts']),kind),note='实际请求还会追加用户问题及该动作选择的材料；这里不包含密钥。')
@app.post('/api/cases/{cid}/pipelines/run')
def plugin_pipeline(cid:str,body:dict,user=Depends(actor),authorization:str=Header(default='')):
    service.access(cid,user)
    from plugin_pipeline import run
    ident=uuid.uuid4().hex;cancelled=threading.Event();feedback,update=task_progress()
    def execute():
        from legacy_core import TASK_CONTEXT
        TASK_CONTEXT.cancel=cancelled;TASK_CONTEXT.progress=update
        try:return run(service,plugins,cid,user,authorization.removeprefix('Bearer '),body)
        finally:TASK_CONTEXT.cancel=None;TASK_CONTEXT.progress=None
    jobs[ident]=(user,pool.submit(with_case_outputs,cid,user,update,cancelled,execute),cancelled,feedback)
    return dict(task_id=ident)

@app.post('/api/cases/{cid}/plugins/{pid}/{action}')
def plugin_action(cid:str,pid:str,action:str,body:dict,user=Depends(actor),authorization:str=Header(default='')):
    service.access(cid,user)
    ident=uuid.uuid4().hex;cancelled=threading.Event()
    feedback,update=task_progress()
    def run():
        from legacy_core import TASK_CONTEXT,check_cancelled
        TASK_CONTEXT.cancel=cancelled;TASK_CONTEXT.progress=update;check_cancelled()
        return plugins.execute(pid,action,cid,user,authorization.removeprefix('Bearer '),body)
    jobs[ident]=(user,pool.submit(with_case_outputs,cid,user,update,cancelled,run),cancelled,feedback);return {'task_id':ident}
@app.post('/api/cases/{cid}/links/{ident}/revoke')
def revoke(cid:str,ident:str,body:dict,user=Depends(actor)):return service.revoke_link(cid,ident,user,body['reason'])
@app.post('/api/cases/{cid}/tasks/{operation}')
def task(cid:str,operation:str,body:dict,user=Depends(actor)):
    service.access(cid,user)
    if operation in ('anchor','model_report','snapshot'):
        raise ValueError('此功能已迁移至插件中心，请通过启用的插件调用')
    if operation not in ('load','index','verify','review','timeline','audit','search_text','export','export_batch','report','snapshot','anchor','extract_clues','model_report'): raise ValueError('操作不在白名单')
    ident=uuid.uuid4().hex
    cancelled=threading.Event()
    feedback,update=task_progress()
    def run():
        from legacy_core import TASK_CONTEXT,check_cancelled
        TASK_CONTEXT.cancel=cancelled
        TASK_CONTEXT.progress=update
        check_cancelled()
        if operation=='report': return service.report(cid,user)
        if operation=='model_report': return service.report(cid,user,use_model=True,consent=body.get('consent') is True)
        if operation=='extract_clues': return service.extract_clues(cid,user)
        if operation=='snapshot': return service.snapshot(cid,user)
        if operation=='anchor':
            if body.get('consent') is not True:raise ValueError('未授权向许可链发布摘要')
            from enrichment import submit_anchor
            snapshot=service.snapshot(cid,user)
            return submit_anchor(snapshot['commit'],snapshot['manifest_sha256'],consent=True)
        return service.operate(cid,user,operation,**body)
    jobs[ident]=(user,pool.submit(with_case_outputs,cid,user,update,cancelled,run),cancelled,feedback); return {'task_id':ident}
@app.post('/api/tasks/{ident}/cancel')
def cancel(ident:str,user=Depends(actor)):
    if ident not in jobs or jobs[ident][0]!=user:raise PermissionError('任务不存在或无权限')
    future=jobs[ident][1]
    if future.cancelled():return {'status':'cancelled','error':'排队任务已取消'}
    if future.done():return {'status':'already_finished'}
    jobs[ident][2].set();future.cancel()
    return {'status':'cancellation_requested','meaning':'在下一个安全检查点中止，外部TSK调用可能需等待返回；不回滚已完成的取证记录'}
@app.get('/api/tasks/{ident}')
def status(ident:str,user=Depends(actor)):
    if ident not in jobs or jobs[ident][0]!=user: raise PermissionError('任务不存在或无权限')
    future=jobs[ident][1]
    if future.cancelled(): return {'status':'cancelled','error':'排队任务已取消'}
    if not future.done(): return {'status':'running','progress':jobs[ident][3]['progress'],'events':jobs[ident][3]['events'][-200:]}
    try: return {'status':'completed','result':future.result(),'progress':{'stage':'任务执行结束，请查看结果','percent':100,'completed':1,'total':1,'unit':'task'}}
    except Exception as error: return {'status':'failed','error':str(error)}
app.mount('/assets',StaticFiles(directory=BASE/'frontend'),name='assets')
@app.get('/')
def index(): return FileResponse(BASE/'frontend'/'index.html')
