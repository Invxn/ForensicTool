"""AI统一控制面：所有入口复用Service/PluginHost，不直接改原件或数据库记录。"""
import json,uuid
from pathlib import Path
from types import SimpleNamespace
from ai_workbench import configuration,LESSONS

def schema(**props):return dict(type='object',properties={k:dict(type=v) if isinstance(v,str) else v for k,v in props.items()},additionalProperties=False)
def op(label,permission,**props):return dict(label=label,permission=permission,parameters=schema(**props))
CORE={
 'summary':op('案件摘要','core.read'), 'files':op('文件查询','core.read',query='string',suffix='string',page='integer',limit='integer'),
 'index_stats':op('索引统计','core.read'),'records':op('NTFS属性与原始索引','core.read',after='integer',limit='integer',variants='boolean'),
 'record':op('原始记录详情','core.read',seq='integer'),'audit':op('审计日志','core.read'),'exports':op('已登记副本','core.read'),
 'clues':op('已登记线索','core.read'),'list_cases':op('有权案件列表','core.read'),
 'load':op('加载镜像','core.write',image='string',offset='integer'),'load_index':op('加载并建立索引','core.write',image='string',offset='integer'),
 'index':op('建立索引','core.write'),'verify':op('重算原件摘要','core.write'),'review':op('完整交付复核','core.write'),
 'export':op('导出单个文件','core.write',inode='string'),'export_batch':op('批量导出','core.write',inodes=dict(type='array',items=dict(type='string')),paths=dict(type='object')),
 'timeline':op('时间线','core.read',limit='integer'),'search_text':op('正文搜索','core.read',keyword='string'),
 'report':op('生成模板报告','core.write'),'extract_clues':op('抽取文本线索','core.write'),
 'clue':op('登记有来源线索','core.write',kind='string',value='string',source='string',locator='string'),
 'related':op('查找关联候选','core.read'),'links':op('已确认的案件关联','core.read'),
 'confirm_link':op('确认关联','case.manage',other='string',reason='string'),'revoke_link':op('撤销关联','case.manage',ident='string',reason='string'),
 'create_case':op('新建案件','case.manage',number='string',target='string',hypothesis='string'),'share':op('授权案件协作','case.manage',user='string'),
 'probe':op('只读分区探测','core.read',image='string')}
REQUIRED={'load':['image'],'load_index':['image'],'export':['inode'],'export_batch':['inodes'],'search_text':['keyword'],'clue':['kind','value','source','locator'],'record':['seq'],'confirm_link':['other','reason'],'revoke_link':['ident','reason'],'create_case':['number','target'],'share':['user'],'probe':['image']}
for key,fields in REQUIRED.items():CORE[key]['parameters']['required']=fields

def check(context,permission,cid=None):
    cfg=configuration(context)
    if permission not in cfg['permissions']:raise PermissionError('AI配置未开放权限：'+permission)
    target=cid or context.case_id
    if cfg['case_scope']=='current' and target!=context.case_id:raise PermissionError('AI配置仅允许当前案件')
    context.service.access(target,context.actor);return target

def catalog(context):
    cfg=configuration(context)
    return dict(case_scope=cfg['case_scope'],operations=[dict(id=k,**v) for k,v in CORE.items() if v['permission'] in cfg['permissions']],note='这是本体实际功能目录；签名、模型报告、音视频等通过plugin_catalog/plugin_execute。无任意命令执行或修改原件入口。')

def validate(args,spec):
    from jsonschema import Draft202012Validator
    if not isinstance(args,dict):raise ValueError('调用参数须为对象')
    errors=list(Draft202012Validator(spec).iter_errors(args))
    if errors:raise ValueError('参数与插件/本体接口不符：'+errors[0].message[:240])

def execute(context,operation,args,cid=None):
    spec=CORE.get(operation)
    if not spec:raise ValueError('未知本体操作，请先读取software_catalog')
    target=check(context,spec['permission'],cid);validate(args,spec['parameters']);s=context.service;a=context.actor
    context.audit('AI本体操作',operation+'；目标案件'+target)
    if operation in ('load','load_index','index','verify','review','export','export_batch','timeline','audit','search_text'):return s.operate(target,a,operation,**args)
    if operation=='summary':
        c=s.case(target,a);return dict(number=c.meta['number'],evidence=c.meta.get('evidence'),exports=len(c.meta['exports']),index_stats=s.index_stats(target,a))
    if operation in ('files','records','record','clue'):return getattr(s,operation)(target,a,**args)
    if operation in ('related','links') and configuration(context)['case_scope']=='current':
        raise PermissionError('关联查询涉及其他案件，请先开放账户有权案件范围')
    if operation in ('index_stats','related','links','report','extract_clues'):return getattr(s,operation)(target,a)
    if operation=='clues':
        with s.db() as db:return dict(items=[dict(r) for r in db.execute('SELECT * FROM clues WHERE case_id=?',(target,))])
    if operation=='exports':return dict(items=s.case(target,a).meta['exports'])
    if operation=='list_cases':
        rows=s.list_cases(a);return dict(items=rows if configuration(context)['case_scope']=='authorized' else [r for r in rows if r['id']==context.case_id])
    if operation=='create_case':
        if configuration(context)['case_scope']!='authorized':raise PermissionError('新建案件需要“账户有权案件”范围')
        return dict(case_id=s.create(args['number'],a,args['target'],args.get('hypothesis','')))
    if operation=='confirm_link':
        check(context,'case.manage',args['other']);return dict(id=s.confirm_link(target,args['other'],a,args['reason']))
    if operation=='revoke_link':return s.revoke_link(target,args['ident'],a,args['reason'])
    if operation=='share':s.share(target,a,args['user']);return dict(shared=True,user=args['user'])
    if operation=='probe':
        from partitions import probe
        return probe(Path(args['image']).resolve(),s.tsk)

def plugins(context):
    check(context,'plugin.read');rows=context.host.agent_catalog(context.actor)
    return dict(plugins=rows,note='仅调用声明agent.parameters的动作；未启用的插件需先通过plugin_manage启用。AI代理不能递归调用AI代理自身。')

def invoke(context,pid,action,args,cid=None):
    target=check(context,'plugin.run',cid)
    if pid=='ai_assistant':raise ValueError('禁止代理递归调用AI自身，请使用教学资料工具或独立问答功能')
    return context.host.execute_agent(pid,action,target,context.actor,context.token,args)

def manage(context,operation,args):
    check(context,'plugin.manage')
    if args.get('plugin_id')=='ai_assistant':raise PermissionError('AI自身模型、密钥和权限只能在独立配置页由用户修改')
    h=context.host;a=context.actor
    if operation=='configure':return h.configure(args['plugin_id'],a,args.get('body',{}))
    if operation=='docs':return h.docs(args['plugin_id'],a)
    if operation=='inspect':return h.inspect(args['archive'],a)
    if operation=='install':return h.install(args['archive'],a,args.get('trust') is True)
    if operation=='uninstall':return h.uninstall(args['plugin_id'],a)
    raise ValueError('插件管理操作只支持configure/docs/inspect/install/uninstall')

def learning(context,lesson_id='',completed=None):
    with context.service.case_lock(context.case_id):return _learning(context,lesson_id,completed)
def _learning(context,lesson_id='',completed=None):
    check(context,'teaching');case=context.service.case(context.case_id,context.actor)
    folder=case.path/'plugin_outputs/ai_assistant';folder.mkdir(parents=True,exist_ok=True)
    path=folder/('learning_'+__import__('hashlib').sha256(context.actor.encode()).hexdigest()[:16]+'.json')
    data=json.loads(path.read_text(encoding='utf8')) if path.exists() else {}
    if lesson_id and lesson_id not in {r['id'] for r in LESSONS}:raise ValueError('课程标识不存在')
    if completed is not None:
        if type(completed) is not bool or not lesson_id:raise ValueError('请提供课程和布尔完成状态')
        from legacy_core import now
        data[lesson_id]=dict(completed=completed,updated=now(),method='用户自评')
        temp=path.with_suffix('.'+uuid.uuid4().hex+'.tmp');temp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8');temp.replace(path)
        context.audit('学习进度登记',lesson_id+'；用户自评'+str(completed))
    return dict(lessons=[r for r in LESSONS if not lesson_id or r['id']==lesson_id],progress=data,note='进度为学习者自评，不是软件自动认证。')
