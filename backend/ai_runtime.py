"""AI 插件运行时：OpenAI-compatible Chat Completions + 真实 MCP stdio。"""
import asyncio,json,os,sys,uuid
from pathlib import Path
from urllib.parse import urlsplit
import httpx
from legacy_core import check_cancelled

SAFE_TOOLS={'search_evidence','verify_case','get_timeline','get_audit_log','get_analysis_context','generate_report_draft'}
TOOL_PERMISSIONS={'search_evidence':'core.read','verify_case':'core.write','get_timeline':'core.read','get_audit_log':'core.read','get_analysis_context':'core.read','generate_report_draft':'core.write', 'software_help':'teaching','read_tool_result':'core.read', 'media_capabilities':'core.read','analyze_media':'core.write',
 'software_catalog':'core.read','software_execute':None,'plugin_catalog':'plugin.read','plugin_execute':'plugin.run','plugin_manage':'plugin.manage','web_search':'network.search','learning_material':'teaching'}
SAFE_TOOLS.update(TOOL_PERMISSIONS)
def scrub(value):
    """工具参数留档不保留凭据；模型请求会话与审计产物分开处理。"""
    if isinstance(value,dict):return {k:('[已隐藏凭据]' if k.lower() in ('api_key','token','password','authorization','_key') else scrub(v)) for k,v in value.items()}
    if isinstance(value,list):return [scrub(v) for v in value]
    return value

def model_options(settings):
    url=str(settings.get('base_url','')).rstrip('/');model=str(settings.get('model','')).strip()
    parsed=urlsplit(url)
    if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError('模型地址需为不含凭据、查询或片段的 HTTP(S) API 根地址，例如 http://127.0.0.1:11434/v1')
    if parsed.scheme=='http' and parsed.hostname not in ('127.0.0.1','localhost','::1'):raise ValueError('远程模型必须使用 HTTPS；本机模型可以使用 HTTP')
    if not model:raise ValueError('请先配置模型名')
    key=str(settings.get('api_key','')).strip()
    if parsed.hostname=='api.deepseek.com' and not key:raise ValueError('尚未填写DeepSeek密钥；请到插件中心打开AI配置，输入并保存密钥。离线自检和资料整理不需要密钥。')
    return url,model,key

class OutputLengthError(ValueError):
    """明确区分模型截断与网络、权限、取消等错误；截断内容不能成为工具参数或正式结论。"""

def completion(settings,messages,tools=None,json_mode=False):
    from task_feedback import report
    options=dict(settings);request=list(messages);initial=int(settings.get('max_tokens',4096))
    enabled=settings.get('output_recovery',True)
    official=urlsplit(str(settings.get('base_url',''))).hostname=='api.deepseek.com'
    cap=max(initial,int(settings.get('recovery_max_tokens',16384 if official else initial)))
    cap=min(32768,cap)
    for attempt in range(3 if enabled else 1):
        check_cancelled()
        try:
            result=_completion_once(options,request,tools,json_mode)
            result['_output_recovery']=dict(attempts=attempt,max_tokens=options.get('max_tokens',initial))
            return result
        except OutputLengthError:
            if not enabled or attempt==2:raise
            options['max_tokens']=min(cap,max(initial,int(options.get('max_tokens',initial))*2))
            request=[dict(m) for m in messages]
            note='\n本次重新生成上一条被截断的回复。禁止重放已执行的操作；需要工具时每轮最多3次调用，参数只包含必要定位字段。最终报告只返回完整有效的JSON，摘要控制在400字内，每个发现不超过180字，先保留关键事实和来源编号，不复写HTML、整份审计、文件清单、OCR全文或插件原始JSON，这些已由本地附录完整保存。'
            if request and request[0].get('role')=='system':request[0]['content']=str(request[0].get('content',''))+note
            else:request.insert(0,dict(role='system',content=note))
            report('模型输出较长，正在自动恢复',detail='第'+str(attempt+1)+'次；输出预算 '+str(options['max_tokens'])+' tokens；已完成取证步骤不重跑')

def _completion_once(settings,messages,tools=None,json_mode=False):
    check_cancelled();url,model,key=model_options(settings)
    body={'model':model,'messages':messages,'max_tokens':int(settings.get('max_tokens',4096)),
          'temperature':float(settings.get('temperature',0.2)),'top_p':float(settings.get('top_p',1.0))}
    extra=settings.get('extra_body',{})
    if isinstance(extra,dict):body.update({k:v for k,v in extra.items() if k not in body and k not in ('tools','tool_choice','stream','response_format','thinking')})
    if urlsplit(url).hostname=='api.deepseek.com':
        mode=str(settings.get('thinking_mode','disabled'))
        if mode not in ('enabled','disabled'):raise ValueError('深度思考模式请填写enabled或disabled')
        # DeepSeek目前默认启用思考；默认显式关闭，降低等待时间并留足正文输出。
        body['thinking']={'type':mode}
    if tools:
        if settings.get('supports_tools') is False:raise ValueError('所选模型已关闭工具调用能力，请在独立AI配置页开启或换模型')
        body.update(tools=tools,tool_choice='auto')
    if json_mode and settings.get('supports_json',True):body['response_format']={'type':'json_object'}
    headers={'Authorization':'Bearer '+key} if key else {}
    # 禁用环境代理，避免把案件数据意外送给系统代理；禁止HTTP跳转到另一服务。
    try:
        from task_feedback import report
        report('等待模型响应',detail=model+'；正在请求已授权的文本/工具内容，不上传整份镜像')
        with httpx.Client(trust_env=False,timeout=int(settings.get('timeout',90)),follow_redirects=False) as client:
            response=client.post(url+'/chat/completions',headers=headers,json=body)
            if response.status_code!=200:
                explanations={401:'密钥无效或未正确保存',402:'账户余额不足',403:'当前密钥或账户没有访问权限',404:'接口地址或模型名称不正确',429:'请求过于频繁，请稍后重试',500:'模型服务暂时异常',503:'模型服务繁忙'}
                raise ValueError(f'模型请求失败，HTTP {response.status_code}：'+explanations.get(response.status_code,'请核对服务配置')+'。响应体不写入界面或日志。')
            raw=response.json()
        check_cancelled();choice=raw['choices'][0]
        if choice.get('finish_reason')=='length':raise OutputLengthError('模型输出达到长度上限；自动恢复后仍未返回完整结果，已保留完成的取证记录')
        message=choice['message']
        if not isinstance(message,dict) or not (str(message.get('content') or '').strip() or message.get('tool_calls')):
            raise ValueError('模型返回空白内容，未保存为分析结论；请缩小范围或关闭深度思考后重试')
        usage=raw.get('usage') or {}
        message['_usage']={k:usage[k] for k in ('prompt_tokens','completion_tokens','total_tokens') if isinstance(usage.get(k),int)}
        report('模型响应已接收',detail='准备检查输出格式和来源引用')
        return message
    except httpx.TimeoutException:raise ValueError('模型等待超过配置的超时上限；请稍后重试、缩小材料范围或关闭深度思考') from None
    except (httpx.HTTPError,KeyError,IndexError,TypeError,json.JSONDecodeError):raise ValueError('模型连接或响应结构异常，请检查地址、模型名和服务状态') from None

def narrative(evidence,hypothesis,settings,consent):
    if consent is not True:raise ValueError('未授权向配置的模型发送线索与案情判断')
    from ai_workbench import prompt
    message=completion(settings,[{'role':'system','content':prompt(settings,'report')},
        {'role':'user','content':json.dumps({'hypothesis':hypothesis,'evidence':evidence},ensure_ascii=False)}],json_mode=True)
    try:parsed=json.loads(message.get('content') or '{}')
    except json.JSONDecodeError:raise ValueError('模型报告不是可解析的JSON，未保存为报告') from None
    if not isinstance(parsed,dict):raise ValueError('模型报告必须是JSON对象，未保存为报告')
    claims=parsed.get('claims')
    if not isinstance(claims,list) or not claims or len(claims)>100:raise ValueError('模型未返回有效证据断言')
    ids={r['id'] for r in evidence}
    for claim in claims:
        if not isinstance(claim,dict) or claim.get('category') not in ('fact','inference') or not isinstance(claim.get('text'),str):raise ValueError('模型断言格式无效')
        refs=claim.get('evidence_ids')
        if not isinstance(refs,list) or not refs or not all(isinstance(x,str) for x in refs) or not set(refs)<=ids:raise ValueError('模型引用缺失或不存在，拒绝保存')
    import hashlib
    return {'draft':parsed,'model':settings['model'],'input_sha256':hashlib.sha256(json.dumps(evidence,ensure_ascii=False,sort_keys=True).encode()).hexdigest(),
        'requires_human_review':True,'limitation':'引用存在不代表事实支持成立，必须人工核对'}

def exception_details(exc,secrets=()):
    """保留ExceptionGroup叶异常，隐藏连接凭据，不把笼统TaskGroup提示当根因。"""
    rows=[]
    def visit(error):
        if isinstance(error,BaseExceptionGroup):
            for child in error.exceptions:visit(child)
        else:
            text=str(error)
            for secret in secrets:
                if isinstance(secret,str) and len(secret)>6:text=text.replace(secret,'[已隐藏凭据]')
            rows.append(dict(type=type(error).__name__,message=text[:700]))
    visit(exc)
    return rows

async def agent(context,args):
    if args.get('consent') is not True:raise ValueError('未授权发送当前案件查询结果给模型')
    question=str(args.get('prompt','')).strip()
    if not question or len(question)>12000:raise ValueError('请输入不超过12000字的分析问题')
    chosen=set(args.get('tools') or [])
    if not chosen or not chosen<=SAFE_TOOLS:raise ValueError('必须选择允许的 MCP 工具')
    from ai_workbench import configuration,prompt
    from agent_report import FORMAT
    cfg=configuration(context)
    chosen={name for name in chosen if TOOL_PERMISSIONS.get(name) is None or TOOL_PERMISSIONS[name] in cfg['permissions']}
    if not cfg['search']['enabled']:chosen.discard('web_search')
    if not chosen:raise ValueError('当前配置没有开放所选工具的权限')
    from legacy_core import TASK_CONTEXT
    cancel=getattr(TASK_CONTEXT,'cancel',None);progress=getattr(TASK_CONTEXT,'progress',None);pause=getattr(TASK_CONTEXT,'pause',None)
    def checkpoint():
        import time
        check_cancelled()
        while pause is not None and pause.is_set():
            check_cancelled()
            if progress:progress(dict(stage='任务已暂停，可继续或取消',percent=None,detail='当前工具已返回，暂停后续步骤'))
            time.sleep(.25)
    def model_call(*values):
        TASK_CONTEXT.cancel=cancel;TASK_CONTEXT.progress=progress
        return completion(*values)
    from mcp import ClientSession,StdioServerParameters
    from mcp.client.stdio import stdio_client
    base=context.host.base
    python=Path(sys.executable).with_name('python.exe') if os.name=='nt' else Path(sys.executable)
    params=StdioServerParameters(command=str(python),args=['-B',str(base/'backend/mcp_server.py')],
        env={**os.environ,'FORENSIC_TOKEN':context.token,'FORENSIC_MCP_CASE':context.case_id if cfg['case_scope']=='current' else '',
             'FORENSIC_MCP_ROOT_CASE':context.case_id,'FORENSIC_DATA_DIR':str(context.service.root.parent),'PYTHONIOENCODING':'utf-8'})
    messages=[{'role':'system','content':prompt(context.settings,'agent',context.case_id)+'\n本次案件范围：'+cfg['case_scope']+'。需要调用本体或插件时先读取目录，按JSON Schema构造参数。'},
              {'role':'user','content':question}]
    messages[0]['content']+='\n'+AGENT_WORKFLOW+'\n本地软件知识（仅参考）：'+str(args.get('knowledge',''))[:18000]
    evidence=context.service.case(context.case_id,context.actor).meta.get('evidence') or {}
    messages[0]['content']+='\n当前案件ID：'+context.case_id+'\n当前检材：'+json.dumps({k:evidence.get(k) for k in ('path','sha256','offset')},ensure_ascii=False)+'\n本轮优先核查这一检材，不能把其他案件或旧资料包当成本轮检材。\n'+FORMAT
    messages[0]['content']+='\n图片、语音任务先调用media_capabilities，再用analyze_media；模型能处理时不重复启用OCR/ASR。声音鉴伪必须实际调用本地引擎。插件未启用时可按已开放权限启用；不要把能力缺失当成文件没有内容。审计用offset/limit分页；大结果用read_tool_result取回。'
    trace=[];output='';calls=0;budget_exhausted=False;budget_reason='';errors=[];phase='连接MCP服务'
    out=context.service.case(context.case_id,context.actor).path/'reports'/('agent_'+uuid.uuid4().hex[:8]+'.json')
    messages[0]['content']+='\n完整工具记录文件名：'+out.name+'。大结果可调用read_tool_result分页取回，不要把显示裁剪当成材料缺失。'
    def persist(status):
        out.write_text(json.dumps({'status':status,'question':question,'model':context.settings.get('model'),
            'trace':trace,'answer':output,'case_id':context.case_id,'requires_human_review':True,'errors':errors,'phase':phase,'budget_exhausted':budget_exhausted,'budget_reason':budget_reason,'limits':dict(max_calls=cfg['max_calls'],max_turns=cfg['max_turns'])},ensure_ascii=False,indent=2),encoding='utf-8')
    try:
        # 使用现有 MCP 的真实握手与调用，不把直接调用业务函数冒充 MCP。
        with (context.service.root.parent/'mcp-agent.log').open('a',encoding='utf-8') as log:
            async with stdio_client(params,errlog=log) as (read,write):
                async with ClientSession(read,write,read_timeout_seconds=max(90,int(context.settings.get('timeout',90)))) as session:
                    await session.initialize();available=(await session.list_tools()).tools
                    tools=[{'type':'function','function':{'name':t.name,'description':t.description or '', 'parameters':t.input_schema}} for t in available if t.name in chosen]
                    for turn in range(cfg['max_turns']):
                        if calls>=cfg['max_calls']:
                            budget_exhausted=True;budget_reason='达到本轮工具调用上限（'+str(cfg['max_calls'])+'次）';break
                        checkpoint()
                        from task_feedback import report
                        report('代理规划与判断',detail=f'第{turn+1}轮；已完成{len(trace)}次工具调用')
                        phase='等待模型规划';msg=await asyncio.to_thread(model_call,context.settings,messages,tools)
                        checkpoint()
                        assistant={'role':'assistant','content':msg.get('content')}
                        if msg.get('tool_calls'):assistant['tool_calls']=msg['tool_calls']
                        # DeepSeek思考模式的工具循环要求原样回传此字段；仅在请求会话内保留，不将思考链写入产物。
                        if 'reasoning_content' in msg:assistant['reasoning_content']=msg['reasoning_content']
                        messages.append(assistant)
                        if not msg.get('tool_calls'):
                            output=msg.get('content') or '模型未返回分析文字。';break
                        for call in msg['tool_calls']:
                            if calls>=cfg['max_calls']:
                                budget_exhausted=True;budget_reason='达到本轮工具调用上限（'+str(cfg['max_calls'])+'次）';break
                            calls+=1
                            name=call['function']['name'];arguments=json.loads(call['function']['arguments'])
                            if name not in chosen:raise PermissionError('拒绝未勾选的工具')
                            target=arguments.get('case_id')
                            if cfg['case_scope']=='current' and target!=context.case_id:raise PermissionError('当前设置不允许跨案件调用')
                            context.service.access(target,context.actor)
                            checkpoint()
                            report('正在执行取证步骤',detail=name+' · '+json.dumps(scrub(arguments),ensure_ascii=False)[:500])
                            phase='执行工具：'+name;result=await session.call_tool(name,arguments)
                            content=json.dumps([c.model_dump(mode='json') for c in result.content],ensure_ascii=False)
                            full_content=content
                            from agent_context import model_view
                            content,clipped=model_view(full_content,'T%03d'%(len(trace)+1))
                            trace.append({'id':'T%03d'%(len(trace)+1),'tool':name,'arguments':scrub(arguments),'is_error':result.is_error,'truncated':clipped,'result':full_content})
                            report('取证步骤失败' if result.is_error else '取证步骤完成',detail=name+'；'+('请根据错误调整方案' if result.is_error else '结果已记录'))
                            context.audit('AI MCP 调用',name+'；'+('失败' if result.is_error else '完成'));persist('running')
                            checkpoint()
                            messages.append({'role':'tool','tool_call_id':call['id'],'content':content})
                        if budget_exhausted:break
                    else:
                        budget_exhausted=True;budget_reason='达到本轮模型轮次上限（'+str(cfg['max_turns'])+'轮）'
        if budget_exhausted:
            # 在MCP上下文正常退出后收束，不抛预算异常，也不执行多余工具或重放写操作。
            checkpoint();phase='整理阶段报告'
            from task_feedback import report
            report('正在整理阶段报告',detail=budget_reason+'；已完成结果保留，可继续补充分析')
            from agent_context import model_view
            index=[dict(id=t['id'],tool=t['tool'],arguments=t['arguments'],is_error=t['is_error'],result=model_view(t['result'],t['id'],5000)[0]) for t in trace]
            final=await asyncio.to_thread(model_call,context.settings,[dict(role='system',content=FORMAT+'\n本轮因配置的调用预算结束。只依据实际成功工具内容生成阶段报告，summary简要说明已覆盖范围，followups列出尚需处理的具体材料；不能声称已完成全部委托。'),dict(role='user',content=json.dumps(dict(question=question,stop_reason=budget_reason,tool_index=index),ensure_ascii=False))],None,True)
            output=final.get('content') or ''
        phase='保存报告';persist('partial' if budget_exhausted else 'completed')
    except Exception as exc:
        errors=exception_details(exc,(context.token,context.settings.get('api_key','')));reason='；'.join(x['type']+'：'+x['message'] for x in errors)[:1000]
        from agent_context import length_error
        if length_error(exc) and any(not t['is_error'] for t in trace):
            budget_exhausted=True;budget_reason='模型输出多次达到长度上限，已保存取证结果与阶段报告';phase='保存阶段报告'
            output=json.dumps(dict(title='案件取证阶段报告',summary='已完成'+str(len(trace))+'次工具调用。已有插件结果和证据来源见下方附录；本轮综合分析尚未完成。',findings=[],timeline=[],entities=[],followups=['在已有取证结果基础上继续归纳案件经过。']),ensure_ascii=False)
            persist('partial')
        else:
            output='执行中止，已完成的调用记录保留；本轮没有完整分析结论。';persist('failed')
            raise RuntimeError('AI代理未完成：'+reason+'；已完成步骤不回滚。调用记录：'+str(out)) from None
    from agent_report import save,parse
    data=save(output,context,trace,out)
    if data.get('report_status')!='ready' and args.get('structured',True):
        try:
            report('正在整理案件报告',detail='校正固定字段与来源编号')
            fixed=await asyncio.to_thread(model_call,context.settings,[dict(role='system',content=FORMAT),dict(role='user',content=json.dumps(dict(original=output,tool_index=[dict(id=t['id'],tool=t['tool'],result=t['result'][:5000]) for t in trace]),ensure_ascii=False))],None,True)
            candidate=fixed.get('content') or ''
            data=save(candidate,context,trace,out)
            if data.get('report_status')=='ready':output=candidate
        except OutputLengthError:
            budget_exhausted=True;budget_reason='模型输出多次达到长度上限，已保存取证结果与阶段报告'
            output=json.dumps(dict(title='案件取证阶段报告',summary='已完成'+str(len(trace))+'次工具调用。已有插件结果和证据来源见下方附录；本轮综合分析尚未完成。',findings=[],timeline=[],entities=[],followups=['在已有取证结果基础上继续归纳案件经过。']),ensure_ascii=False)
            data=save(output,context,trace,out)
        except Exception:pass
    persist('partial' if budget_exhausted else 'completed')
    if data.get('report'):
        answer=data['report']['summary']
    else:answer=output
    return dict(answer=answer,trace=trace,path=str(out),requires_human_review=True,evidence=evidence,budget_exhausted=budget_exhausted,budget_reason=budget_reason,completion_status='partial' if budget_exhausted else 'complete',**data)

AGENT_WORKFLOW='你负责连续完成用户委托的取证任务。先获取当前案件摘要和本体/插件目录，检查已有产物，避免重复全盘哈希和索引。先用简短文字说明目标与步骤，再实际调用工具，不能仅给用户操作教程后结束。按需依次加载、选择分区、索引、筛选、导出、插件分析、整理线索、复核和报告；依据真实返回选择下一步。不要假定插件已启用或引擎可用，先检查契约与状态。查询结果分页或截断时继续获取，不能称已检查全盘。遇到工具失败先查原因，调整参数或采用可用替代路线，同一失败不盲目重试。报告每项关键发现的来源、已完成步骤、失败/跳过及原因、产物位置和未能核查的内容。只有工具成功返回才算完成；最终回答前核对用户要求是否全部覆盖。'
