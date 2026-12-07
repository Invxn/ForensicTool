"""插件连续处理界面与可调整高度的任务状态区。"""
import html,time
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QPlainTextEdit,QApplication,QScrollArea
from qfluentwidgets import BodyLabel,CaptionLabel,CheckBox,PushButton,PrimaryPushButton,ComboBox
from backend.plugin_pipeline import DEFINITIONS,ORDER,item_lines
from ai_workspace_ui import browse
from ui_help import bind

class TaskLog(QWidget):
    def __init__(self,owner):
        super().__init__();self.owner=owner;self.scope=(owner.actor,owner.cid);self.setMinimumHeight(210);self.last=''
        l=QVBoxLayout(self);l.setContentsMargins(16,6,16,10);l.setSpacing(5)
        row=QHBoxLayout();heading=QVBoxLayout();heading.setSpacing(0);heading.addWidget(BodyLabel('执行记录'));heading.addWidget(CaptionLabel('拖动上边界调整高度'));row.addLayout(heading,1)
        outputs=PushButton('案件成果');outputs.clicked.connect(owner.open_case_outputs);row.addWidget(outputs);copy=PushButton('复制状态');copy.clicked.connect(lambda:QApplication.clipboard().setText(self.text.toPlainText()));row.addWidget(copy)
        clear=PushButton('清空显示');clear.clicked.connect(lambda:self.text.clear());row.addWidget(clear);cancel=PushButton('请求取消当前任务');cancel.clicked.connect(owner.cancel_task);row.addWidget(cancel);l.addLayout(row)
        self.text=QPlainTextEdit();self.text.setReadOnly(True);self.text.setMinimumHeight(160);self.text.document().setMaximumBlockCount(400)
        self.text.setStyleSheet('QPlainTextEdit{background:white;color:#253e54;border:1px solid #cbdce9;border-radius:7px;padding:8px;font-size:13px;}')
        self.text.setPlaceholderText('当前任务的阶段、处理数量和具体说明会按时间记录在这里。');l.addWidget(self.text)
        bind(self.text,'任务执行记录','按时间查看当前任务的进度与详细反馈；拖动上方分隔条可增大此区域。','task-log')
        owner.task_progress.connect(self.progress,Qt.ConnectionType.QueuedConnection);owner.job_finished.connect(self.sync_scope)
    def sync_scope(self,*unused):
        key=(self.owner.actor,self.owner.cid)
        if key!=self.scope:self.scope=key;self.text.clear();self.last=''
    def append(self,text):
        self.sync_scope();text=str(text).strip()
        if text and text!=self.last:self.last=text;self.text.appendPlainText(time.strftime('%H:%M:%S')+'  '+text)
    def progress(self,value):
        text=value.get('stage','处理中')
        if value.get('percent') is not None:text+=' · '+str(int(value['percent']))+'%'
        if value.get('detail'):text+='\n'+str(value['detail'])
        self.append(text)

class PluginFlow(QWidget):
    def __init__(self,owner,hub=False):
        super().__init__();self.owner=owner;self.hub=hub;self.pid='';self.boxes={};self.option_rows={}
        l=QVBoxLayout(self);l.setContentsMargins(14,12,14,12);l.setSpacing(8)
        self.setStyleSheet('PluginFlow{background:#edf5fa;border:1px solid #d0e3ef;border-radius:10px;}')
        row=QHBoxLayout();self.title=BodyLabel('插件流水线' if hub else '一键处理');row.addWidget(self.title,1)
        self.advanced=CheckBox('展开单项工具');row.addWidget(self.advanced);self.advanced.setVisible(not hub);l.addLayout(row)
        self.description=BodyLabel('选择需要的插件，按顺序自动处理当前案件。全程使用本机插件，不调用大模型。');self.description.setWordWrap(True);l.addWidget(self.description)
        if hub:
            for pid in ORDER:
                option=QWidget();option_layout=QHBoxLayout(option);option_layout.setContentsMargins(0,1,0,1);b=CheckBox(DEFINITIONS[pid]['title']);b.setMinimumWidth(145);b.setChecked(pid in ('browser_traces','media_transcribe','media_deepfake'));self.boxes[pid]=b;self.option_rows[pid]=option;bind(b,DEFINITIONS[pid]['title'],DEFINITIONS[pid]['steps']+'；勾选后参与本次本机流水线。','workflow-select:'+pid);option_layout.addWidget(b);caption=CaptionLabel(DEFINITIONS[pid]['steps']);caption.setWordWrap(True);option_layout.addWidget(caption,1);l.addWidget(option)
        row=QHBoxLayout();row.addWidget(CaptionLabel('OCR/转写范围'))
        self.media_kind=ComboBox();self.media_kind.addItem('全部图片和录音',userData='all');self.media_kind.addItem('仅图片 OCR',userData='image');self.media_kind.addItem('仅录音转写',userData='audio');row.addWidget(self.media_kind);bind(self.media_kind,'OCR/转写处理范围','选择全部媒体、仅图片OCR或仅音频转写，自动扫描当前案件全部匹配文件。','workflow-media-kind')
        row.addStretch();self.media_row=QWidget();self.media_row.setLayout(row);l.addWidget(self.media_row)
        self.auto_enable=CheckBox('自动启用本次所选的自带插件');self.auto_enable.setChecked(True);l.addWidget(self.auto_enable)
        row=QHBoxLayout();self.start=PrimaryPushButton('开始所选流水线' if hub else '一键完成本插件流程');self.start.clicked.connect(self.run);row.addWidget(self.start)
        self.cancel=PushButton('取消当前流水线');self.cancel.clicked.connect(owner.cancel_task);row.addWidget(self.cancel);self.browser_button=PushButton('查看网址明细');self.browser_button.clicked.connect(owner.open_browser_records);self.browser_button.setVisible(hub);row.addWidget(self.browser_button);row.addStretch();l.addLayout(row)
        row=QHBoxLayout();self.result_kind=ComboBox();self.result_kind.setVisible(hub);row.addWidget(self.result_kind)
        self.result_button=PushButton('查看插件结果');self.result_button.clicked.connect(lambda:owner.open_plugin_records(self.result_kind.currentData() if hub else self.pid));row.addWidget(self.result_button);row.addStretch();l.addLayout(row)
        bind(self.result_button,'查看插件结果','打开已保存的识别文字、检测分数、媒体播放和处理记录。','plugin-result-view')
        bind(self.result_kind,'选择结果插件','选择要查看结果的插件。','plugin-result-kind')
        self.state=CaptionLabel('自动发现候选并分批处理，结果与各步骤耗时保存在当前案件。');self.state.setWordWrap(True);l.addWidget(self.state)
        if hub:self.results=browse();self.results.setMinimumHeight(360);l.addWidget(self.results,1)
        for b,text in [(self.start,'启动所选插件的连续处理；自动发现候选、分批运行并输出结果，不发送给大模型。'),(self.auto_enable,'只启用本次明确选择的自带插件，不安装其他插件。'),(self.advanced,'展开原有单项功能，用于设置参数或精细操作。')]:bind(b,b.text(),text,'plugin-flow:'+b.text())
    def configure(self,row):
        self.pid=row['id'];spec=DEFINITIONS.get(self.pid);self.browser_button.setVisible(self.pid=='browser_traces')
        self.setVisible(bool(spec))
        if spec:self.title.setText(spec['title']+' · 一键流程');self.description.setText(spec['steps']);self.media_row.setVisible(self.pid=='media_transcribe')
    def inventory(self,rows):
        known={r['id'] for r in rows}
        if self.hub:
            previous=self.result_kind.currentData();self.result_kind.clear()
            for row in rows:
                if row['id'] in ORDER:self.result_kind.addItem(row['name'],userData=row['id'])
            index=self.result_kind.findData(previous)
            if index>=0:self.result_kind.setCurrentIndex(index)
            self.result_button.setEnabled(self.result_kind.count()>0)
        if self.hub:self.browser_button.setVisible('browser_traces' in known)
        for pid,b in self.boxes.items():self.option_rows[pid].setVisible(pid in known);b.setVisible(pid in known);b.setEnabled(pid in known)
    def run(self):
        o=self.owner
        if o.busy or not o.require_case():return
        selected=[pid for pid,b in self.boxes.items() if b.isEnabled() and not b.isHidden() and b.isChecked()] if self.hub else [self.pid]
        if not selected:self.state.setText('请先勾选至少一个插件。');return
        image=o.image_path.text().strip();cid=o.cid
        body=dict(plugins=selected,media_kind=self.media_kind.currentData(),auto_enable=self.auto_enable.isChecked(),image=image)
        def execute():
            ident=o.api('cases/'+cid+'/pipelines/run',body)['task_id'];o.active_task=ident
            while True:
                state=o.api('tasks/'+ident)
                if state['status']=='completed':return state['result']
                if state['status']!='running':raise RuntimeError(state.get('error','流水线未完成'))
                time.sleep(.25)
        self.state.setText('正在执行，底部状态区可查看每一步反馈。');o.job('插件流水线',execute,self.completed)
    def completed(self,result):
        labels=dict(completed='完成',partial='部分完成',failed='失败',skipped='跳过')
        self.state.setText('本轮'+labels.get(result['status'],result['status'])+' · 处理 '+str(result['processed_files'])+' 个文件 · 耗时 '+str(result['seconds'])+' 秒')
        parts=['<h2>'+html.escape(self.state.text())+'</h2><table cellspacing="6"><tr><th>执行步骤</th><th>结果</th><th>耗时</th></tr>']
        for step in result['steps']:
            parts.append('<tr><td>'+html.escape(step['title'])+'</td><td>'+labels.get(step['status'],step['status'])+'</td><td>'+str(step['seconds'])+' 秒</td></tr>')
        parts.append('</table>')
        for step in result['steps']:
            payload=step.get('result') or {};extra=[]
            if step.get('error'):extra.append(step['error'])
            for key in ('note','reason'):
                if payload.get(key):extra.append(payload[key])
            if 'count' in payload:extra.append('匹配数量：'+str(payload['count']))
            if 'added' in payload:extra.append('本步新增记录：'+str(len(payload['added'])))
            if payload.get('counts'):extra.append('脱敏命中统计：'+'；'.join(str(k)+' '+str(v)+'项' for k,v in payload['counts'].items()))
            if payload.get('commit'):extra.append('Git提交：'+payload['commit'])
            for item in payload.get('added',[]):extra.append('\n'.join(item_lines(item)))
            if extra:parts.append('<h3>'+html.escape(step['title'])+'</h3>'+''.join('<p>'+html.escape(str(v)).replace('\n','<br>')+'</p>' for v in extra))
        bundle=result.get('case_outputs',{});parts.append('<p>全部案件成果：'+html.escape(bundle.get('directory','任务结束后自动归集到本案成果文件夹'))+'</p><p>工作记录：'+html.escape(result['path'])+'</p>')
        if self.hub:self.results.setHtml(''.join(parts))
        else:self.owner.plugin_output.setHtml(''.join(parts));self.owner.ai_results.setCurrentIndex(0);self.owner.add_output_buttons(result)
        target=self.results if self.hub else self.owner.plugin_output
        parent=target.parentWidget()
        while parent is not None:
            if isinstance(parent,QScrollArea):parent.ensureWidgetVisible(target);break
            parent=parent.parentWidget()

