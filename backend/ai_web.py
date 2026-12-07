"""独立公开资料搜索接口；可与本体MCP工具并用，不冒充原始证据。"""
import json,uuid
from urllib.parse import urlsplit
import httpx
from ai_workbench import configuration
from ai_control import check

def _search(context,query,help_mode=False):
    config=configuration(context);settings=config['search']
    if help_mode:
        if 'network.search' not in config['permissions']:raise PermissionError('AI配置未开放联网检索权限')
        if context.case_id:context.service.access(context.case_id,context.actor)
    else:check(context,'network.search')
    if not settings['enabled']:raise ValueError('联网搜索尚未启用，请到AI独立配置页设置搜索服务')
    query=str(query).strip()
    if not 1<=len(query)<=128:raise ValueError('搜索问题须为1至128字；不要填入整份案情或密钥')
    key=settings.get('api_key','')
    if settings['provider']=='deepseek' and not key:
        p=next((p for p in config['profiles'] if p['provider']=='deepseek'),{})
        if urlsplit(settings['endpoint']).hostname=='api.deepseek.com':key=p.get('api_key','')
    if not key:raise ValueError('请填写搜索密钥；DeepSeek官方搜索可复用DeepSeek配置中的密钥')
    body=dict(query=query)
    if settings['provider']=='deepseek':body.update(count=min(50,max(settings['count'],10)),need_content=settings['need_content'])
    else:body.update(max_results=settings['count'],search_depth=settings['depth'],include_domains=settings['include_domains'],exclude_domains=settings['exclude_domains'],include_raw_content=settings['need_content'],include_answer=False)
    from task_feedback import report
    from legacy_core import check_cancelled,now
    check_cancelled();report('联网检索公开资料',detail=settings['provider']+'；只发送本次查询词')
    try:
        with httpx.Client(timeout=45,trust_env=False,follow_redirects=False) as client:
            r=client.post(settings['endpoint'],headers={'Authorization':'Bearer '+key},json=body)
            if r.status_code!=200:raise ValueError(f'搜索接口失败HTTP {r.status_code}，请检查搜索地址、权限和余额')
            raw=r.json()
        rows=raw.get('results',[])
        if not isinstance(rows,list):raise ValueError('搜索接口返回结构异常')
    except httpx.HTTPError:raise ValueError('搜索接口连接失败或等待超过45秒') from None
    except (json.JSONDecodeError,AttributeError):raise ValueError('搜索接口未返回有效JSON对象') from None
    check_cancelled();items=[]
    def matches(host,domains):return any(host==d.lower() or host.endswith('.'+d.lower()) for d in domains)
    for row in rows:
        if not isinstance(row,dict):continue
        url=str(row.get('url',''));p=urlsplit(url)
        if p.scheme not in ('http','https') or not p.hostname or p.username or p.password:continue
        if settings['include_domains'] and not matches(p.hostname,settings['include_domains']):continue
        if matches(p.hostname,settings['exclude_domains']):continue
        items.append(dict(id=f'W{len(items)+1:02}',title=str(row.get('title',''))[:300],url=url[:2000],snippet=str(row.get('summary') or row.get('snippet') or row.get('content') or '')[:2400],date=row.get('date') or row.get('published_date'),kind='external_reference'))
        if len(items)>=settings['count']:break
    result=dict(query=query,provider=settings['provider'],created=now(),items=items,count=len(items),received=len(rows),note='公开网页仅作外部参考，不能代替镜像证据；域名条件在返回结果上再次过滤，命中数可能少于配置。')
    if help_mode:
        import hashlib
        folder=context.service.root.parent/'assistant_search'/hashlib.sha256(context.actor.encode()).hexdigest()[:20]
    else:folder=context.service.case(context.case_id,context.actor).path/'plugin_outputs/ai_assistant'
    folder.mkdir(parents=True,exist_ok=True)
    path=folder/('search_'+uuid.uuid4().hex[:12]+'.json');result['path']=str(path);path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    if not help_mode:context.audit('AI联网检索',settings['provider']+'；'+str(len(items))+'条；查询'+query)
    return result

def search(context,query):return _search(context,query)
def search_help(context,query):return _search(context,query,help_mode=True)
