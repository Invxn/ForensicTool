"""插件 API v1：清单驱动、显式启用。第三方 Python 插件是受信代码，不是沙箱。"""
import base64, ctypes, hashlib, importlib.util, json, os, re, shutil, sys, threading, uuid, zipfile,time
from dataclasses import dataclass
from pathlib import Path

API_VERSION=1
ID=re.compile(r'^[a-z][a-z0-9_]{1,47}$')
def valid_id(value):return isinstance(value,str) and ID.fullmatch(value) is not None

def protect(text, decrypt=False):
    """Windows DPAPI 绑定当前系统账户，密钥不以明文写入配置或返回 UI。"""
    if os.name!='nt':raise ValueError('当前密钥存储仅支持 Windows DPAPI')
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_=[('size',wintypes.DWORD),('data',ctypes.POINTER(ctypes.c_ubyte))]
    raw=base64.b64decode(text) if decrypt else text.encode('utf-8')
    buf=ctypes.create_string_buffer(raw);src=Blob(len(raw),ctypes.cast(buf,ctypes.POINTER(ctypes.c_ubyte)));out=Blob()
    fn=ctypes.windll.crypt32.CryptUnprotectData if decrypt else ctypes.windll.crypt32.CryptProtectData
    if not fn(ctypes.byref(src),None,None,None,None,1,ctypes.byref(out)):raise OSError('系统密钥保护失败')
    try:
        data=ctypes.string_at(out.data,out.size)
        return data.decode('utf-8') if decrypt else base64.b64encode(data).decode('ascii')
    finally:ctypes.windll.kernel32.LocalFree(out.data)

@dataclass
class Context:
    service: object
    actor: str
    case_id: str
    token: str
    settings: dict
    host: object
    def audit(self,action,result):
        with self.service.case_lock(self.case_id):
            self.service.case(self.case_id,self.actor).audit(action,self.case_id,result)

class PluginHost:
    def __init__(self,base,service,administrator):
        self.base=Path(base);self.service=service;self.administrator=administrator;self.lock=threading.RLock()
        self.root=self.base/'plugins';self.root.mkdir(exist_ok=True)
        self.statefile=service.root.parent/'plugins.json';self.modules={}
        self.module_stamps={}
        self.state=json.loads(self.statefile.read_text(encoding='utf-8')) if self.statefile.exists() else {}
        self._state_mtime=self.statefile.stat().st_mtime_ns if self.statefile.exists() else None
        from filelock import FileLock
        self._state_guard=FileLock(str(self.statefile)+'.lock')
    def _refresh_state(self):
        """MCP与桌面共用配置；另一个进程修改后，下次读取立即反映启停和设置。"""
        stamp=self.statefile.stat().st_mtime_ns if self.statefile.exists() else None
        if stamp!=self._state_mtime:
            self.state=json.loads(self.statefile.read_text(encoding='utf8')) if stamp is not None else {};self._state_mtime=stamp
    def manifest(self,path):
        m=json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(m,dict):raise ValueError('清单必须为对象')
        if not isinstance(m.get('name'),str) or not m['name'].strip():raise ValueError('清单缺少插件名称')
        if not isinstance(m.get('version'),str) or not re.fullmatch(r'\d+\.\d+\.\d+(?:[-+][\w.-]+)?',m['version']):raise ValueError('版本号需采用语义化版本')
        if not isinstance(m.get('capabilities',[]),list) or not all(isinstance(x,str) for x in m.get('capabilities',[])):raise ValueError('权限声明必须为字符串数组')
        if not valid_id(m.get('id')) or m.get('api_version')!=API_VERSION:raise ValueError('插件ID或API版本无效')
        minimum=m.get('min_host_version')
        if minimum is not None:
            from version import APP_VERSION
            if not isinstance(minimum,str) or not re.fullmatch(r'\d+\.\d+\.\d+',minimum):raise ValueError('min_host_version须为三段版本号')
            if tuple(map(int,minimum.split('.')))>tuple(map(int,APP_VERSION.split('.'))):raise ValueError(f'此插件需要宿主{minimum}或更新版本，当前{APP_VERSION}')
        if m.get('entry')!='plugin.py':raise ValueError('入口必须为 plugin.py')
        if not isinstance(m.get('actions'),list) or not all(isinstance(a,dict) and valid_id(a.get('id')) for a in m['actions']):raise ValueError('插件动作无效')
        if len({a['id'] for a in m['actions']})!=len(m['actions']):raise ValueError('插件动作重复')
        if not all(isinstance(a.get('label'),str) and a['label'].strip() for a in m['actions']):raise ValueError('动作缺少显示名称')
        for action in m['actions']:
            if 'agent' in action:
                from jsonschema import Draft202012Validator
                declaration=action['agent']
                if not isinstance(declaration,dict) or not isinstance(declaration.get('description'),str) or not isinstance(declaration.get('parameters'),dict):raise ValueError('agent声明需要description与parameters')
                try:Draft202012Validator.check_schema(declaration['parameters'])
                except Exception:raise ValueError('插件agent参数schema无效') from None
                if declaration['parameters'].get('type')!='object':raise ValueError('agent参数须为object schema')
        settings=m.get('settings',[])
        if not isinstance(settings,list):raise ValueError('settings 必须为数组')
        for field in settings:
            if not isinstance(field,dict) or not valid_id(field.get('id')):raise ValueError('设置字段ID无效')
            if field.get('secret') and field['id']!='api_key':raise ValueError('v1 仅支持 api_key 密钥字段')
        if len({f['id'] for f in settings})!=len(settings):raise ValueError('设置字段重复')
        return m
    def discover(self):
        result={}
        for path in sorted(self.root.glob('*/manifest.json')):
            try:
                m=self.manifest(path)
                if path.parent.name!=m['id']:continue
                result[m['id']]=m
            except (ValueError,KeyError,TypeError,OSError):continue
        return result
    def slot(self,pid,actor):
        if pid not in self.discover():raise ValueError('插件不存在')
        key=hashlib.sha256(actor.encode()).hexdigest()
        return self.state.setdefault(key,{}).setdefault(pid,{'enabled':pid=='git_snapshot','settings':{}})
    def save(self):
        temp=self.statefile.with_suffix('.tmp');temp.write_text(json.dumps(self.state,ensure_ascii=False,indent=2),encoding='utf-8');temp.replace(self.statefile)
        self._state_mtime=self.statefile.stat().st_mtime_ns
    def listing(self,actor):
        with self.lock:
            self._refresh_state()
            result=[]
            for pid,m in self.discover().items():
                settings=self.settings(pid,actor,public=True)
                if pid=='ai_assistant':
                    from ai_workbench import WorkbenchStore
                    cfg=WorkbenchStore(self.service.root.parent).get(actor,self.settings(pid,actor),True)
                    active=next(p for p in cfg['profiles'] if p['id']==cfg['active_profile'])
                    settings.update({k:active.get(k) for k in ('base_url','model','thinking_mode','key_configured')});settings['search_endpoint']=cfg['search']['endpoint']
                result.append(dict(m,settings_schema=m.get('settings',[]),enabled=self.slot(pid,actor)['enabled'],settings=settings))
            return result
    def docs(self,pid,actor):
        """读取已安装插件的包内说明书（USAGE.md / README.md），供界面"查看说明书"按钮展示。

        只读文本，不执行插件代码，不读取案件数据；插件须先安装且调用者对该插件所在案件无特殊权限要求。
        """
        with self.lock:
            m=self.discover().get(pid)
            if not m:raise ValueError('插件不存在')
            base=self.root/pid
            result={'id':pid,'name':m.get('name',''),'version':m.get('version',''),'docs':{}}
            for name in ('USAGE.md','README.md'):
                doc=base/name
                if doc.is_file() and doc.stat().st_size<=200000:
                    result['docs'][name]=doc.read_text(encoding='utf-8',errors='replace')
            return result
    def settings(self,pid,actor,public=False):
        # 清单默认值同时用于业务执行和界面展示，避免显示微调模型却实际运行另一权重。
        s={field['id']:field['default'] for field in self.discover()[pid].get('settings',[]) if 'default' in field and field['id']!='api_key'}
        s.update(self.slot(pid,actor)['settings'])
        secret=s.pop('_key',None)
        if public:s['key_configured']=bool(secret)
        elif secret:s['api_key']=protect(secret,True)
        return s
    def configure(self,pid,actor,body):
        with self.lock,self._state_guard:
            self._refresh_state()
            import copy
            m=self.discover().get(pid)
            if not m:raise ValueError('插件不存在')
            incoming=body.get('settings',{})
            if not isinstance(incoming,dict) or any(not isinstance(v,str) or len(v)>8192 for v in incoming.values()):raise ValueError('设置值必须为不超过8192字符的字符串')
            permitted={x['id'] for x in m.get('settings',[])}
            if set(incoming)-permitted:raise ValueError('设置项不在清单中')
            slot=self.slot(pid,actor);previous=copy.deepcopy(slot);updated=copy.deepcopy(slot)
            if 'enabled' in body:updated['enabled']=body['enabled'] is True
            for name,value in incoming.items():
                if name=='api_key':
                    if value:updated['settings']['_key']=protect(str(value))
                else:updated['settings'][name]=value
            if body.get('clear_key') is True:updated['settings'].pop('_key',None)
            # 先验证和加密，再提交；拒绝请求不能偷偷改变内存中的启用状态。
            slot.clear();slot.update(updated)
            try:self.save()
            except Exception:
                slot.clear();slot.update(previous);raise
            return {'saved':True,'settings':self.settings(pid,actor,True)}
    def runtime_guard(self,pid):
        if not valid_id(pid):raise ValueError('插件标识无效')
        from filelock import FileLock
        folder=self.root/'.runtime';folder.mkdir(exist_ok=True)
        return FileLock(str(folder/(pid+'.lock')))
    def execute(self,pid,action,cid,actor,token,args):
        from filelock import Timeout
        guard=self.runtime_guard(pid)
        try:guard.acquire(timeout=0)
        except Timeout:raise ValueError('该插件正在执行其他任务，请等待完成后重试') from None
        try:return self._execute(pid,action,cid,actor,token,args)
        finally:guard.release()
    def _execute(self,pid,action,cid,actor,token,args):
        self.service.access(cid,actor)
        with self.lock:
            self._refresh_state()
            m=self.discover().get(pid)
            if not m or not self.slot(pid,actor)['enabled']:raise ValueError('插件未启用')
            if action not in {a['id'] for a in m['actions']}:raise ValueError('动作未由插件声明')
            entry=self.root/pid/'plugin.py';stamp=(hashlib.sha256(entry.read_bytes()).hexdigest(),entry.stat().st_ino,(self.root/pid).stat().st_ino)
            module=self.modules.get(pid) if self.module_stamps.get(pid)==stamp else None
            if module is None:
                for name in list(sys.modules):
                    if name=='forensic_plugin_'+pid or name.startswith('forensic_plugin_'+pid+'.'):sys.modules.pop(name,None)
                spec=importlib.util.spec_from_file_location('forensic_plugin_'+pid,self.root/pid/'plugin.py',submodule_search_locations=[str(self.root/pid)])
                module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module)
                self.modules[pid]=module;self.module_stamps[pid]=stamp
            context=Context(self.service,actor,cid,token,self.settings(pid,actor),self)
        # 授权和插件启用检查在导入入口前执行；操作前后均留审计。
        context.audit('插件调用',pid+':'+action)
        from plugin_reporting import begin,write_run
        case=self.service.case(cid,actor);run=begin(case,pid,action,actor,m['version']);started=time.perf_counter()
        run['action_label']=next(a['label'] for a in m['actions'] if a['id']==action)
        try:
            result=module.execute(context,action,args)
            if not isinstance(result,dict):raise ValueError('插件必须返回JSON对象')
            try:json.dumps(result,ensure_ascii=False)
            except (TypeError,ValueError):raise ValueError('插件返回值不可JSON序列化') from None
            run.update(status='completed',result=result,seconds=round(time.perf_counter()-started,3),finished=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()))
            saved,digest=write_run(case,run)
            context.audit('插件完成',pid+':'+action+'；执行记录：'+saved.name+'；SHA-256：'+digest);return result
        except Exception as exc:
            details=str(exc)
            for secret in (context.token,context.settings.get('api_key','')):
                if secret:details=details.replace(secret,'[已隐藏]')
            run.update(status='failed',error=type(exc).__name__,error_message=details,seconds=round(time.perf_counter()-started,3),finished=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()))
            saved,digest=write_run(case,run)
            context.audit('插件失败',pid+':'+action+'；执行记录：'+saved.name+'；SHA-256：'+digest);raise
    def agent_catalog(self,actor):
        """供代理发现插件公开动作；未声明参数契约的动作不自动暴露，设置只返回脱敏值。"""
        return [dict(id=r['id'],name=r['name'],enabled=r['enabled'],description=r['description'],
                     settings_schema=[f for f in r['settings_schema'] if not f.get('secret')],
                     settings={k:v for k,v in r['settings'].items() if k!='api_key'},
                     actions=[dict(id=a['id'],label=a['label'],**a['agent']) for a in r['actions'] if 'agent' in a])
                for r in self.listing(actor) if r['id']!='ai_assistant']
    def execute_agent(self,pid,action,cid,actor,token,args):
        m=self.discover().get(pid)
        spec=next((a.get('agent') for a in (m or {}).get('actions',[]) if a['id']==action),None)
        if not spec:raise ValueError('插件动作未声明代理接口，请先补充agent.parameters')
        from ai_control import validate
        validate(args,spec['parameters'])
        return self.execute(pid,action,cid,actor,token,args)
    def uninstall(self,pid,actor):
        """移出已安装目录并清理启停配置；案件、插件产物及独立AI配置保留。"""
        if actor!=self.administrator:raise PermissionError('只有本机插件管理员可卸载插件')
        if not valid_id(pid):raise ValueError('插件标识无效')
        from filelock import Timeout
        guard=self.runtime_guard(pid)
        try:guard.acquire(timeout=0)
        except Timeout:raise ValueError('插件正在运行，无法卸载；请等待任务完成后重试') from None
        try:
            with self.lock,self._state_guard:
                self._refresh_state();manifest=self.discover().get(pid)
                if not manifest:raise ValueError('插件不存在或已经卸载')
                root=self.root.resolve();source=self.root/pid
                if source.is_symlink() or source.resolve()!=root/pid:raise ValueError('插件目录越界，拒绝卸载')
                archive=root/'.uninstalled'/uuid.uuid4().hex;destination=archive/pid
                if not destination.resolve().is_relative_to(root/'.uninstalled'):raise ValueError('卸载存档目录越界')
                archive.mkdir(parents=True)
                import copy
                previous=copy.deepcopy(self.state)
                os.replace(source,destination)
                try:
                    for slots in self.state.values():slots.pop(pid,None)
                    self.save()
                except Exception:
                    self.state=previous;os.replace(destination,source);raise
                self.modules.pop(pid,None);self.module_stamps.pop(pid,None)
                for name in list(sys.modules):
                    if name=='forensic_plugin_'+pid or name.startswith('forensic_plugin_'+pid+'.'):sys.modules.pop(name,None)
                return dict(uninstalled=pid,name=manifest['name'],backup_path=str(destination),
                            note='插件已从安装列表移除；代码存档可恢复，案件、历史产物及独立AI配置保留。重新使用请安装插件包。')
        finally:guard.release()
    def inspect(self,archive,actor):
        """只读预览插件包：校验清单、读取说明书与文件清单，不安装、不执行任何插件代码。

        安装前的"先看清楚再决定"步骤。返回的信息可直接展示给用户，
        其中 docs 为包内说明书（README.md / USAGE.md）的原文，便于审阅后再选择安装。
        """
        if actor!=self.administrator:raise PermissionError('只有本机插件管理员可预览代码插件')
        stage=self.service.root.parent/('plugin_inspect_'+uuid.uuid4().hex);stage.mkdir()
        try:
            files=[]
            with zipfile.ZipFile(archive) as z:
                infos=z.infolist()
                if len(infos)>200 or sum(x.file_size for x in infos)>10*1024*1024:
                    raise ValueError('插件包超过限制')
                for item in infos:
                    name=item.filename.replace('\\','/')
                    files.append({'name':name,'size':item.file_size})
                    target=(stage/name).resolve()
                    if not target.is_relative_to(stage.resolve()) or name.startswith('/') or ':' in name:
                        raise ValueError('拒绝越界插件路径')
                    if (item.external_attr>>16)&0o170000==0o120000:
                        raise ValueError('不允许符号链接')
                    if not item.is_dir():
                        target.parent.mkdir(parents=True,exist_ok=True)
                        with z.open(item) as source,target.open('wb') as dest:shutil.copyfileobj(source,dest)
            manifest_path=stage/'manifest.json'
            if not manifest_path.is_file():raise ValueError('插件包缺少 manifest.json')
            m=self.manifest(manifest_path)
            if not (stage/'plugin.py').is_file():raise ValueError('插件包缺少入口 plugin.py')
            docs={}
            for name in ('USAGE.md','README.md'):
                doc=stage/name
                if doc.is_file() and doc.stat().st_size<=200000:
                    docs[name]=doc.read_text(encoding='utf-8',errors='replace')
            return {
                'id':m['id'],'name':m['name'],'version':m['version'],
                'description':m.get('description',''),'capabilities':m.get('capabilities',[]),
                'actions':m.get('actions',[]),'settings_schema':m.get('settings',[]),
                'docs':docs,'files':files,'api_version':m.get('api_version'),
                'already_installed':(self.root/m['id']).exists(),
                'notes':'只读预览，尚未安装、未执行任何代码；确认后才可安装。安装后默认关闭。',
            }
        except (OSError,zipfile.BadZipFile,KeyError):
            raise ValueError('插件包无法读取、缺少清单或ZIP结构损坏') from None
        finally:
            if stage.exists():shutil.rmtree(stage)

    def install(self,archive,actor,trust=False):
        if actor!=self.administrator:raise PermissionError('只有本机插件管理员可安装代码插件')
        if trust is not True:raise ValueError('安装前必须确认信任插件代码及其权限')
        stage=self.service.root.parent/('plugin_stage_'+uuid.uuid4().hex);stage.mkdir()
        try:
            with zipfile.ZipFile(archive) as z:
                if len(z.infolist())>200 or sum(x.file_size for x in z.infolist())>10*1024*1024:raise ValueError('插件包超过限制')
                for item in z.infolist():
                    name=item.filename.replace('\\','/');target=(stage/name).resolve()
                    if not target.is_relative_to(stage.resolve()) or name.startswith('/') or ':' in name:raise ValueError('拒绝越界插件路径')
                    if (item.external_attr>>16)&0o170000==0o120000:raise ValueError('不允许符号链接')
                    if not item.is_dir():
                        target.parent.mkdir(parents=True,exist_ok=True)
                        with z.open(item) as source,target.open('wb') as dest:shutil.copyfileobj(source,dest)
            m=self.manifest(stage/'manifest.json');pid=m['id']
            if not (stage/'plugin.py').is_file():raise ValueError('缺少插件入口')
            if (self.root/pid).exists():raise ValueError('同名插件已存在，请先在开发目录维护版本')
            with self.lock,self._state_guard:
                self._refresh_state()
                shutil.move(str(stage),str(self.root/pid))
                # 第三方包安装后保持关闭，安装不执行入口代码。
                self.slot(pid,actor)['enabled']=False;self.save()
            return {'installed':pid,'enabled':False,'capabilities':m.get('capabilities',[])}
        except (OSError,zipfile.BadZipFile,KeyError):
            raise ValueError('插件包无法读取、缺少清单或ZIP结构损坏') from None
        finally:
            if stage.exists():shutil.rmtree(stage)
