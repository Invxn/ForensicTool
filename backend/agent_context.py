"""模型会话使用有来源的紧凑视图；完整工具结果始终保留在本地调用记录。"""
import json

def model_view(raw,ref,limit=24000):
    changed=False
    def slim(v):
        nonlocal changed
        if isinstance(v,dict):
            out={}
            for k,value in v.items():
                if k in ('report_html','plugin_snapshot'):
                    changed=True;out[k]='完整内容已保存到本地报告/插件快照，勿在最终回答重复输出。';continue
                if k=='text' and isinstance(value,str):
                    try:value=json.loads(value)
                    except (ValueError,TypeError):pass
                if k=='text' and isinstance(value,str) and (str(v.get('path','')).endswith(('.md','.html')) or 'report_path' in v):
                    changed=True;out[k]=value[:1800]+'\n[报告正文另存，完整内容可按工具引用分页读取]';continue
                out[k]=slim(value)
            return out
        if isinstance(v,list):return [slim(x) for x in v]
        if isinstance(v,str) and len(v)>12000:
            changed=True;return v[:12000]+' [长字段已裁剪，按引用分页读取全文]'
        return v
    try:value=slim(json.loads(raw));text=json.dumps(value,ensure_ascii=False)
    except (ValueError,TypeError):text=raw
    if len(text)>limit:changed=True;text=text[:limit-500]
    if changed:text=json.dumps(dict(ref=ref,display_compacted=True,content=text,complete_result='完整记录已保存在本地。需要具体正文时用read_tool_result按ref分页读取；裁剪不表示证据缺失。'),ensure_ascii=False)
    return text,changed

def length_error(exc):
    from ai_runtime import OutputLengthError
    if isinstance(exc,BaseExceptionGroup):return any(length_error(child) for child in exc.exceptions)
    return isinstance(exc,OutputLengthError)
