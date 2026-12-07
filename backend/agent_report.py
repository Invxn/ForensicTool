"""代理JSON契约、引用校验与本地报告排版；业务校验不写成反复的正文口号。"""
import json,html,re
from pathlib import Path
from jsonschema import Draft202012Validator

def record(properties,required):return dict(type='object',properties=properties,required=required,additionalProperties=False)
TEXT=dict(type='string',maxLength=12000)
REFS=dict(type='array',items=dict(type='string',pattern=r'^T\d{3,}$'),minItems=1,maxItems=30)
SCHEMA=record(dict(title=TEXT,summary=TEXT,
    findings=dict(type='array',maxItems=60,items=record(dict(title=TEXT,detail=TEXT,category=dict(enum=['fact','inference']),refs=REFS),['title','detail','category','refs'])),
    timeline=dict(type='array',maxItems=100,items=record(dict(time=TEXT,event=TEXT,refs=REFS),['time','event','refs'])),
    entities=dict(type='array',maxItems=60,items=record(dict(name=TEXT,role=TEXT,relation=TEXT,refs=REFS),['name','role','relation','refs'])),
    followups=dict(type='array',items=TEXT,maxItems=15)),['title','summary','findings','timeline','entities','followups'])

FORMAT='''最终回答只返回一个JSON对象，不使用Markdown代码围栏，严格遵循以下schema：
'''+json.dumps(SCHEMA,ensure_ascii=False)+'''
工具调用依次编号T001、T002等，引用refs必须指向本轮真实成功工具记录。findings逐项写核心发现，fact是材料记录，inference是分析判断；时间线按时间顺序，人物/账户说明相互关系。summary以简洁中文串起事件，不凭空添加动机、支付或身份结论。
只提供高信息密度的案件内容。摘要不超过400字，优先最多12项关键发现，每项说明不超过180字，时间线和关系各保留最多15项核心内容。不得把全部审计、文件清单、OCR全文和插件原始JSON抄进回答；这些会由本地程序完整加入技术附录。不要在正文重复“未执行不虚构”“仅作参考”“不得外推”“注意样本性质”等程序约束。材料来源放技术附录；实质证据缺口只在followups简洁列一次，与调查目标无关的身份鉴定、外部流水等不要机械罗列。空分区返回空数组，本地会省略。'''

def parse(text,trace):
    try:value=json.loads(re.sub(r'^```(?:json)?\s*|\s*```$','',text.strip()))
    except (ValueError,TypeError):return None,'模型没有返回JSON对象'
    errors=list(Draft202012Validator(SCHEMA).iter_errors(value))
    if errors:return None,'报告字段不符合格式：'+errors[0].message[:180]
    allowed={t.get('id','T%03d'%(i+1)) for i,t in enumerate(trace) if not t.get('is_error')}
    for key in ('findings','timeline','entities'):
        for item in value[key]:
            if not set(item['refs'])<=allowed:return None,'报告引用了不存在或失败的工具记录'
    return value,''

def e(value):return html.escape(str(value),quote=True)

TOOL_NAMES={'search_evidence':'检索文件','verify_case':'案件复核','get_timeline':'文件时间线','get_audit_log':'读取审计',
 'get_analysis_context':'读取资料包','read_tool_result':'读取完整记录','generate_report_draft':'模板报告',
 'software_catalog':'本体能力目录','software_execute':'本体操作','plugin_catalog':'插件能力目录',
 'plugin_execute':'插件分析','plugin_manage':'插件管理','media_capabilities':'媒体能力检查','analyze_media':'媒体识别',
 'web_search':'公开资料检索','learning_material':'教学资料','software_help':'软件帮助'}

def target(row):
    """技术索引仅显示定位参数，完整配置及大批次参数留在原始执行JSON中。"""
    args=row.get('arguments',{});labels={'operation':'操作','plugin_id':'插件','action':'动作','inode':'文件标识','inodes':'文件标识','query':'查询','ref':'记录','offset':'起点','limit':'条数','task':'任务'}
    values={k:args[k] for k in labels if k in args}
    if isinstance(args.get('args'),dict):values.update({k:v for k,v in args['args'].items() if k in ('inode','inodes','query')})
    text='；'.join(labels[k]+'：'+(str(v) if not isinstance(v,(list,dict)) else json.dumps(v,ensure_ascii=False)) for k,v in values.items())
    return text[:180]+('…' if len(text)>180 else '') or '当前案件'
def render(report,evidence,trace):
    refs={t.get('id','T%03d'%(i+1)):t for i,t in enumerate(trace)}
    def cite(row):return ' '.join('<a href="#'+e(x)+'">['+e(x)+']</a>' for x in row.get('refs',[]))
    def table(head,rows):return '<table><tr>'+''.join('<th>'+e(x)+'</th>' for x in head)+'</tr>'+''.join('<tr>'+''.join('<td>'+x+'</td>' for x in row)+'</tr>' for row in rows)+'</table>'
    blocks=['<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>'+e(report['title'])+'</title><style>body{font-family:"Microsoft YaHei UI",sans-serif;color:#233649;background:#f0f4f8;margin:0}main{max-width:1060px;margin:28px auto;background:white;padding:36px}h1{color:#123f60;font-size:28px}h2{margin-top:30px;border-bottom:2px solid #dceaf3;padding-bottom:10px;color:#17658b}h3{color:#244760}p{line-height:1.85}table{border-collapse:collapse;width:100%;margin:14px 0}th{background:#edf4f9;color:#24536d;text-align:left}th,td{border:1px solid #dce5ed;padding:12px;vertical-align:top;word-break:break-word}a{color:#167da6}small{color:#627d91}.finding{padding:12px 18px;margin:12px 0;background:#f6f9fc;border-left:4px solid #238bb2}.tag{color:#276989;font-size:12px}.summary{background:#eaf4fa;padding:18px;border-radius:8px}pre{white-space:pre-wrap;word-break:break-all;font-size:12px}@media print{body{background:white}main{margin:0;padding:0}h2{break-after:avoid}tr{break-inside:avoid}}</style></head><body><main>']
    blocks+=['<small>证迹 · 案件分析报告</small><h1>'+e(report['title'])+'</h1>',table(['检材','SHA-256'],[[e(evidence.get('path','未加载')),e(evidence.get('sha256','未登记'))]]),'<div class="summary"><p>'+e(report['summary']).replace('\n','<br>')+'</p></div>']
    if report['findings']:
        blocks.append('<h2>关键发现</h2>')
        for i,r in enumerate(report['findings'],1):blocks.append('<div class="finding"><span class="tag">'+('材料记录' if r['category']=='fact' else '分析判断')+'</span><h3>'+str(i)+'. '+e(r['title'])+'</h3><p>'+e(r['detail']).replace('\n','<br>')+'</p>'+cite(r)+'</div>')
    if report['timeline']:blocks+=['<h2>事件时间线</h2>',table(['时间','事件','依据'],[[e(r['time']),e(r['event']),cite(r)] for r in report['timeline']])]
    if report['entities']:blocks+=['<h2>人物与账户关系</h2>',table(['对象','角色','关系','依据'],[[e(r['name']),e(r['role']),e(r['relation']),cite(r)] for r in report['entities']])]
    if report['followups']:blocks+=['<h2>核查事项</h2><ul>'+''.join('<li>'+e(x)+'</li>' for x in report['followups'])+'</ul>']
    blocks+=['<h2>证据与执行索引</h2>',table(['编号','工具','调用目标','结果'],[['<a id="'+e(k)+'">'+e(k)+'</a>',e(TOOL_NAMES.get(v.get('tool'),v.get('tool',''))),e(target(v)), '失败' if v.get('is_error') else '完成'] for k,v in refs.items()])]
    blocks.append('<p><small>完整工具返回和执行参数单独保存在同名JSON记录中。</small></p>')
    return ''.join(blocks)+'</main></body></html>'

def save(text,context,trace,out):
    value,error=parse(text,trace)
    if value is None:return dict(report_status='format_error',report_error=error)
    case=context.service.case(context.case_id,context.actor)
    evidence=case.meta.get('evidence') or {}
    from plugin_reporting import save_snapshot,html_appendix
    plugin_data,plugin_path=save_snapshot(case,out)
    html_path=out.with_suffix('.html');data_path=out.with_name(out.stem+'_report.json')
    data_path.write_text(json.dumps(dict(schema_version=2,case_id=context.case_id,evidence=evidence,report=value,plugin_snapshot=plugin_data),ensure_ascii=False,indent=2),encoding='utf8')
    markup=render(value,evidence,trace).replace('</main>',html_appendix(plugin_data)+'</main>');html_path.write_text(markup,encoding='utf8')
    return dict(report=value,report_html=markup,report_path=str(html_path),report_data_path=str(data_path),plugin_snapshot_path=str(plugin_path),report_status='ready')
