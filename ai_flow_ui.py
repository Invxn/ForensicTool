"""AI工作流入口；模板在后端按当前账户展开，不要求用户反复粘贴。"""
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QStackedWidget,QPushButton,QProgressBar
from qfluentwidgets import BodyLabel,CaptionLabel,PushButton,PrimaryPushButton,TextEdit,CheckBox
from ui_help import bind

class AIFlowPanel(QWidget):
    def __init__(self,owner):
        super().__init__();self.owner=owner;self.bound=False;self.context_key=None;self.result_view=None
        self.setStyleSheet('AIFlowPanel{background:#eef6fb;border:1px solid #d6e6f1;border-radius:12px;}')
        l=QVBoxLayout(self);l.setContentsMargins(15,12,15,12);l.setSpacing(8)
        title=QHBoxLayout();title.addWidget(BodyLabel('AI取证流程'));title.addStretch();self.advanced=CheckBox('展开单项功能');title.addWidget(self.advanced);l.addLayout(title)
        row=QHBoxLayout();self.steps=[]
        for index,text in enumerate(('1 准备','2 确认检材','3 一键分析','4 核查追问','5 导出报告')):
            b=QPushButton(text);b.setCheckable(True);b.setMinimumHeight(32);b.clicked.connect(lambda checked=False,i=index:self.select(i));row.addWidget(b);self.steps.append(b)
            bind(b,text,'按取证流程打开这一步的操作说明和入口。','ai-flow:'+str(index))
        l.addLayout(row);self.pages=QStackedWidget();l.addWidget(self.pages)
        self.state=CaptionLabel('按顺序准备，也可直接从已加载的检材开始分析。');self.state.setWordWrap(True);l.addWidget(self.state)
        p=self.page('先配置模型并启用AI插件。离线自检不发送材料；测试连接仅发送固定测试文字。')
        self.buttons(p,[('打开AI配置',owner.open_ai_settings),('离线自检',self.check),('测试模型连接',self.connect_model)])
        p=self.page('选择案件和镜像；没有加载时，可以先选择路径，代理将在当前空案件中完成接入。已有成果不会随意覆盖。')
        self.evidence=BodyLabel('尚未选择案件或镜像');self.evidence.setWordWrap(True);p.addWidget(self.evidence)
        self.buttons(p,[('新建案件',owner.new_case),('选择镜像',self.choose_image),('打开案件与证据',lambda:owner.switchTo(owner.evidence_page))])
        p=self.page('内置完整分析方案：核对镜像 → 建立索引 → 检索与插件分析 → 关联线索 → 复核 → 报告。无需粘贴提示词。')
        self.focus=TextEdit();self.focus.setMaximumHeight(58);self.focus.setPlaceholderText('可选：补充关注点；不填也能开始整体分析');p.addWidget(self.focus)
        bind(self.focus,'本次关注点','可留空；补充的案情或关注点与内置整体分析方案一起提交。','ai-flow-focus')
        self.consent=CheckBox('允许模型处理本次取证任务所需的案件信息');p.addWidget(self.consent)
        self.buttons(p,[('开始整体分析',lambda:self.start('full_analysis')),('查看或修改内置方案',self.edit_template)],primary=True)
        p=self.page('需要补查时继续代理分析；只解释已有材料时，先整理资料包，再做证据问答。两条路线不必重复执行。')
        self.buttons(p,[('继续补充分析',lambda:self.start('continue_analysis')),('整理资料包',lambda:owner.open_ai_function('prepare_context')),('证据问答',lambda:owner.open_ai_function('evidence_qa'))])
        p=self.page('代理报告会自动出现在右侧。可查看依据、导出HTML，或到报告中心生成离线模板报告。')
        self.buttons(p,[('查看AI报告',self.show_report),('导出AI报告',lambda:owner.software_assistant.export_report()),('打开报告中心',lambda:owner.switchTo(owner.report_page))])
        self.flow_progress=QProgressBar();self.flow_progress.setRange(0,0);self.flow_progress.hide();l.addWidget(self.flow_progress)
        row=QHBoxLayout();self.pause=PushButton('暂停分析');self.cancel=PushButton('取消分析');self.pause.clicked.connect(lambda:owner.software_assistant.toggle_pause());self.cancel.clicked.connect(lambda:owner.software_assistant.cancel_task());row.addWidget(self.pause);row.addWidget(self.cancel);row.addStretch();l.addLayout(row)
        self.pause.hide();self.cancel.hide();owner.task_progress.connect(self.on_progress)
        self.select(0);self.timer=QTimer(self);self.timer.timeout.connect(self.refresh)
    def page(self,text):
        page=QWidget();layout=QVBoxLayout(page);layout.setContentsMargins(0,3,0,3);label=BodyLabel(text);label.setWordWrap(True);layout.addWidget(label);self.pages.addWidget(page);return layout
    def buttons(self,layout,items,primary=False):
        row=QHBoxLayout()
        for i,(text,fn) in enumerate(items):
            b=(PrimaryPushButton if primary and i==0 else PushButton)(text);b.clicked.connect(fn);row.addWidget(b)
            bind(b,text,'执行当前流程中“'+text+'”对应的操作。','ai-flow-button:'+text)
        row.addStretch();layout.addLayout(row)
    def select(self,index):
        self.pages.setCurrentIndex(index)
        for i,b in enumerate(self.steps):b.setChecked(i==index);b.setStyleSheet('background:#147ba4;color:white;border-radius:6px;padding:5px;' if i==index else 'background:white;color:#375a71;border:1px solid #d6e4ec;border-radius:6px;padding:5px;')
    def showEvent(self,event):self.refresh();self.timer.start(700);super().showEvent(event)
    def hideEvent(self,event):self.timer.stop();super().hideEvent(event)
    def refresh(self):
        a=getattr(self.owner,'software_assistant',None)
        if a and not self.bound:a.result_ready.connect(self.completed);self.bound=True
        active=bool(a and a.running);self.flow_progress.setVisible(active);self.pause.setVisible(active);self.cancel.setVisible(active)
        if active:self.pause.setText('继续分析' if getattr(a,'paused',False) else '暂停分析')
        key=(self.owner.actor,self.owner.cid)
        if key!=self.context_key:self.context_key=key;self.state.setText('已切换案件；执行前核对本次检材。')
        meta=self.owner.evidence_meta or {};chosen=self.owner.image_path.text().strip()
        self.evidence.setText('案件：'+(self.owner.cid[:12] or '未选择')+'  ·  检材：'+str(meta.get('path') or chosen or '未选择'))
    def choose_image(self):self.owner.choose_image();self.refresh()
    def check(self):
        self.owner.job('AI流程自检',lambda:self.owner.api('assistant/status'),lambda r:self.state.setText('；'.join(x['title']+'：'+('就绪' if x['ready'] else x['detail']) for x in r['checks'])))
    def connect_model(self):
        self.owner.software_assistant.connection_test(self.state)
    def edit_template(self):
        self.owner.ai_settings.pending_task_template='full_analysis';self.owner.open_ai_settings()
    def start(self,key):
        o=self.owner
        if o.busy:return
        if not o.cid:self.select(1);self.state.setText('先选择或新建案件，再开始分析。');return
        if not self.consent.isChecked():self.select(2);self.state.setText('请先勾选本次模型处理授权。');return
        image=o.image_path.text().strip();loaded=(o.evidence_meta or {}).get('path','')
        if image and loaded:
            from pathlib import Path
            if Path(image).resolve()!=Path(loaded).resolve():self.select(1);self.state.setText('所选镜像与当前案件绑定检材不同，请先新建案件，避免覆盖旧成果。');return
        if not image and not loaded:self.select(1);self.state.setText('请先选择本次镜像。');return
        o.software_assistant.start_template(key,self.focus.toPlainText().strip(),consent=self.consent.isChecked(),image=image if not loaded else '')
        if o.software_assistant.running:self.select(2);self.state.setText('正在按内置方案分析，进度与结果将在本页显示。')
    def on_progress(self,value):
        a=getattr(self.owner,'software_assistant',None)
        if not a or not a.running:return
        self.flow_progress.show();percent=value.get('percent');self.flow_progress.setRange(0,100 if percent is not None else 0)
        if percent is not None:self.flow_progress.setValue(int(percent))
        self.state.setText(value.get('stage','正在分析')+' · '+value.get('detail','')[:160])
    def completed(self,result):
        self.flow_progress.hide();self.pause.hide();self.cancel.hide()
        if self.context_key!=(self.owner.actor,self.owner.cid):return
        if self.result_view:self.result_view.render('agent_analyze',result)
        if result.get('report_status')=='ready':self.select(4);self.state.setText(('阶段报告已保存：'+result.get('budget_reason','')+'。请到“4 核查追问”继续补充分析。') if result.get('budget_exhausted') else '报告已生成；需要补查可进入“4 核查追问”。')
        elif result.get('error'):self.state.setText('本轮未完成：'+result['error'][:200])
    def show_report(self):
        a=self.owner.software_assistant
        if a.last_result and self.result_view:self.result_view.render('agent_analyze',a.last_result)
        else:
            if not self.owner.cid:self.state.setText('先选择已有案件。');return
            def loaded(result):
                if result.get('latest'):a.completed(result['latest'])
                else:self.state.setText('当前案件还没有已保存的AI报告，可先执行整体分析。')
            self.owner.job('读取已保存AI报告',lambda:self.owner.api('assistant/history?case_id='+self.owner.cid),loaded)
