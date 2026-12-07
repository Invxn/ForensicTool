"""同进程原生悬浮助手；侧栏和浮窗共享同一个会话控件。

窗口交互参考 Desktop-Cat-Companion 的透明顶层窗口/拖动/气泡模式。
角色使用YunYueSama的蓝色大肥鱼素材，详见assets/companion_dafeiyu许可与署名。
"""
import json,time,html
from pathlib import Path
from PySide6.QtCore import Qt,QPoint,QTimer,Signal
from PySide6.QtGui import QPainter,QColor,QPen,QFont,QShortcut,QKeySequence
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QDialog,QApplication,QProgressBar,QTabWidget,QSplitter
from qfluentwidgets import BodyLabel,TextEdit,ComboBox,CheckBox,PushButton,PrimaryPushButton,SwitchButton,CaptionLabel
from ai_workspace_ui import browse,assistant_markup
from ui_help import bind

from whale_companion import Companion

class AssistantPanel(QWidget):
    result_ready=Signal(dict)
    pet_enabled_changed=Signal(bool)
    def __init__(self,owner,page_layout):
        super().__init__();self.owner=owner;self.page_layout=page_layout;self.history={};self.entries=[];self.running=False;self.task_id='';self.seen=0;self.last_cid=None;self.shutting_down=False;self.last_report_path=None
        self.pet=Companion(self);self.dialog=self.pet.bubble;self.last_result={}
        l=QVBoxLayout(self);l.setSpacing(10)
        header=QHBoxLayout();label=BodyLabel('提问与任务');label.setStyleSheet('font-size:18px;font-weight:600;color:#146c94');header.addWidget(label,1)
        self.pet_switch=SwitchButton(self);header.addWidget(CaptionLabel('悬浮精灵'));self.pet_switch.setOnText('开启');self.pet_switch.setOffText('关闭');self.pet_enabled=self.pet.settings.value('enabled',True,type=bool);self.pet_switch.setChecked(self.pet_enabled);self.pet_switch.checkedChanged.connect(self.set_pet_enabled);bind(self.pet_switch,'悬浮精灵开关','打开或关闭角色和自动气泡，状态会保存；关闭精灵不停止取证任务，也不影响软件助手。','pet-enabled');header.addWidget(self.pet_switch);l.addLayout(header)
        self.context=CaptionLabel('离线帮助无需密钥；模型与权限在插件中心配置。');self.context.setWordWrap(True);l.addWidget(self.context)
        row=QHBoxLayout();self.mode=ComboBox();self.mode.addItems(['离线知识检索','模型知识问答','取证代理']);row.addWidget(self.mode,1)
        for text,fn in [('AI配置',owner.open_ai_settings),('打开案件成果',owner.open_case_outputs),('小窗问答',self.open_float)]:
            button=PushButton(text);button.clicked.connect(fn);row.addWidget(button)
        l.addLayout(row);self.mode_hint=BodyLabel();self.mode_hint.setWordWrap(True);self.mode_hint.setStyleSheet('color:#41657c;background:#eef5fa;padding:9px;border-radius:7px;');l.addWidget(self.mode_hint)
        self.template=ComboBox()
        for title,key in [('整体镜像分析','full_analysis'),('继续补充分析','continue_analysis'),('交付复核','review'),('自定义任务','')]:self.template.addItem(title,userData=key)
        l.addWidget(self.template);self.template.hide()
        shortcuts=QHBoxLayout();shortcuts.addWidget(CaptionLabel('常用问题'))
        for title,question in [('生成报告','我在哪里生成报告？'),('时间线','时间线怎么使用？'),('插件流水线','如何一键处理插件？')]:
            button=PushButton(title);button.clicked.connect(lambda checked=False,q=question:self.example(q));shortcuts.addWidget(button)
        shortcuts.addStretch();l.addLayout(shortcuts)
        self.question=TextEdit();self.question.setFixedHeight(92);l.addWidget(self.question)
        self.consent=CheckBox('允许将本次问题及本模式所需材料发送给已配置模型');l.addWidget(self.consent)
        row=QHBoxLayout();self.send=PrimaryPushButton('查找帮助');self.send.clicked.connect(self.submit);row.addWidget(self.send)
        self.pause=PushButton('暂停');self.pause.clicked.connect(self.toggle_pause);row.addWidget(self.pause)
        self.cancel=PushButton('取消任务');self.cancel.clicked.connect(self.cancel_task);row.addWidget(self.cancel)
        row.addWidget(CaptionLabel('Ctrl+Enter 发送'),1);clear=PushButton('清空对话');clear.clicked.connect(self.clear);row.addWidget(clear);l.addLayout(row)
        self.chat=browse();self.report_view=browse();self.references_view=browse();self.steps=browse()
        self.steps.setPlaceholderText('取证代理运行时，在这里查看执行步骤和反馈。')
        self.content_tabs=QTabWidget();self.content_tabs.setMinimumHeight(300)
        for widget,title in [(self.chat,'对话'),(self.report_view,'案件报告'),(self.references_view,'帮助来源'),(self.steps,'执行过程')]:self.content_tabs.addTab(widget,title)
        l.addWidget(self.content_tabs,1)
        self.progress=QProgressBar();self.progress.hide();l.addWidget(self.progress)
        row=QHBoxLayout();copy=PushButton('复制最近回答');copy.clicked.connect(self.copy_answer);row.addWidget(copy)
        self.export_button=PushButton('导出AI报告');self.export_button.clicked.connect(self.export_report);self.export_button.setEnabled(False);row.addWidget(self.export_button);row.addStretch();l.addLayout(row)
        self.pause.setEnabled(False);self.cancel.setEnabled(False)
        self.shortcut=QShortcut(QKeySequence('Ctrl+Return'),self.question);self.shortcut.activated.connect(self.submit)
        self.mode.currentIndexChanged.connect(self.mode_changed);self.mode_changed(0)
        # 宽屏采用输入/结果双栏；窄窗口自动改为上下布局。
        items=[]
        while l.count()>2:items.append(l.takeAt(2))
        composer=QWidget();left=QVBoxLayout(composer);left.setContentsMargins(0,0,0,0);left.setSpacing(9)
        viewer=QWidget();right=QVBoxLayout(viewer);right.setContentsMargins(0,0,0,0);right.setSpacing(9)
        for index,item in enumerate(items):
            target=left if index<7 else right
            if item.widget():target.addWidget(item.widget(),1 if item.widget() is self.content_tabs else 0)
            elif item.layout():layout=item.layout();layout.setParent(None);target.addLayout(layout)
        left.addStretch();self.main_splitter=QSplitter(Qt.Orientation.Horizontal);self.main_splitter.setChildrenCollapsible(False);self.main_splitter.addWidget(composer);self.main_splitter.addWidget(viewer);self.main_splitter.setStretchFactor(0,1);self.main_splitter.setStretchFactor(1,2);self.main_splitter.setSizes([440,650]);l.addWidget(self.main_splitter,1)
        owner.task_progress.connect(self.on_progress);self.timer=QTimer(self);self.timer.timeout.connect(self.sync_context);self.timer.start(500)
        self.render()
        self.pet_start_timer=QTimer(self);self.pet_start_timer.setSingleShot(True)
        self.pet_start_timer.timeout.connect(self.show_pet_when_ready);self.pet_start_timer.start(800)
    def resizeEvent(self,event):
        if hasattr(self,'main_splitter'):
            orientation=Qt.Orientation.Horizontal if self.width()>=800 else Qt.Orientation.Vertical
            if self.main_splitter.orientation()!=orientation:self.main_splitter.setOrientation(orientation);self.main_splitter.setSizes([440,650] if orientation==Qt.Orientation.Horizontal else [400,350])
        super().resizeEvent(event)
    def show_pet_when_ready(self):
        if not self.shutting_down and self.owner.isVisible() and self.pet_enabled:self.pet.show()
    def set_pet_enabled(self,value):
        self.pet_enabled=bool(value);self.pet.settings.setValue('enabled',self.pet_enabled)
        if self.pet_switch.isChecked()!=self.pet_enabled:self.pet_switch.blockSignals(True);self.pet_switch.setChecked(self.pet_enabled);self.pet_switch.blockSignals(False)
        if self.pet_enabled:self.pet.show()
        else:self.pet.hide();self.pet.hint.hide();self.dialog.hide()
        self.pet_enabled_changed.emit(self.pet_enabled)
    def mode_changed(self,index):
        descriptions=['在本机知识库中查功能、入口和操作步骤，不联网、不调用大模型。','由已配置模型结合软件知识回答；先确认发送授权，模型与搜索选项可在AI配置中修改。','在当前案件实际调用工具执行任务。可选内置方案，也可填写自定义目标；过程与报告分栏查看。']
        self.mode_hint.setText(descriptions[index]);self.template.setVisible(index==2);self.consent.setVisible(index!=0)
        self.send.setText(['查找帮助','发送问题','执行取证任务'][index])
        self.question.setPlaceholderText(['例如：报告在哪里生成？时间线怎么用？','输入要向模型咨询的软件问题…','可补充本轮重点；使用内置方案时也可留空'][index])
        if index==0:self.consent.setChecked(False)
    def example(self,question):
        self.question.setPlainText(question);self.question.setFocus()
        if self.mode.currentIndex()==0 and not self.owner.busy:self.submit()
    def copy_answer(self):
        from backend.software_navigation import display_answer
        answer=next((r['content'] for r in reversed(self.entries) if r['role']=='assistant'),'')
        if answer:QApplication.clipboard().setText(display_answer(answer));self.context.setText('最近回答已复制。')
    def sync_context(self):
        key=(self.owner.actor,self.owner.cid)
        if self.running:return
        if key!=self.last_cid:
            if self.last_cid is not None:self.history[self.last_cid]=self.entries
            self.entries=self.history.get(key,[]);self.last_cid=key;self.steps.clear();self.report_view.clear();self.references_view.clear();self.last_report_path=None;self.last_result={};self.export_button.setEnabled(False);self.consent.setChecked(False);self.render()
        self.context.setText(f'检材：{Path((getattr(self.owner,"evidence_meta",None) or {}).get("path","未加载镜像")).name} · 账户：{self.owner.actor or "未登录"} · 案件：{self.owner.cid[:12] or "未选择"} · AI配置位于插件中心')
    def open_float(self):
        self.pet.open_chat()
    def dock(self):
        self.dialog.hide();self.owner.show();self.owner.switchTo(self.owner.assistant_page)
    def start_template(self,template,focus='',consent=False,image=''):
        self.sync_context();self.mode.setCurrentIndex(2);self.template.setCurrentIndex(max(0,self.template.findData(template)));self.question.setPlainText(focus);self.consent.setChecked(consent);self.selected_image=image;self.submit()
    def connection_test(self,label):
        o=self.owner
        def run():
            task=o.api('assistant/tasks',dict(mode='connection',question='测试模型连接',consent=True))['task_id']
            while True:
                state=o.api('tasks/'+task)
                if state['status']=='completed':return state['result']
                if state['status']!='running':return dict(answer=state.get('error','模型连接未完成'))
                time.sleep(.2)
        o.job('测试模型连接',run,lambda r:label.setText(r.get('answer','连接未完成')))
    def clear(self):
        if not self.running:self.entries=[];self.render();self.steps.clear()
    def render(self):
        self.chat.setHtml('<p style="color:#657d8c">可以询问功能用法，或选择取证代理委托连续任务。</p>'+''.join('<h3>'+('我' if r['role']=='user' else '软件助手')+'</h3><div>'+assistant_markup(r['content'])+'</div>' for r in self.entries))
        self.chat.verticalScrollBar().setValue(self.chat.verticalScrollBar().maximum())
    def submit(self):
        o=self.owner
        if self.running or o.busy:return
        q=self.question.toPlainText().strip();template=self.template.currentData() if self.mode.currentIndex()==2 else ''
        if not q and not template:return
        self.sync_context();mode=['local','qa','agent'][self.mode.currentIndex()]
        if mode!='local' and not self.consent.isChecked():self.context.setText('请先勾选本次模型发送授权，或使用离线知识检索。');return
        if mode=='agent' and not o.cid:self.context.setText('先选择或新建案件，再执行取证任务。');return
        if template and not getattr(self,'selected_image','') and not o.evidence_meta:self.selected_image=o.image_path.text().strip()
        body=dict(question=q,mode=mode,case_id=o.cid,consent=self.consent.isChecked(),history=self.entries[-10:])
        if template:body.update(task_template=template,image_path=getattr(self,'selected_image',''))
        self.selected_image=''
        self.entries.append(dict(role='user',content=q or self.template.currentText()+'（内置方案）'));self.question.clear();self.render();self.running=True;self.task_id='';self.seen=0;self.paused=False;self.pause.setText('暂停');self.send.setEnabled(False)
        self.progress.setRange(0,0);self.progress.show();self.steps.clear();self.content_tabs.setCurrentIndex(3 if mode=='agent' else 0);self.pet.state='正在处理';self.pet.update()
        def run():
            try:
                self.task_id=o.api('assistant/tasks',body)['task_id'];o.active_task=self.task_id
                while True:
                    s=o.api('tasks/'+self.task_id)
                    if s['status']=='completed':return s['result']
                    if s['status']!='running':return dict(error=s.get('error','任务未完成'))
                    time.sleep(.3)
            except Exception as e:return dict(error=str(e))
        o.job('软件助手',run,self.completed)
        self.pause.setEnabled(mode=='agent');self.cancel.setEnabled(True)
    def on_progress(self,p):
        if not self.running:return
        self.context.setText(p.get('stage','处理中')+' · '+p.get('detail',''))
        self.steps.setPlainText(self.steps.toPlainText()+('\n' if self.steps.toPlainText() else '')+self.context.text()) if self.context.text()!=getattr(self,'last_stage','') else None
        self.last_stage=self.context.text()
        self.steps.verticalScrollBar().setValue(self.steps.verticalScrollBar().maximum())
        percent=p.get('percent');self.progress.setRange(0,100 if percent is not None else 0)
        if percent is not None:self.progress.setValue(int(percent))
    def completed(self,result):
        self.last_result=result
        self.running=False;self.send.setEnabled(True);self.pause.setEnabled(False);self.cancel.setEnabled(False);self.progress.hide()
        answer=result.get('answer') or '操作未完成：'+result.get('error','未知原因')
        if result.get('path'):answer+='\n执行记录：'+result['path']
        self.entries.append(dict(role='assistant',content=answer));self.render()
        refs=result.get('references',[])
        trace=result.get('trace',[])
        from backend.agent_report import TOOL_NAMES
        self.steps.setPlainText('\n'.join(f'{i+1}. '+TOOL_NAMES.get(r['tool'],r['tool'])+' · '+('失败' if r.get('is_error') else '完成') for i,r in enumerate(trace)) if trace else ('回答依据可在“帮助来源”中查看。' if refs else '本次没有执行取证工具。'))
        self.references_view.setHtml(''.join('<h3>'+html.escape(r.get('title','软件帮助'))+'</h3><p>本地软件说明 · 版本 '+html.escape(r.get('version',''))+'</p>' for r in refs) or '<p>本次没有单独的帮助来源。</p>')
        if result.get('report_html'):
            self.last_report_path=result.get('report_path');self.export_button.setEnabled(bool(self.last_report_path));self.report_view.setHtml(result['report_html']);self.content_tabs.setCurrentIndex(1)
        elif result.get('report_status')=='format_error':
            self.report_view.setPlainText('报告结构生成失败：'+result.get('report_error','')+'。可从执行记录核对后重新生成。');self.content_tabs.setCurrentIndex(1)
        self.pet.notify(('阶段报告已保存，可以继续补充分析。' if result.get('budget_exhausted') else '分析完成啦，报告可以在AI案件助手里查看。') if result.get('report_html') else answer,error='error' in result);self.pet.update();self.result_ready.emit(result)
    def export_report(self):
        from PySide6.QtWidgets import QFileDialog
        from pathlib import Path
        import shutil
        if not self.last_report_path:
            self.context.setText('请先通过取证代理生成案件报告。');return
        directory=Path(self.last_report_path).parent.parent/'成果/报告';directory.mkdir(parents=True,exist_ok=True)
        filename,_=QFileDialog.getSaveFileName(self,'导出案件报告',str(directory/'AI案件分析报告.html'),'HTML报告 (*.html)')
        if filename:
            try:
                if Path(filename).resolve()!=Path(self.last_report_path).resolve():shutil.copyfile(self.last_report_path,filename)
                self.context.setText('报告已导出：'+filename)
            except OSError as exc:self.context.setText('报告导出失败：'+str(exc))
    def toggle_pause(self):
        if not self.task_id:return
        try:
            self.paused=not self.paused;self.owner.api('tasks/'+self.task_id+'/pause',dict(paused=self.paused));self.pause.setText('继续' if self.paused else '暂停');self.context.setText('已请求暂停，当前调用返回后生效' if self.paused else '已继续')
        except Exception as e:self.context.setText(str(e))
    def cancel_task(self):
        if self.task_id:
            try:self.owner.api('tasks/'+self.task_id+'/cancel',{});self.context.setText('已请求取消，等待当前调用的安全检查点；已完成记录保留。')
            except Exception as e:self.context.setText(str(e))
    def shutdown(self):
        self.shutting_down=True;self.timer.stop();self.pet_start_timer.stop();self.pet.close();self.dialog.close()
