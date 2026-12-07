"""AI独立设置页和可分层阅读的结果面板，界面无需导入后端服务。"""
import copy,html,json,uuid
from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QTabWidget,QScrollArea,QDoubleSpinBox,QSpinBox,QDialog,QDialogButtonBox,QInputDialog,QTextBrowser,QLabel,QTreeWidget,QTreeWidgetItem,QPushButton)
from qfluentwidgets import LineEdit,TextEdit,ComboBox,CheckBox,PushButton,PrimaryPushButton,BodyLabel,SpinBox as FluentSpinBox,DoubleSpinBox as FluentDoubleSpinBox
from ui_design import Surface
from ui_help import bind as bind_help,catalog as help_catalog

def browse():
    w=QTextBrowser();w.setOpenExternalLinks(False);w.anchorClicked.connect(lambda url:QDesktopServices.openUrl(url) if url.scheme() in ('http','https') else None);w.setStyleSheet('QTextBrowser{background:#fff;border:1px solid #d7e3ef;border-radius:7px;padding:14px;color:#263b50;font-size:15px;}');return w
def number(value,low,high,decimal=False):
    w=FluentDoubleSpinBox() if decimal else FluentSpinBox();w.setRange(low,high);w.setValue(value);w.setMinimumWidth(150);w.setMinimumHeight(34)
    if decimal:w.setSingleStep(.1)
    return w
def line(value=''):
    w=LineEdit();w.setText(str(value));return w
def combo(values,current):
    w=ComboBox();w.addItems(values);w.setCurrentText(current);return w
def wrap_text(value):return html.escape(str(value)).replace('\n','<br>')

def assistant_markup(text):
    from backend.software_navigation import display_answer
    from PySide6.QtGui import QTextDocument
    import re
    doc=QTextDocument();doc.setMarkdown(display_answer(text),QTextDocument.MarkdownFeature.MarkdownNoHTML)
    match=re.search(r'<body[^>]*>(.*)</body>',doc.toHtml(),re.S)
    return match.group(1) if match else html.escape(display_answer(text)).replace('\n','<br>')

class AIResults(QTabWidget):
    """主结论/来源/执行/完整记录分栏；默认不堆砌底层JSON。"""
    def __init__(self,summary):
        super().__init__();self.summary=summary;self.addTab(summary,'结论与建议');self.sources=browse();self.addTab(self.sources,'依据与来源')
        self.calls=QTreeWidget();self.calls.setHeaderLabels(['执行步骤','状态 / 说明']);self.calls.setColumnWidth(0,260);self.addTab(self.calls,'执行过程')
        self.raw=TextEdit();self.raw.setReadOnly(True);self.addTab(self.raw,'完整记录');self.setMinimumHeight(330)
        self.calls.itemDoubleClicked.connect(self.inspect_call)
    def inspect_call(self,item,column):
        d=QDialog(self);d.setWindowTitle(item.text(0));d.resize(850,600);l=QVBoxLayout(d);text=browse();text.setPlainText(item.text(1));l.addWidget(text);buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Close);buttons.rejected.connect(d.reject);l.addWidget(buttons);d.exec()
    def render(self,action,result):
        from plugin_result_view import format_result
        title,sections=format_result('ai_assistant',action,result);main=[];refs=[]
        for heading,items in sections:
            if any(s in heading for s in ('来源','编号','底层','参数与','记录位置','记录与','实际调用')):refs.append((heading,items))
            elif heading not in ('调用统计',):main.append((heading,items))
        # 模型长回答使用Markdown渲染；正文里原始HTML先转义，证据不可注入界面。
        import re
        blocks=['<h2>'+wrap_text(title)+'</h2>']
        for heading,items in main:
            blocks.append('<h3 style="color:#146c94">'+wrap_text(heading)+'</h3>')
            for value in items:
                text=wrap_text(value)
                text=re.sub(r'\*\*([^*]+)\*\*',r'<b>\1</b>',text)
                text=re.sub(r'(?m)(?:^|<br>)#{1,4} ([^<]+)',r'<br><b>\1</b><br>',text)
                blocks.append('<p style="line-height:150%">'+text+'</p>')
        self.summary.setHtml(''.join(blocks))
        detail=[]
        for heading,items in refs:
            if '底层' in heading or action=='web_search':continue
            detail.append('<h3>'+wrap_text(heading)+'</h3>')
            detail.extend('<p>'+wrap_text(i)+'</p>' for i in items)
        for r in result.get('items',[]):
            if 'url' in r:detail.append('<h3>'+wrap_text(r.get('id','')+' '+r.get('title',''))+'</h3><p><a href="'+html.escape(r['url'],quote=True)+'">'+wrap_text(r['url'])+'</a></p><p>'+wrap_text(r.get('snippet',''))+'</p>')
        self.sources.setHtml(''.join(detail) or '<p>本操作没有单独的来源索引，请查看结论或完整记录。</p>')
        self.calls.clear()
        names={'software_execute':'本体操作','media_capabilities':'媒体能力检查','analyze_media':'媒体智能识别','read_tool_result':'完整结果分页','software_catalog':'本体功能目录','plugin_catalog':'插件接口目录','plugin_execute':'调用插件','plugin_manage':'插件管理','web_search':'联网检索','learning_material':'教学资料','search_evidence':'文件查询','verify_case':'交付复核','get_audit_log':'审计记录','get_analysis_context':'分析资料包','get_timeline':'时间线','generate_report_draft':'模板报告'}
        for i,t in enumerate(result.get('trace',[]),1):
            root=QTreeWidgetItem([str(i)+'. '+names.get(t.get('tool'),t.get('tool','工具')),'失败' if t.get('is_error') else '完成'])
            self.calls.addTopLevelItem(root)
            QTreeWidgetItem(root,['参数',json.dumps(t.get('arguments',{}),ensure_ascii=False)])
            QTreeWidgetItem(root,['原始返回',str(t.get('result',''))]);root.setExpanded(False)
        if not result.get('trace'):self.calls.addTopLevelItem(QTreeWidgetItem(['本次操作','未调用MCP；不代表已执行工具检查']))
        if result.get('report_html'):self.summary.setHtml(result['report_html'])
        elif result.get('report_status')=='format_error':self.summary.setPlainText('案件报告格式生成失败：'+result.get('report_error','')+'。完整记录已保留，可重新生成。')
        self.raw.setPlainText(json.dumps(result,ensure_ascii=False,indent=2));self.setCurrentIndex(0)

class AISettings(QWidget):
    def __init__(self,window):
        super().__init__();self.owner=window;self.data=None;self.profile_fields={};self.prompt_fields={}
        l=QVBoxLayout(self);row=QHBoxLayout();self.state=BodyLabel('模型、搜索、提示词与权限按当前账户保存。');self.state.setWordWrap(True);row.addWidget(self.state,1)
        reload=PushButton('重新读取');reload.clicked.connect(self.reload);row.addWidget(reload)
        save=PrimaryPushButton('保存全部AI配置');save.clicked.connect(self.save);row.addWidget(save);l.addLayout(row)
        self.tabs=QTabWidget();self.tabs.setMinimumHeight(590);l.addWidget(self.tabs)
    def reload(self):self.owner.job('读取AI独立配置',lambda:self.owner.api('ai/config'),self.render)
    def tab(self,title):
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QScrollArea.Shape.NoFrame);body=QWidget();scroll.setWidget(body);layout=QVBoxLayout(body);layout.setSpacing(13);self.tabs.addTab(scroll,title);return layout
    def render(self,data):
        self.data=copy.deepcopy(data);self.profile_fields={};self.prompt_fields={};self.task_fields={};self.task_pages={}
        active=next(p for p in data['profiles'] if p['id']==data['active_profile'])
        for row in getattr(self.owner,'plugin_rows',[]):
            if row['id']=='ai_assistant':row['settings'].update({k:active.get(k) for k in ('base_url','model','thinking_mode','key_configured')});row['settings']['search_endpoint']=data['search']['endpoint']
        while self.tabs.count():self.tabs.widget(0).deleteLater();self.tabs.removeTab(0)
        l=self.tab('模型服务');r=QHBoxLayout();r.addWidget(BodyLabel('当前使用的模型'))
        self.active=ComboBox()
        for p in data['profiles']:self.active.addItem(p['name'],userData=p['id'])
        self.active.setCurrentIndex(max(0,self.active.findData(data['active_profile'])));r.addWidget(self.active,1)
        add=PushButton('新增模型');add.clicked.connect(self.add_profile);r.addWidget(add);l.addLayout(r)
        l.addWidget(BodyLabel('每个模型独立保存连接、密钥和能力开关。当前协议：Chat Completions兼容；本地服务可离线，远程服务需联网。'))
        self.models=QTabWidget();l.addWidget(self.models,1)
        for p in data['profiles']:self.model_tab(p)
        l=self.tab('提示词模板');l.addWidget(BodyLabel('以下四组任务模板可修改。格式约定和取证业务校验单独保留，可在“预览完整提示词”中查看。'))
        pt=QTabWidget();self.template_tabs=pt;l.addWidget(pt,1)
        for key,title in [('qa','证据问答'),('report','模型报告'),('agent','软件代理'),('tutor','教学助手')]:
            body=QWidget();bl=QVBoxLayout(body);edit=TextEdit();edit.setPlainText(data['prompts'][key]);edit.setMinimumHeight(300);self.prompt_fields[key]=edit;bind_help(edit,title+'提示词','编辑'+title+'的任务模板；业务约束和输出格式另行保留，保存全部配置后用于后续请求。','prompt:'+key);bl.addWidget(edit)
            row=QHBoxLayout();reset=PushButton('恢复默认模板');reset.clicked.connect(lambda checked=False,k=key:self.prompt_fields[k].setPlainText(self.data['default_prompts'][k]));row.addWidget(reset)
            preview=PushButton('预览完整系统提示词');preview.clicked.connect(lambda checked=False,k=key:self.preview_prompt(k));row.addWidget(preview);bl.addLayout(row);pt.addTab(body,title)
        from backend.agent_templates import DEFAULTS,TITLES
        for key,title in TITLES.items():
            body=QWidget();bl=QVBoxLayout(body);bl.addWidget(BodyLabel('自动执行使用这里的内置任务。修改后保存全部AI配置，无需每次重新输入。'))
            edit=TextEdit();edit.setPlainText(data.get('task_templates',DEFAULTS).get(key,DEFAULTS[key]));edit.setMinimumHeight(300);self.task_fields[key]=edit;self.task_pages[key]=body
            bind_help(edit,title+'任务模板','编辑自动任务的默认要求，保存后用于后续执行；实际权限与输出结构仍由软件约束。','task-template:'+key);bl.addWidget(edit)
            reset=PushButton('恢复此任务默认方案');reset.clicked.connect(lambda checked=False,k=key:self.task_fields[k].setPlainText(DEFAULTS[k]));bl.addWidget(reset);pt.addTab(body,title)
        if getattr(self,'pending_task_template','') in self.task_pages:
            self.tabs.setCurrentIndex(1);pt.setCurrentWidget(self.task_pages[self.pending_task_template]);self.pending_task_template=''
        l=self.tab('联网搜索');f=QFormLayout();l.addLayout(f);s=data['search'];self.search_fields={}
        for key,label,widget in [('enabled','启用联网搜索',CheckBox('允许向所选搜索服务发送查询词')),('provider','搜索服务',combo(['deepseek','tavily'],s['provider'])),('endpoint','完整搜索接口地址',line(s['endpoint'])),('count','最多返回条数',number(s['count'],1,20)),('depth','Tavily搜索深度',combo(['basic','advanced'],s['depth'])),('need_content','请求正文',CheckBox('请求可用正文（目前展示有界摘要）')),('include_domains','只保留域名（逗号分隔）',line(','.join(s['include_domains']))),('exclude_domains','排除域名（逗号分隔）',line(','.join(s['exclude_domains']))),('api_key','独立搜索密钥',line())]:
            bind_help(widget,label,help_catalog()['buttons'].get(label,'设置搜索参数“'+label+'”，保存后生效。'),'search:'+key)
            self.search_fields[key]=widget
            if key in ('enabled','need_content'):widget.setChecked(s[key])
            if key=='api_key':widget.setEchoMode(LineEdit.EchoMode.Password);widget.setPlaceholderText('已配置，留空保留' if s.get('key_configured') else 'DeepSeek官方搜索可复用DeepSeek密钥')
            f.addRow(label,widget)
        self.search_clear=CheckBox('清除已保存的独立搜索密钥');f.addRow('',self.search_clear)
        preset=PushButton('使用所选搜索服务默认地址');preset.clicked.connect(self.search_preset);l.addWidget(preset)
        tip=BodyLabel('DeepSeek：query/count/need_content；Tavily：query/max_results/search_depth/include_domains/exclude_domains/include_raw_content。域名过滤在返回结果上再次执行；网页不会自动写成案件证据。');tip.setWordWrap(True);l.addWidget(tip);l.addStretch()
        l=self.tab('权限与代理调试');row=QHBoxLayout()
        for title,mode in [('全部软件权限','all'),('只读分析','read')]:
            b=PushButton(title);b.clicked.connect(lambda checked=False,m=mode:self.permission_preset(m));row.addWidget(b)
        l.addLayout(row);self.permission_boxes={}
        for key,label in data['permission_labels'].items():
            box=CheckBox(label+'  ('+key+')');bind_help(box,label,'允许AI使用“'+label+'”对应能力；仍受账户权限和业务校验约束，修改后保存配置。','permission:'+key);box.setChecked(key in data['permissions']);self.permission_boxes[key]=box;l.addWidget(box)
        f=QFormLayout();l.addLayout(f);self.scope=combo(['current','authorized'],data['case_scope']);f.addRow('案件范围 current当前案 / authorized账户有权案件',self.scope)
        self.turns=number(data['max_turns'],1,30);self.calls=number(data['max_calls'],1,100);f.addRow('最多模型轮次',self.turns);f.addRow('最多工具调用次数',self.calls)
        tip=BodyLabel('全部软件权限包括本体读写、协作和其他插件管理；仍遵循账户访问权与原件只读约束。AI不能自行修改这里的权限或密钥。联网搜索还需单独启用。任务执行前可在插件页选择本轮允许的MCP工具。');tip.setWordWrap(True);l.addWidget(tip);l.addStretch()
        l=self.tab('教学系统')
        for lesson in data['lessons']:
            label=BodyLabel(lesson['title']+'\n目标：'+lesson['goal']+'\n步骤：'+' → '.join(lesson['steps'])+'\n验收：'+lesson['acceptance']+'\n思考：'+lesson['question']);label.setWordWrap(True);l.addWidget(label)
            row=QHBoxLayout()
            for text,completed in [('自评完成本课',True),('取消完成标记',False)]:
                b=PushButton(text);b.clicked.connect(lambda checked=False,k=lesson['id'],v=completed:self.mark_learning(k,v));row.addWidget(b)
            l.addLayout(row)
        b=PushButton('进入教学助手');b.clicked.connect(lambda:self.owner.open_ai_function('tutor'));l.addWidget(b);l.addStretch()
        self.state.setText('配置已读取；修改后点击“保存全部AI配置”。密钥留空会保留原值。')
    def model_tab(self,p):
        scroll=QScrollArea();scroll.setWidgetResizable(True);body=QWidget();scroll.setWidget(body);layout=QVBoxLayout(body);layout.setSpacing(14);forms=[]
        for title in ('连接与身份','生成参数','能力与扩展'):
            card=Surface();column=QVBoxLayout(card);column.setContentsMargins(18,16,18,16);heading=BodyLabel(title);heading.setStyleSheet('font-weight:600;color:#244b64;');column.addWidget(heading);form=QFormLayout();form.setVerticalSpacing(11);column.addLayout(form);layout.addWidget(card);forms.append(form)
        fields={}
        definitions=[('name','显示名称',line(p['name'])),('provider','提供方类型',combo(['deepseek','compatible','local'],p['provider'])),('base_url','API根地址',line(p['base_url'])),('model','模型名称',line(p['model'])),('api_key','API密钥',line()),('thinking_mode','深度思考模式',combo(['disabled','enabled'],p['thinking_mode'])),('temperature','随机性 temperature',number(p['temperature'],0,2,True)),('top_p','采样 top_p',number(p['top_p'],.01,1,True)),('max_tokens','输出上限 max_tokens',number(p['max_tokens'],128,32768)),('timeout','请求超时（秒）',number(p['timeout'],10,600)),('supports_tools','工具调用能力',CheckBox('允许模型调用本体和插件工具')),('supports_json','JSON结构化能力',CheckBox('发送JSON输出模式参数'))]
        for i,(key,label,w) in enumerate(definitions):
            bind_help(w,label,help_catalog()['buttons'].get(label,'设置模型参数“'+label+'”，保存后用于后续请求。'),'model:'+key)
            fields[key]=w
            if key=='api_key':w.setEchoMode(LineEdit.EchoMode.Password);w.setPlaceholderText('已配置，留空保留' if p.get('key_configured') else '未配置')
            if key in ('supports_tools','supports_json'):w.setChecked(p[key])
            forms[0 if i<5 else 1 if i<10 else 2].addRow(label,w)
        f=forms[2]
        fields['output_recovery']=CheckBox('输出截断时自动恢复');fields['output_recovery'].setChecked(p.get('output_recovery',True));forms[1].addRow('',fields['output_recovery'])
        fields['recovery_max_tokens']=number(p.get('recovery_max_tokens',16384),128,32768);forms[1].addRow('自动恢复输出上限',fields['recovery_max_tokens'])
        bind_help(fields['output_recovery'],'输出截断时自动恢复','模型回复被截断时最多重新生成两次，保留已经完成的工具结果，不重放取证操作。','model:output_recovery')
        bind_help(fields['recovery_max_tokens'],'自动恢复输出上限','自动恢复时单次最多使用的输出token数；可能增加本次模型用量，正常请求仍使用原输出上限。','model:recovery_max_tokens')
        fields['media_mode']=combo(['auto','cloud','local'],p.get('media_mode','auto'));f.addRow('媒体处理路由',fields['media_mode'])
        for key,title in [('supports_vision','允许模型视觉识字'),('supports_asr','允许官方ASR接口')]:
            fields[key]=CheckBox(title);fields[key].setChecked(p.get(key,False));f.addRow(title,fields[key])
        f.addRow(BodyLabel('auto优先已声明的云端能力，失败回退本地插件；local完全本地。声音鉴伪始终使用检测插件，ASR不等于鉴伪。'))
        fields['clear_key']=CheckBox('清除该模型已保存的密钥');f.addRow('',fields['clear_key'])
        fields['extra_body']=TextEdit();fields['extra_body'].setMaximumHeight(130);fields['extra_body'].setPlainText(json.dumps(p.get('extra_body',{}),ensure_ascii=False,indent=2));f.addRow('提供方扩展参数（JSON对象）',fields['extra_body'])
        note=BodyLabel('扩展参数用于兼容提供方的附加选项，不覆盖messages/tools等受管字段。图片已通过Chat Completions图像块接入，官方ASR使用独立接口；原生Responses/Messages协议尚未接入；勾选能力不会替模型实现它不支持的功能。');note.setWordWrap(True);f.addRow(note)
        self.profile_fields[p['id']]=fields;self.models.addTab(scroll,p['name'])
    def add_profile(self):
        name,ok=QInputDialog.getText(self,'新增模型','显示名称')
        if ok and name.strip():
            p=copy.deepcopy(self.data['profiles'][0]);p.update(id='model_'+uuid.uuid4().hex[:8],name=name.strip(),provider='compatible',base_url='https://example.com/v1',model='',key_configured=False)
            self.data['profiles'].append(p);self.model_tab(p);self.active.addItem(p['name'],userData=p['id']);self.models.setCurrentIndex(self.models.count()-1)
    def search_preset(self):self.search_fields['endpoint'].setText('https://api.deepseek.com/v1/tools/search' if self.search_fields['provider'].currentText()=='deepseek' else 'https://api.tavily.com/search')
    def mark_learning(self,lesson_id,completed):
        if not self.owner.require_case():return
        index=self.owner.plugin_combo.findData('ai_assistant')
        if index<0:return
        self.owner.ai_settings_page.hide()
        self.owner.plugin_combo.setCurrentIndex(index)
        self.owner.open_plugin('ai_assistant')
        self.owner.run_plugin(dict(id='learning_status',label='登记学习进度'),dict(lesson_id=lesson_id,completed=completed))
    def permission_preset(self,mode):
        for key,box in self.permission_boxes.items():box.setChecked(mode=='all' or key in ('core.read','plugin.read','teaching'))
        self.scope.setCurrentText('authorized' if mode=='all' else 'current')
    def preview_prompt(self,kind):
        rules=self.data['protocols'];text=rules['guard']+'\n\n【用户可编辑模板】\n'+self.prompt_fields[kind].toPlainText()
        if kind in ('qa','report'):text+='\n\n【输出结构约定】\n'+rules[kind]
        d=QDialog(self);d.setWindowTitle('完整系统提示词预览');d.resize(850,620);l=QVBoxLayout(d);b=browse();b.setPlainText(text);l.addWidget(b);buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Close);buttons.rejected.connect(d.reject);l.addWidget(buttons);d.exec()
    def collect(self):
        value={k:copy.deepcopy(self.data[k]) for k in ('schema','active_profile','profiles','prompts','permissions','case_scope','max_turns','max_calls','search')}
        value['active_profile']=self.active.currentData()
        for p in value['profiles']:
            for key,w in self.profile_fields[p['id']].items():
                if isinstance(w,CheckBox):p[key]=w.isChecked()
                elif isinstance(w,(QSpinBox,QDoubleSpinBox)):p[key]=w.value()
                elif key=='extra_body':p[key]=json.loads(w.toPlainText())
                elif isinstance(w,ComboBox):p[key]=w.currentText()
                else:p[key]=w.text()
        value['prompts']={k:w.toPlainText() for k,w in self.prompt_fields.items()};value['task_templates']={k:w.toPlainText() for k,w in self.task_fields.items()};value['permissions']=[k for k,w in self.permission_boxes.items() if w.isChecked()]
        value['case_scope']=self.scope.currentText();value['max_turns']=self.turns.value();value['max_calls']=self.calls.value()
        for key,w in self.search_fields.items():
            if isinstance(w,CheckBox):v=w.isChecked()
            elif isinstance(w,QSpinBox):v=w.value()
            elif isinstance(w,ComboBox):v=w.currentText()
            elif key in ('include_domains','exclude_domains'):v=[s.strip() for s in w.text().split(',') if s.strip()]
            else:v=w.text()
            value['search'][key]=v
        value['search']['clear_key']=self.search_clear.isChecked();return value
    def save(self):
        try:value=self.collect()
        except (ValueError,TypeError):self.state.setText('扩展参数不是有效JSON对象，请修改后保存。');return
        self.owner.job('保存AI模型、提示词与权限',lambda:self.owner.api('ai/config',value),lambda data:(self.render(data),self.state.setText('全部AI配置已保存；下次调用立即生效。')))
