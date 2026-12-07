"""自带 AI 插件，网络调用只在用户授权动作后发生。"""
import asyncio
from ai_runtime import completion,agent,model_options

def execute(context,action,args):
    from ai_workbench import model_settings
    context.settings=model_settings(context)
    if action=='engine_status':
        import importlib.util
        settings=context.settings
        valid=True
        diagnostic='地址、模型与必需密钥已填写。'
        try:model_options(settings)
        except ValueError as exc:valid=False;diagnostic=str(exc)
        return {'items':[
            dict(name='模型配置',ready=valid,detail=diagnostic+' 此项未发出网络请求。'),
            dict(name='离线资料整理',ready=True,detail='可先选择文档生成资料包、预览来源，无需模型密钥。'),
            dict(name='MCP客户端依赖',ready=importlib.util.find_spec('mcp') is not None,detail='代理使用当前案件白名单工具；依赖存在不代表模型已通过工具调用测试。')],
            'note':'此处检查配置与本机依赖，不代表远端服务连接成功。填写密钥并保存后，点击“测试模型连接”。'}
    if action=='list_sources':
        from ai_evidence import sources
        return sources(context)
    if action=='prepare_context':
        from ai_evidence import prepare
        return prepare(context,args)
    if action=='qa_history':
        from ai_evidence import history
        return history(context)
    if action=='learning_status':
        from ai_control import learning
        return learning(context,args.get('lesson_id',''),args.get('completed'))
    if action=='web_search':
        if args.get('consent') is not True:raise ValueError('请授权本次搜索查询词发送')
        from ai_web import search
        return search(context,args.get('prompt',''))
    model_options(context.settings)
    if action=='test_connection':
        result=completion(context.settings,[{'role':'user','content':'仅回复：连接成功。本次是无案件数据的连通性测试。'}])
        return {'ok':True,'connected':True,'model':context.settings['model'],'message':result.get('content',''),'note':'仅验证文本接口；MCP代理还要求模型支持工具调用。'}
    if args.get('consent') is not True:raise ValueError('请先授权本次发送范围')
    if action=='report_draft':
        return context.service.report(context.case_id,context.actor,use_model=True,consent=True,model_settings=context.settings)
    if action=='agent_analyze':return asyncio.run(agent(context,args))
    if action=='evidence_qa':
        from ai_evidence import question
        return question(context,args)
    if action=='tutor':
        from ai_workbench import prompt
        from ai_control import learning
        import json,uuid
        from legacy_core import now
        question=str(args.get('prompt','')).strip()
        if not 1<=len(question)<=6000:raise ValueError('教学问题须为1至6000字')
        materials=learning(context)
        info=context.service.access(context.case_id,context.actor)
        answer=completion(context.settings,[dict(role='system',content=prompt(context.settings,'tutor')),dict(role='user',content=json.dumps(dict(question=question,course=materials,case_hypothesis=info['hypothesis']),ensure_ascii=False))])
        result=dict(question=question,answer=answer['content'],model=context.settings['model'],created=now(),note='教学回答未执行本体操作；课程进度为用户自评。')
        folder=context.service.case(context.case_id,context.actor).path/'plugin_outputs/ai_assistant';folder.mkdir(parents=True,exist_ok=True)
        path=folder/('lesson_'+uuid.uuid4().hex[:12]+'.json');result['path']=str(path);path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
        context.audit('AI教学',question[:100]);return result
    raise ValueError('未知 AI 插件动作')
