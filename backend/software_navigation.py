"""软件帮助的确定性导航元数据，不读取输入框或案件正文。"""
ROUTES={
 'pluginPipeline':dict(label='插件流水线',location='左侧“插件流水线”，勾选需要的本机插件后点击“开始所选流水线”；各插件独立页面也有一键流程',keywords=('流水线','一键处理','批处理','浏览器插件','ocr插件','OCR插件')),
 'reports':dict(label='报告中心',location='左侧“报告中心” → “打开案件成果”查看统一成果目录；生成模板报告点击“生成有引用的 Markdown 报告”',keywords=('报告','生成报告','导出报告','成果','输出结果','输出目录','保存位置')),
 'timeline':dict(label='时间线与审计',location='左侧“时间线与审计” → “生成时间线”；审计记录点同页“查看审计日志”',keywords=('时间线','时间轴','审计','事件顺序')),
 'evidence':dict(label='案件与证据',location='左侧“案件与证据”，先选择案件，再选择镜像并加载；首次固定 SHA-256，后续可点击“重新计算并验证 SHA-256”复核',keywords=('镜像','案件','哈希','sha-256','sha256','浏览文件','索引','分区')),
 'review':dict(label='交付复核',location='左侧“交付复核”，检查原件、导出副本和审计链',keywords=('交付复核','校验副本','副本异常')),
 'plugins':dict(label='插件中心',location='左侧“插件中心”，选择插件后启用、配置或安装卸载；AI配置也从这里打开',keywords=('插件设置','模型配置','密钥','联网设置','安装插件','ai配置')),
 'plugin_ai_assistant':dict(label='AI案件助手',location='左侧“AI案件助手” → “3 一键分析”；结束后在“5 导出报告”查看或导出AI报告',keywords=('ai报告','ai分析','一键分析','代理分析','证据问答')),
 'softwareAssistant':dict(label='软件助手',location='左侧“软件助手”，查看完整对话和软件帮助',keywords=('软件助手','学习','教学'))
}

def context(value):
    value=value if isinstance(value,dict) else {};page=value.get('page','')
    result={'page':page if page in ROUTES else '', 'page_title':ROUTES.get(page,{}).get('label','当前页面')}
    control=value.get('control',{})
    if isinstance(control,dict):result['control']={k:str(control.get(k,''))[:(100 if k=='name' else 350)] for k in ('name','description')}
    return result

def suggestions(question,host=None,actor=''):
    q=question.casefold();rows=[];installed=set()
    if host:installed={r['id'] for r in host.listing(actor)}
    for key,row in ROUTES.items():
        if key.startswith('plugin_') and key[7:] not in installed:continue
        score=sum(len(word) for word in row['keywords'] if word.casefold() in q)
        if score:rows.append((score,dict(id=key,label=row['label'],location=row['location'])))
    return [row for _,row in sorted(rows,key=lambda pair:-pair[0])[:2]]

def local_reply(question,materials,navigation,ui):
    if navigation:return '我帮你找到了：\n'+'\n'.join(r['location']+'。' for r in navigation)
    control=ui.get('control',{})
    if control.get('name') and any(w in question for w in ('这个','当前','这里','刚才')):
        return '你刚才指的是“'+control['name']+'”。'+control.get('description','可在工作台查看详细说明。').split('。')[0]+'。'
    import json
    for row in materials['items']:
        text=row['text'].strip()
        if text.startswith('{'):
            try:
                data=json.loads(text);text=data.get('description') or data.get('goal') or data.get('label') or ''
            except (ValueError,TypeError):text=''
        if text:return '我查到的说明是：'+text.replace('\n',' ').split('。')[0][:180]+'。'
    return '我还没找到这个入口。你可以告诉我页面名或按钮名，我再帮你定位。'


def display_answer(text):
    """内部知识编号用于追溯；阅读区显示自然语言，取证T/E编号不受影响。"""
    import re
    text=str(text or '')
    text=re.sub(r'\[(?:[KW]\d+)(?:[\s,，、;；]+[KW]?\d+)*\]','',text)
    return re.sub(r'[ \t]+([，。；：！？])',r'\1',text).strip()

def source_names(references):
    return list(dict.fromkeys(str(r.get('title') or '软件帮助') for r in references if isinstance(r,dict)))
