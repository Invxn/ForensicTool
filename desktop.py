"""Fluent 原生桌面入口。所有取证操作经本机业务服务，不加载网页或远程UI资源。"""
import json,os,sys,time,subprocess,threading
from pathlib import Path
from datetime import datetime,timezone
import urllib.request,urllib.error
from PySide6.QtCore import Qt,QObject,Signal,QRunnable,QThreadPool,QTimer,QUrl,QEvent,QSize
from PySide6.QtGui import QFont,QDesktopServices,QIcon,QPalette,QColor,QFontDatabase
from PySide6.QtMultimedia import QMediaPlayer,QAudioOutput
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (QApplication,QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QSplitter,
    QTableWidgetItem,QAbstractItemView,QHeaderView,QFileDialog,QInputDialog,QMessageBox,QTreeWidget,QTreeWidgetItem,
    QDialog,QTextBrowser,QDialogButtonBox,QComboBox,QTabWidget,QProgressBar,QSpinBox,QListWidget,QListWidgetItem)
from qfluentwidgets import (FluentWindow,FluentIcon,SubtitleLabel,BodyLabel,CaptionLabel,PushButton,
    PrimaryPushButton,LineEdit,ComboBox,SpinBox,TableWidget,TreeWidget,ScrollArea,TextEdit,ProgressBar,CheckBox,FlowLayout,setTheme,Theme,setThemeColor)
from plugin_result_view import format_result
from file_preview import FilePreviewDialog, collect_result_files,file_sha256
from backend.version import APP_VERSION
from ai_workspace_ui import AISettings,AIResults
from ui_help import bind as bind_help,catalog as help_catalog,annotate_owner
from ui_design import Surface,MetricCard,PageHeader,ActionTile,APP_STYLE,ICONS,icon as ui_icon

BASE=Path(__file__).resolve().parent
DATA=Path(os.environ.get('FORENSIC_DATA_DIR',str(BASE/'data'))).resolve()
API_PORT=int(os.environ.get('FORENSIC_API_PORT','8765'))
if not 1024<=API_PORT<=65535:raise ValueError('本机服务端口无效')
URL=f'http://127.0.0.1:{API_PORT}'
PLUGIN_VIEW_FIELDS=('plugin_tabs', 'plugin_workflow', 'plugin_flow','plugin_rail', 'ai_controls_open', 'ai_controls_button', 'ai_prompt_presets', 'plugin_prompt', 'plugin_tool_boxes', 'plugin_tools_panel', 'plugin_actions_layout', 'plugin_action_buttons', 'plugin_output', 'ai_results', 'task_history', 'review_buttons', 'plugin_artifacts_layout', 'plugin_action_search')

class QtFlowLayout(FlowLayout):
    """保持QLayout.takeAt返回QLayoutItem的契约，兼容当前Fluent/PySide组合。"""
    def takeAt(self,index):
        item=self.itemAt(index)
        if item is None:return None
        super().takeAt(index)
        return item

class TaskProgressBar(QProgressBar):
    """Qt原生等待动画兼容未知总量；Fluent ProgressBar的0..0范围不会绘制动画。"""
    def __init__(self):
        super().__init__();self.setFixedHeight(18);self.setTextVisible(True);self.setFormat('阶段进度 %p%')
        self.setStyleSheet('QProgressBar{border:1px solid #c9dcea;border-radius:5px;background:#edf4fa;color:#173f58;text-align:center;} QProgressBar::chunk{background:#51b7d4;border-radius:4px;}')

class ReadableSpinBox(QSpinBox):
    def __init__(self):
        super().__init__();self.setMinimumWidth(230);self.setFixedHeight(33)
        self.setStyleSheet('QSpinBox{background:white;color:#162b40;border:1px solid #d6e0e9;border-radius:5px;padding-left:8px;}')

class DialogPolish(QObject):
    """标准弹窗中文按钮与明确的文字/边框对比度，不依赖系统深色主题。"""
    def eventFilter(self,obj,event):
        if event.type()==QEvent.Type.Show:
            if isinstance(obj,QMessageBox):
                for name,text in [('Ok','确定'),('Cancel','取消'),('Yes','是'),('No','否'),('Close','关闭')]:
                    button=obj.button(getattr(QMessageBox.StandardButton,name))
                    if button and button.text().replace('&','').strip().lower() in ('ok','cancel','yes','no','close','save'):button.setText(text)
            elif isinstance(obj,QDialogButtonBox):
                for name,text in [('Ok','确定'),('Cancel','取消'),('Yes','是'),('No','否'),('Close','关闭'),('Save','保存')]:
                    button=obj.button(getattr(QDialogButtonBox.StandardButton,name))
                    if button and button.text().replace('&','').strip().lower() in ('ok','cancel','yes','no','close','save'):button.setText(text)
        return False
def configure_application(app):
    family='Microsoft YaHei UI'
    # 部分Qt渲染平台未枚举Windows字体，显式加载已有系统字库以避免中文方框。
    if family not in QFontDatabase.families():
        font=Path(os.environ.get('SystemRoot','C:/Windows'))/'Fonts/msyh.ttc'
        if font.is_file():
            ident=QFontDatabase.addApplicationFont(str(font));families=QFontDatabase.applicationFontFamilies(ident)
            if families:family=families[0]
    app.setFont(QFont(family,10));setTheme(Theme.LIGHT);setThemeColor('#147fa8')
    # Qt标准表单控件也使用浅色调色板，避免系统深色模式使标签和数字不可见。
    palette=app.palette()
    for role,color in [(QPalette.ColorRole.Window,'#f2f6fb'),(QPalette.ColorRole.WindowText,'#162b40'),
        (QPalette.ColorRole.Base,'#ffffff'),(QPalette.ColorRole.Text,'#162b40'),
        (QPalette.ColorRole.Button,'#f4f7fb'),(QPalette.ColorRole.ButtonText,'#162b40'),
        (QPalette.ColorRole.AlternateBase,'#f6f8fb'),(QPalette.ColorRole.PlaceholderText,'#7b8895')]:
        palette.setColor(role,QColor(color))
    app.setPalette(palette)
    app.setStyleSheet(app.styleSheet()+'''
        QMessageBox {background:#f7faff;color:#162b40;}
        QMessageBox QLabel {color:#162b40;}
        QMessageBox QPushButton, QDialogButtonBox QPushButton {color:#183d56;background:#eef5fc;border:1px solid #7093af;border-radius:5px;min-width:78px;min-height:30px;padding:2px 12px;}
        QMessageBox QPushButton:default, QDialogButtonBox QPushButton:default {color:#ffffff;background:#146c94;border:1px solid #0d5579;}
        QMessageBox QPushButton:hover, QDialogButtonBox QPushButton:hover {color:#12334c;background:#d5eafa;border:1px solid #146c94;}
        QMessageBox QPushButton:pressed, QDialogButtonBox QPushButton:pressed {color:#ffffff;background:#0d5579;}
        QMessageBox QPushButton:disabled, QDialogButtonBox QPushButton:disabled {color:#6f7c88;background:#e5ebf1;border:1px solid #a2b4c2;}
    ''')
    app.setStyleSheet(app.styleSheet()+APP_STYLE)
    app._dialog_polish=DialogPolish(app);app.installEventFilter(app._dialog_polish)
ENGINE_PROCESS=None  # 仅记录"本窗口启动"的服务进程；外部已存在的服务不接管、不终止

def _engine_metadata():
    try:
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(URL+'/health',timeout=1) as response:
            data=json.load(response)
            return data if isinstance(data,dict) else None
    except Exception:return None

def _engine_healthy(version=None):
    data=_engine_metadata() or {}
    return data.get('application')=='ForensicTool-V2' and (version is None or data.get('version')==version)

def engine_ready():
    """核心操作只连接回环地址；不启动浏览器，也不以Docker作为启动前提。"""
    global ENGINE_PROCESS
    data=_engine_metadata() or {}
    # 升级后不能复用已缓存旧代码的外部服务，否则新插件会因宿主版本不符而消失。
    if data.get('application')=='ForensicTool-V2' and data.get('version')!=APP_VERSION:
        raise RuntimeError(f'本机仍在运行旧版取证引擎{data.get("version","未知")}，当前界面为{APP_VERSION}。请先退出旧软件及其取证服务，再启动新版；未向旧引擎提交任务。')
    if not _engine_healthy():
        data=DATA;data.mkdir(parents=True,exist_ok=True)
        with (data/'desktop-engine.log').open('a',encoding='utf-8') as log:
            ENGINE_PROCESS=subprocess.Popen([sys.executable,'-B','-m','uvicorn','api:app','--app-dir',str(BASE/'backend'),
                '--host','127.0.0.1','--port',str(API_PORT)],cwd=BASE,stdout=log,stderr=log,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        for _ in range(60):
            if _engine_healthy(APP_VERSION):break
            time.sleep(.5)
        else:raise RuntimeError('本机取证引擎未启动，请检查 data/desktop-engine.log；不需要联网。')
    return json.loads((DATA/'users.json').read_text(encoding='utf-8'))

def shutdown_engine():
    """关闭窗口时释放本窗口启动的服务端口；只终止自己拉起的进程，不碰外部服务。"""
    global ENGINE_PROCESS
    proc=ENGINE_PROCESS;ENGINE_PROCESS=None
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.terminate()  # 优雅退出，让 uvicorn 释放监听端口
        try:proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill();proc.wait(timeout=3)
    except Exception:
        pass
    for _ in range(15):  # 等端口真正释放，最多约 3 秒
        if not _engine_healthy():break
        time.sleep(.2)

def ensure_optional_ledger():
    """只有用户主动发布摘要时恢复已部署的本机教学网络；不下载镜像。"""
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def ready():
        try:opener.open('http://127.0.0.1:8767/anchor',timeout=1);return True
        except urllib.error.HTTPError as error:return error.code==401
        except OSError:return False
    if ready():return
    script='/mnt/'+str(BASE.drive[0]).lower()+BASE.as_posix()[2:]+'/integrations/resume_network.sh'
    with (DATA/'desktop-ledger.log').open('a',encoding='utf-8') as log:
        subprocess.Popen(['C:/Windows/System32/wsl.exe','-d','Ubuntu','-u','root','--','bash',script],stdout=log,stderr=log,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    for _ in range(30):
        if ready():return
        time.sleep(1)
    raise RuntimeError('本机教学许可链尚未就绪，请检查部署与 data/desktop-ledger.log。原件、副本复核和报告仍可离线使用。')

class WorkerSignals(QObject):
    done=Signal(object); failed=Signal(str)
class Worker(QRunnable):
    def __init__(self,fn):
        super().__init__();self.fn=fn;self.signals=WorkerSignals()
    def run(self):
        try:self.signals.done.emit(self.fn())
        except Exception as error:self.signals.failed.emit(str(error))

def table(headers):
    widget=TableWidget();widget.setColumnCount(len(headers));widget.setHorizontalHeaderLabels(headers)
    widget.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    widget.setAlternatingRowColors(True);widget.verticalHeader().hide()
    widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    widget.horizontalHeader().setStretchLastSection(True)
    for i in range(len(headers)):widget.setColumnWidth(i,150)
    return widget
def populate(widget,rows,records=None):
    sorting=widget.isSortingEnabled();widget.setSortingEnabled(False)
    widget.setRowCount(len(rows))
    for i,row in enumerate(rows):
        for j,value in enumerate(row):
            item=QTableWidgetItem(str(value));item.setToolTip(str(value))
            if j==0 and records is not None:item.setData(Qt.ItemDataRole.UserRole,dict(records[i]))
            widget.setItem(i,j,item)
    widget.resizeRowsToContents()
    widget.setSortingEnabled(sorting)
def stamp(value):
    return datetime.fromtimestamp(value,timezone.utc).strftime('%Y-%m-%d %H:%M:%S') if value else '不可用'

def dialog_button_row(ok_text,on_ok,on_cancel=None,primary=True):
    """对话框底部按钮行。

    不使用 QDialogButtonBox：qfluentwidgets 全局主题会把 Qt 标准按钮文字色
    渲染成与背景同色，导致"确定/执行"看字不清。改用项目通用的
    PrimaryPushButton / PushButton，并显式锁定文字色，保证任何主题下可读。
    """
    row=QHBoxLayout()
    cancel=PushButton('取消');ok=(PrimaryPushButton if primary else PushButton)(ok_text)
    # qfluentwidgets 主题在不同状态下会改写按钮文字色，导致白字/浅底同色看不见。
    # 这里把背景与文字色都写死在控件自身，任何主题下都清晰可读。
    cancel.setStyleSheet('QPushButton{color:#162b40;background:#f4f7fb;border:1px solid #c9d4de;padding:5px 14px;}'
                         'QPushButton:hover{background:#e6eef7;}')
    if primary:
        ok.setStyleSheet('QPushButton{color:#ffffff;background:#146c94;border:none;padding:5px 14px;}'
                         'QPushButton:hover{background:#0f5879;}')
    else:
        ok.setStyleSheet('QPushButton{color:#162b40;background:#f4f7fb;border:1px solid #c9d4de;padding:5px 14px;}')
    cancel.clicked.connect(on_cancel or (lambda:None));ok.clicked.connect(on_ok)
    row.addStretch();row.addWidget(cancel);row.addWidget(ok)
    return row

class AudioReviewDialog(QDialog):
    """人工复核窗口：回放案件导出的音频副本，由取证人员自行判断并记录结论。

    复核结论仅保存在案件内、标注操作者与结论，不自动改变引擎给出的概率，
    也不代表鉴定意见——复核是"人在回路"的判断留痕。
    """
    def __init__(self,record,parent=None):
        super().__init__(parent)
        self.setWindowTitle('人工复核 · 音频');self.resize(560,360)
        src=record.get('copy','')
        layout=QVBoxLayout(self)
        head=BodyLabel('来源：'+str(record.get('source',''))+'\n'
                       '引擎提示：'+str(record.get('verdict') or record.get('status',''))+'（概率 '+str(record.get('score','—'))+'）')
        head.setWordWrap(True);head.setStyleSheet('color:#162b40;padding:8px;background:#eaf1f8;border-radius:8px;')
        layout.addWidget(head)
        layout.addWidget(CaptionLabel('复核要点：听清是否有拼接痕迹、背景噪声、语气不连贯；'
                                      '概率只是统计提示，不能替代你的判断。'))
        self.player=QMediaPlayer(self);self.audio=QAudioOutput(self);self.player.setAudioOutput(self.audio)
        if src and Path(src).is_file():
            self.player.setSource(QUrl.fromLocalFile(src))
            layout.addWidget(BodyLabel('音频：'+Path(src).name))
        else:
            layout.addWidget(BodyLabel('音频副本不可用（可能已被清理），请到案件 exports 目录手动打开。'))
        row=QHBoxLayout()
        play=PushButton('播放');pause=PushButton('暂停');stop=PushButton('停止')
        play.clicked.connect(self.player.play);pause.clicked.connect(self.player.pause);stop.clicked.connect(self.player.stop)
        row.addWidget(play);row.addWidget(pause);row.addWidget(stop);row.addStretch();layout.addLayout(row)
        layout.addWidget(BodyLabel('你的复核结论（必填）：'))
        self.verdict=LineEdit();self.verdict.setPlaceholderText('如：听辨无异常 / 疑似拼接，建议进一步核验')
        layout.addWidget(self.verdict)
        layout.addWidget(BodyLabel('复核说明（可选）：'))
        self.note=TextEdit();self.note.setMaximumHeight(90)
        layout.addWidget(self.note)
        layout.addLayout(dialog_button_row('保存复核记录',self.accept,self.reject))
    def values(self):
        return {'verdict':self.verdict.text().strip(),'note':self.note.toPlainText().strip()}
    def closeEvent(self,event):
        try:self.player.stop()
        except Exception:pass
        super().closeEvent(event)

# 各插件动作需要的参数规格。kind: files(文件多选) / choice(下拉单选) / text / check / float。
# list_action: files/choice 从该动作的 items 取候选；无则调用方的候选数据。
# 规范字段：required(必填，默认 files/choice 为必填)、help(字段下方白话说明)、placeholder(输入提示)。
PLUGIN_ACTION_INPUTS = {
    ('ai_assistant','prepare_context'): [dict(kind='files',key='inodes',max_items=8,label='选择本次给AI分析的文档',list_action='list_sources',
        help='只在本机整理正文与已有线索，每份不超过2 MiB；预览资料包后，再决定是否发送给DeepSeek。')],
    ('media_transcribe','transcribe'): [dict(kind='files',key='inodes',max_items=50,label='选择要转写的图片/录音',list_action='list_media',
        help='只读处理案件导出副本；未安装识别引擎的文件会如实跳过。')],
    ('media_transcribe','import_transcript'): [
        dict(kind='choice',key='source',label='来源文件',list_action='list_media',value='path',editable=True,required=True,
            help='这段文字是从哪个文件转来的；必须是案件清单中的文件。'),
        dict(kind='text',key='text',label='转写文字',multiline=True,required=True,
            help='粘贴别处已转写好的文字；会连同来源与定位一起登记，可追溯。'),
        dict(kind='text',key='locator',label='定位（如第1页/时间戳）',default='第1页',required=True,
            help='说明文字出现在文件的位置，便于复核时回看。')],
    ('browser_traces','analyze'): [
        dict(kind='files',key='inodes',max_items=20,label='选择浏览器导出文件',list_action='list_sources',
            help='支持 SQLite/CSV/JSON 导出的历史、下载记录；只读解析。'),
        dict(kind='check',key='register_high',label='自动登记高风险域名为线索（需人工核实）',default=False,
            help='勾选后命中规则的域名会写入案件线索表；不勾选则只出分析结果。')],
    ('browser_traces','mark_domain'): [
        dict(kind='text',key='domain',label='域名',required=True,placeholder='example.com',
            help='不带 http:// 的域名本身；大小写不敏感。'),
        dict(kind='choice',key='source',label='来源文件',list_action='list_sources',value='path',editable=True,required=True,
            help='该域名出现过的文件，作为线索来源。'),
        dict(kind='text',key='locator',label='定位',default='人工指定位置',required=True,
            help='例如“第 3 行”或“下载记录第 12 条”。')],
    ('report_redact','preview'): [dict(kind='choice',key='report',label='选择报告',list_action='list_reports',required=True,
        help='只试算会遮蔽哪些敏感信息，不改任何文件。')],
    ('report_redact','redact'): [dict(kind='choice',key='report',label='选择报告',list_action='list_reports',required=True,
        help='生成脱敏副本；原报告保持不变。')],
    ('media_deepfake','detect'): [dict(kind='files',key='inodes',max_items=30,label='选择要鉴伪的音视频文件',list_action='list_media',
        help='语音调用本机模型给出概率；视频无内置模型，如实返回“未检测”。')],
    ('media_deepfake','review'): [
        dict(kind='choice',key='id',label='选择鉴伪记录',list_action='history',value='id',required=True,
            help='对哪条鉴伪记录登记复核结论。'),
        dict(kind='text',key='verdict',label='人工复核结论（必填）',required=True,
            help='例如“听辨无异常”或“疑似拼接，建议送专业机构”。'),
        dict(kind='text',key='note',label='复核说明（可选）',
            help='补充判断依据，如异常出现的时间点。')],
    ('media_deepfake','import_verdict'): [
        dict(kind='choice',key='source',label='来源文件',list_action='list_media',value='path',editable=True,required=True,
            help='外部工具鉴伪的对象文件。'),
        dict(kind='text',key='verdict',label='外部结论文字',required=True,
            help='如“检出 AI 合成痕迹（置信度 92%）”。'),
        dict(kind='text',key='tool',label='外部工具名称',default='外部工具',
            help='结论来自哪个工具，会一并记录。'),
        dict(kind='float',key='score',label='伪造概率 0-1（可留空）',optional=True,
            help='填 0 到 1 之间的小数，例如 0.92；没有就留空。')],
}

class FileChoice:
    """轻量候选项接口；QListWidget按可见区域绘制，不为每个文件创建控件。"""
    __slots__=('item',)
    def __init__(self,item):self.item=item
    def isChecked(self):return self.item.checkState()==Qt.CheckState.Checked
    def setChecked(self,value):self.item.setCheckState(Qt.CheckState.Checked if value else Qt.CheckState.Unchecked)
    def setVisible(self,value):self.item.setHidden(not value)
    def isVisible(self):return not self.item.isHidden()
    def text(self):return self.item.text()

class PluginArgsDialog(QDialog):
    """根据参数规格渲染控件，收集插件动作参数；不要求用户手写 JSON。

    规范化提交：
      - 必填项标 *，字段下方给出白话说明（help）；
      - 文件候选列表带关键字过滤，长列表也能快速定位；
      - 提交前在对话框内完成校验（不再先关窗再弹错误）；
      - 对话框内实时预览"将提交的内容"，所见即所交。
    """
    def __init__(self,title,specs,candidates,parent=None,summary=''):
        super().__init__(parent)
        self.setWindowTitle(title);self.resize(640,580)
        self.fields={};self.file_lists=[]
        layout=QVBoxLayout(self)
        if summary:
            head=BodyLabel(summary);head.setWordWrap(True)
            head.setStyleSheet('color:#162b40;padding:8px;background:#eaf1f8;border-radius:8px;')
            layout.addWidget(head)
        for spec in specs:
            kind=spec['kind'];key=spec['key'];label=spec.get('label',key);default=spec.get('default')
            required=spec.get('required',kind in ('files','choice')) and not spec.get('optional')
            title_text=label+(' *' if required else '（可选）')
            if kind=='files':
                layout.addWidget(BodyLabel(title_text+'（勾选至少一项）'))
                box=QWidget();bl=QVBoxLayout(box);bl.setContentsMargins(0,0,0,0)
                filter_edit=LineEdit();filter_edit.setPlaceholderText('输入关键字过滤下面的文件…')
                bl.addWidget(filter_edit)
                list_view=QListWidget();list_view.setUniformItemSizes(True);list_view.setMinimumHeight(160);list_view.setMaximumHeight(270);bl.addWidget(list_view);self.file_lists.append(list_view)
                checks=[]
                for item in candidates:
                    option=QListWidgetItem(f"{item.get('path','')}  〔文件标识 {item.get('inode','')}〕");option.setFlags(option.flags()|Qt.ItemFlag.ItemIsUserCheckable);option.setCheckState(Qt.CheckState.Unchecked);option.setToolTip(item.get('path',''));list_view.addItem(option)
                    checks.append((FileChoice(option),str(item.get('inode',''))))
                if not checks:bl.addWidget(CaptionLabel('没有匹配的候选文件。请查看扫描状态、文件类型和索引数量；引擎缺失与候选为空是不同情况。'))
                layout.addWidget(box);self.fields[key]=('files',checks)
                def apply_filter(text,checks=checks):
                    keyword=text.strip().lower()
                    for cb,_ in checks:cb.setVisible(not keyword or keyword in cb.text().lower())
                filter_edit.textChanged.connect(apply_filter)
            elif kind=='choice':
                layout.addWidget(BodyLabel(title_text))
                combo=QComboBox();combo.setMinimumWidth(380)
                value_key=spec.get('value','name')
                for item in candidates:combo.addItem(str(item.get(value_key) or item.get('name','')))
                combo.setEditable(bool(spec.get('editable')))
                if default:combo.setEditText(str(default))
                layout.addWidget(combo);self.fields[key]=('choice',combo)
            elif kind=='check':
                cb=CheckBox(label);cb.setChecked(bool(default));layout.addWidget(cb);self.fields[key]=('check',cb)
            elif kind=='float':
                edit=LineEdit();edit.setPlaceholderText(spec.get('placeholder') or '留空则不传')
                layout.addWidget(BodyLabel(title_text));layout.addWidget(edit);self.fields[key]=('float',edit)
            else:
                edit=TextEdit() if spec.get('multiline') else LineEdit()
                if spec.get('multiline'):edit.setMaximumHeight(150)
                if spec.get('placeholder') and not spec.get('multiline'):edit.setPlaceholderText(spec['placeholder'])
                if default is not None:edit.setPlainText(str(default)) if spec.get('multiline') else edit.setText(str(default))
                layout.addWidget(BodyLabel(title_text));layout.addWidget(edit);self.fields[key]=('text',edit)
            if kind!='files':
                field_widget=self.fields[key][1]
                bind_help(field_widget,label,spec.get('help') or ('设置本次“'+self.windowTitle()+'”的'+label+'，执行前核对参数预览。'),'plugin-arg:'+key)
            else:
                bind_help(list_view,label,spec.get('help') or '勾选本次处理文件；关键字只过滤显示，提交前核对已选项数量。','plugin-arg:'+key)
                bind_help(filter_edit,'候选文件筛选','按关键字过滤下面的候选项，不重新扫描镜像。')
            if spec.get('help'):
                help_label=CaptionLabel('说明：'+spec['help']);help_label.setWordWrap(True);layout.addWidget(help_label)
        layout.addWidget(BodyLabel('将提交的内容（自动生成，执行前可核对）：'))
        self.preview=QTextBrowser();self.preview.setReadOnly(True);self.preview.setMaximumHeight(110)
        layout.addWidget(self.preview)
        self._specs=specs
        for view in self.file_lists:view.itemChanged.connect(self.refresh_preview)
        for kind,widget in self.fields.values():
            if kind=='files':continue
            signal=getattr(widget,'textChanged',None) or getattr(widget,'currentTextChanged',None) or getattr(widget,'stateChanged',None)
            if signal:signal.connect(self.refresh_preview)
        self.refresh_preview()
        self.error=CaptionLabel('');self.error.setStyleSheet('color:#ba3030;');self.error.setWordWrap(True)
        layout.addWidget(self.error)
        layout.addLayout(dialog_button_row('执行',self.validate_and_accept,self.reject))
    def collect(self):
        out={}
        for key,(kind,widget) in self.fields.items():
            if kind=='files':out[key]=[inode for cb,inode in widget if cb.isChecked()]
            elif kind=='choice':out[key]=widget.currentText().strip()
            elif kind=='check':out[key]=widget.isChecked()
            elif kind=='float':
                value=widget.text().strip()
                if value:out[key]=float(value)
            elif isinstance(widget,TextEdit):out[key]=widget.toPlainText().strip()
            else:out[key]=widget.text().strip()
        return out
    def refresh_preview(self,*unused):
        try:values=self.collect()
        except ValueError:
            self.preview.setPlainText('（有数字项尚未填对，暂时无法生成预览）');return
        lines=[]
        for spec in self._specs:
            key=spec['key'];value=values.get(key)
            lines.append('  %s = %s'%(spec.get('label',key),self._display(value)))
        self.preview.setPlainText('\n'.join(lines) or '（无参数）')
    def _display(self,value):
        if isinstance(value,list):return '已选 %d 项'%len(value) if value else '（未选择）'
        if isinstance(value,bool):return '是' if value else '否'
        if value in (None,''):return '（空）'
        text=str(value)
        return text[:80]+'…' if len(text)>80 else text
    def validate_and_accept(self):
        """提交前统一校验：错误就地红字提示，不关窗、不弹额外对话框。"""
        self.error.setText('')
        try:values=self.collect()
        except ValueError:
            self.error.setText('校验未通过：数字项请填写正确的小数。');return
        import re as _re
        for spec in self._specs:
            key=spec['key'];kind=spec['kind']
            required=spec.get('required',kind in ('files','choice')) and not spec.get('optional')
            value=values.get(key)
            if required and value in (None,'',[]):
                self.error.setText('校验未通过：" %s " 是必填项，请补全后再执行。'%spec.get('label',key));return
            if kind=='files' and spec.get('max_items') and len(value)>spec['max_items']:
                self.error.setText('本次最多选择%d项，当前已选%d项；请缩小本次批次。'%(spec['max_items'],len(value)));return
            if kind=='float' and value is not None and key=='score' and not 0<=value<=1:
                self.error.setText('校验未通过："伪造概率"应在 0 到 1 之间。');return
            if kind=='text' and key=='domain' and value and not _re.fullmatch(
                    r'[A-Za-z0-9]([A-Za-z0-9\-]*[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9\-]*[A-Za-z0-9])?)+',value):
                self.error.setText('校验未通过：域名格式不正确（应形如 example.com，不带 http://）。');return
        self.accept()
    def values(self):
        values=self.collect()
        return {k:v for k,v in values.items() if v not in (None,'') or k in ('note','tool')}

class PluginDocsDialog(QDialog):
    """查看已安装插件的包内说明书（只读）。"""
    def __init__(self,info,parent=None):
        super().__init__(parent)
        self.setWindowTitle('插件说明书 · '+str(info.get('name','')))
        self.resize(720,600)
        layout=QVBoxLayout(self)
        head=BodyLabel(f"{info.get('name','')} · v{info.get('version','')} · ID：{info.get('id','')}")
        head.setWordWrap(True);head.setStyleSheet('color:#162b40;padding:8px;background:#eaf1f8;border-radius:8px;')
        layout.addWidget(head)
        docs=info.get('docs',{})
        usage=docs.get('USAGE.md') or docs.get('README.md') or '（插件包内未附说明书）'
        reader=QTextBrowser();reader.setReadOnly(True);reader.setPlainText(usage)
        layout.addWidget(reader,1)
        row=QHBoxLayout();close=PushButton('关闭');close.setStyleSheet('color:#162b40;')
        close.clicked.connect(self.reject);row.addStretch();row.addWidget(close);layout.addLayout(row)

class PluginInspectDialog(QDialog):
    """插件包只读预览：先看清单与包内说明书，再由用户决定是否安装。"""
    def __init__(self,info,archive,parent=None):
        super().__init__(parent)
        self.setWindowTitle('插件包预览 · 确认后再安装')
        self.resize(760,640);self.archive=archive
        layout=QVBoxLayout(self)
        head=BodyLabel(f"名称：{info.get('name')}\n版本：{info.get('version')} · API v{info.get('api_version')} · ID：{info.get('id')}\n"
                       f"声明权限：{', '.join(info.get('capabilities',[])) or '无'}\n"
                       f"动作：{', '.join(a.get('label',a.get('id','')) for a in info.get('actions',[])) or '无'}")
        head.setWordWrap(True);head.setStyleSheet('color:#162b40;padding:8px;background:#eaf1f8;border-radius:8px;')
        layout.addWidget(head)
        if info.get('already_installed'):
            warn=BodyLabel('注意：同名插件已安装，继续将覆盖现有版本。')
            warn.setStyleSheet('color:#a33;');layout.addWidget(warn)
        docs=info.get('docs',{})
        usage=docs.get('USAGE.md') or docs.get('README.md') or ''
        reader=QTextBrowser();reader.setReadOnly(True);reader.setPlainText(
            (info.get('description','')+'\n\n' if info.get('description') else '')+
            ('===== 包内使用说明书 =====\n\n'+usage if usage else '（插件包内未附说明书）'))
        layout.addWidget(reader,1)
        tip=CaptionLabel('第三方 Python 插件具有本机代码权限，不是沙箱；安装后默认关闭，需手动启用。请确认来源可信。')
        tip.setWordWrap(True);layout.addWidget(tip)
        self.install_row=dialog_button_row('确认信任并安装',self.accept,self.reject)
        layout.addLayout(self.install_row)

class ForensicWindow(FluentWindow):
    startup_ready=Signal()
    startup_failed=Signal(str)
    startup_stage=Signal(str)
    job_finished=Signal(str,object)
    task_progress=Signal(object)
    def __init__(self):
        super().__init__();self.setWindowTitle('证迹 ForensicTool · '+APP_VERSION)
        self.setWindowIcon(QIcon(str(BASE/'assets/app.svg')))
        self.setMicaEffectEnabled(False);self.setCustomBackgroundColor('#f2f6fb','#202020')
        self.resize(1440,940);self.setMinimumSize(1120,760)
        self._initial_geometry_applied=False
        self.pool=QThreadPool(self);self.pool.setMaxThreadCount(1)
        self.startup_gate=False;self.startup_complete=False;self._startup_catalog_loaded=False;self.startup_error=''
        self.job_finished.connect(self.check_startup_ready)
        self.cid='';self.actor='';self.token='';self.page_number=1;self.file_rows=[];self.candidates=[];self.link_rows=[]
        self.last_report=None;self.active_task='';self.jobs=[];self.actions=[];self.busy=False
        self.evidence_meta=None
        self.page_statuses=[];self.case_boxes=[];self.hints=[];self.progress_bars=[];self.last_result=None
        self.create_evidence_page();self.create_related_page();self.create_review_page();self.create_timeline_page();self.create_report_page()
        self.create_plugins_page()
        from workflow_ui import PluginFlow
        self.workflow_page,workflow_layout=self.page('pluginPipeline','插件流水线','SYNC')
        self.workflow_hub=PluginFlow(self,hub=True);workflow_layout.addWidget(self.workflow_hub)
        self.ai_settings_page=QDialog(self);self.ai_settings_page.setObjectName('aiConfigurationDialog')
        self.ai_settings_page.setWindowTitle('AI配置 · 插件中心');self.ai_settings_page.resize(1080,760)
        ai_layout=QVBoxLayout(self.ai_settings_page);ai_layout.setContentsMargins(20,18,20,18)
        header=PageHeader('AI配置','ROBOT');header.caption.setText('插件中心  /  AI案件助手  /  配置');ai_layout.addWidget(header)
        self.ai_settings=AISettings(self);ai_layout.addWidget(self.ai_settings,1)
        close=PushButton('关闭设置');close.clicked.connect(self.ai_settings_page.close);ai_layout.addWidget(close,0,Qt.AlignmentFlag.AlignRight)
        from software_assistant_ui import AssistantPanel
        self.assistant_page,assistant_layout=self.page('softwareAssistant','软件助手','ROBOT')
        self.software_assistant=AssistantPanel(self,assistant_layout);assistant_layout.addWidget(self.software_assistant)
        self._ai_settings_available=False
        self.stackedWidget.currentChanged.connect(self.plugin_route_changed)
        self.task_progress.connect(self.display_progress,Qt.ConnectionType.QueuedConnection)
        self.navigationInterface.setExpandWidth(218)
        self.navigationInterface.setMinimumExpandWidth(900)
        self.navigation_start_timer=QTimer(self);self.navigation_start_timer.setSingleShot(True)
        self.navigation_start_timer.timeout.connect(lambda:self.navigationInterface.expand(useAni=False));self.navigation_start_timer.start(250)
        self.switchTo(self.evidence_page)
        QTimer.singleShot(100,self.initialize)
    def page(self,name,title,icon):
        page=QWidget();page.setObjectName(name);shell=QVBoxLayout(page);shell.setContentsMargins(0,0,0,0)
        scroll=ScrollArea(page);scroll.setWidgetResizable(True);scroll.setFrameShape(ScrollArea.Shape.NoFrame)
        body=QWidget();body.setObjectName(name+'Body');scroll.setWidget(body)
        from workflow_ui import TaskLog
        vertical=QSplitter(Qt.Orientation.Vertical);vertical.setChildrenCollapsible(False);vertical.addWidget(scroll)
        log=TaskLog(self);self.page_statuses.append(log);vertical.addWidget(log);vertical.setStretchFactor(0,1);vertical.setStretchFactor(1,0);vertical.setSizes([600,240]);shell.addWidget(vertical)
        body.setAttribute(Qt.WidgetAttribute.WA_StyledBackground,True)
        body.setStyleSheet(f'QWidget#{name}Body {{background-color:#f4f7fb;}}')
        layout=QVBoxLayout(body);layout.setContentsMargins(24,20,24,20);layout.setSpacing(14)
        header=PageHeader(title,icon);self.hints.append(header.context);layout.addWidget(header)
        progress=TaskProgressBar();progress.setRange(0,0);progress.hide();self.progress_bars.append(progress);layout.addWidget(progress)
        self.addSubInterface(page,getattr(FluentIcon,icon,FluentIcon.DOCUMENT),title)
        nav=self.navigationInterface.widget(name)
        if nav:bind_help(nav,title,help_catalog()["buttons"].get(title,"进入“"+title+"”功能页面，按页面说明操作。"),"page:"+name)
        return page,layout
    def button(self,caption,fn,primary=False):
        button=(PrimaryPushButton if primary else PushButton)(caption)
        if caption in help_catalog()['buttons']:bind_help(button,caption,help_catalog()['buttons'][caption])
        button.clicked.connect(lambda checked=False:fn());self.actions.append(button);return button
    def row(self,layout,*widgets):
        row=QHBoxLayout()
        for widget in widgets:row.addWidget(widget)
        row.addStretch();layout.addLayout(row);return row
    def notice(self,text):
        label=BodyLabel(text);label.setWordWrap(True);label.setStyleSheet('color:#53687a;padding:10px;background:#eaf1f8;border-radius:8px;')
        return label
    def create_evidence_page(self):
        self.evidence_page,l=self.page('evidence','案件与证据','FOLDER')
        self.case_combo=ComboBox();self.case_combo.setMinimumWidth(430);self.case_combo.currentIndexChanged.connect(self.select_case)
        self.row(l,self.case_combo,self.button('新建案件',self.new_case,True),self.button('刷新案件',self.refresh_cases),self.button('切换操作身份',self.switch_actor))
        self.image_path=LineEdit();self.image_path.setPlaceholderText('选择原始磁盘镜像；镜像保存在案件库以外')
        self.offset=ReadableSpinBox();self.offset.setRange(0,2147483647);self.offset.setPrefix('起始扇区（0自动） ')
        self.row(l,self.image_path,self.button('选择镜像',self.choose_image),self.offset,self.button('仅加载并固定 SHA-256',self.load_image))
        self.partition_combo=QComboBox();self.partition_combo.setMinimumWidth(360);self.partition_combo.addItem('自动选择可读取的主数据分区',0)
        self.partition_combo.currentIndexChanged.connect(lambda i:self.offset.setValue(int(self.partition_combo.itemData(i) or 0)))
        self.row(l,self.partition_combo,self.button('识别分区',self.scan_partitions),self.button('加载并建立索引（连续校验）',lambda:self.load_image(True),True),self.button('NTFS属性与变体',self.show_ntfs_records))
        self.hash_panel=TextEdit();self.hash_panel.setReadOnly(True);self.hash_panel.setMinimumHeight(190)
        self.hash_panel.setPlaceholderText('加载镜像后显示登记位置、固定摘要及校验结果。')
        l.addWidget(self.hash_panel)
        self.row(l,self.button('文件系统技术详情（可选）',self.show_image_technical))
        self.query=LineEdit();self.query.setPlaceholderText('搜索镜像内路径');self.suffix=LineEdit();self.suffix.setPlaceholderText('后缀，如 .txt');self.suffix.setMaximumWidth(130)
        self.row(l,self.button('校验并建立索引',lambda:self.operation('index'),True),self.query,self.suffix,
            self.button('查询',lambda:self.files(1)),self.button('重新计算并验证 SHA-256',lambda:self.operation('verify')))
        splitter=QSplitter(Qt.Orientation.Horizontal)
        self.directory_tree=TreeWidget();self.directory_tree.setHeaderLabel('当前结果目录导航');self.directory_tree.setMinimumWidth(170)
        self.directory_tree.itemClicked.connect(self.directory_selected);splitter.addWidget(self.directory_tree)
        self.files_table=table(['镜像内路径','文件标识（inode）','字节数','修改 UTC','访问 UTC','元数据变化 UTC'])
        self.files_table.setColumnWidth(0,270);self.files_table.itemSelectionChanged.connect(self.file_selected)
        self.files_table.itemDoubleClicked.connect(self.preview_clicked_item)
        splitter.addWidget(self.files_table)
        splitter.setSizes([190,900]);l.addWidget(splitter,1)
        self.file_detail=CaptionLabel('选中文件可查看来源，或导出经过校验的副本。');self.file_detail.setWordWrap(True);l.addWidget(self.file_detail)
        self.row(l,self.button('上一页',lambda:self.files(max(1,self.page_number-1))),self.button('下一页',lambda:self.files(self.page_number+1)),
            self.button('预览选中文件（双击亦可）',self.preview_selected,True),self.button('预览本地文件',self.preview_local),
            self.button('导出选中文件',self.export_selected),self.button('用选中文件登记线索',self.use_source))
        self.evidence_status=self.notice('索引查询与完整哈希验证分别呈现。');l.addWidget(self.evidence_status)
        self.progress=TaskProgressBar();self.progress.setRange(0,0);self.progress.hide();l.addWidget(self.progress)
        self.status=BodyLabel('正在启动本机取证引擎…');self.status.setWordWrap(True)
        self.cancel_button=PushButton('请求取消当前任务');self.cancel_button.clicked.connect(self.cancel_task);self.cancel_button.setEnabled(False)
        self.row(l,self.status,self.cancel_button)
    def create_related_page(self):
        self.related_page,l=self.page('related','案件关联','LINK')
        l.addWidget(self.notice('按有来源线索查找关联候选。账号或邮箱重合不代表同一人；确认和撤销均保留审计。'))
        self.row(l,self.button('从文本提取线索',lambda:self.operation('extract_clues'),True),self.button('查找关联候选',self.related),self.button('查看已确认关联',self.load_links),self.button('本机账户授权',self.share))
        form=QFormLayout();self.clue_source=LineEdit();self.clue_source.setPlaceholderText('在证据页面选中文件后点击登记线索')
        self.clue_kind=ComboBox();self.clue_kind.addItems(['account','phone','email','domain','sha256'])
        self.clue_value=LineEdit();self.clue_locator=LineEdit();self.clue_locator.setPlaceholderText('例如：第3行；需实际核实')
        form.addRow('来源文件',self.clue_source);form.addRow('线索类型',self.clue_kind);form.addRow('线索值',self.clue_value);form.addRow('来源定位',self.clue_locator);l.addLayout(form)
        self.row(l,self.button('登记人工线索',self.add_clue))
        self.related_table=table(['类型','相同线索','目标案件','本案来源与定位','对照来源与定位']);l.addWidget(self.related_table,1)
        self.row(l,self.button('确认选中案件关联',self.confirm_link,True))
        self.links_table=table(['关联编号','起始案件','目标案件','确认依据']);self.links_table.setMaximumHeight(190);l.addWidget(self.links_table)
        self.row(l,self.button('撤销选中关联',self.revoke_link))
        self.related_status=self.notice('选择案件后，可按规则提取正常 UTF-8 TXT/CSV 中的有限类型线索。');l.addWidget(self.related_status)
    def create_review_page(self):
        self.review_page,l=self.page('review','交付复核','CERTIFICATE')
        l.addWidget(self.notice('统一检查原镜像、已登记导出副本和审计链。先定位失败项，再显示可能原因与建议核查步骤。'))
        self.row(l,self.button('执行案件交付复核',lambda:self.operation('review'),True),self.button('打开 Git 插件',lambda:self.open_plugin('git_snapshot')))
        self.review_summary=SubtitleLabel('尚未执行本次复核');l.addWidget(self.review_summary)
        self.review_table=table(['对象','结论','位置','检查结果']);self.review_table.setMaximumHeight(280);self.review_table.itemSelectionChanged.connect(self.review_selected);l.addWidget(self.review_table)
        self.review_detail=TextEdit();self.review_detail.setReadOnly(True);self.review_detail.setMinimumHeight(260);self.review_detail.setPlaceholderText('选中检查项，在这里查看摘要差异、异常位置、可能原因及核查建议。');l.addWidget(self.review_detail,1)
        self.checks=[];self.review_footer=CaptionLabel('本机原件、副本与审计复核不依赖互联网。');self.review_footer.setWordWrap(True);l.addWidget(self.review_footer)
    def create_timeline_page(self):
        self.timeline_page,l=self.page('timeline','时间线与审计','HISTORY')
        self.row(l,self.button('生成时间线',lambda:self.operation('timeline'),True),self.button('查看审计日志',lambda:self.operation('audit')))
        self.event_notice=self.notice('文件时间不单独证明行为或因果关系。时间线使用 UTC，缺失值不构造事件。');l.addWidget(self.event_notice)
        self.events_table=table(['时间 UTC','事件类型','证据路径']);l.addWidget(self.events_table,1)
    def create_report_page(self):
        self.report_page,l=self.page('reports','报告中心','DOCUMENT')
        self.row(l,self.button('生成有引用的 Markdown 报告',lambda:self.operation('report'),True),self.button('打开已生成报告',self.open_report),self.button('打开案件成果',self.open_case_outputs))
        self.outputs_notice=self.notice('全部成果统一汇集到当前案件的“成果”文件夹：报告、导出副本、插件结果、审计和时间线。内部工作记录保留用于复核，原始镜像不复制；点击“打开案件成果”查看。');l.addWidget(self.outputs_notice)
        self.report_view=TextEdit();self.report_view.setReadOnly(True);self.report_view.setMinimumHeight(360);l.addWidget(self.report_view,1)
        self.references=table(['证据编号','来源文件','定位','提取方法']);self.references.setMaximumHeight(190);self.references.itemDoubleClicked.connect(self.reference_selected);l.addWidget(self.references)
        l.addWidget(CaptionLabel('双击引用可返回证据列表定位来源。所有输出均保存在当前案件目录。'))
    def open_browser_records(self):
        if self.busy or not self.require_case():return
        from browser_records_ui import BrowserRecordsDialog
        dialog=BrowserRecordsDialog(self);dialog.exec()
    def open_plugin_records(self,pid):
        if self.busy or not self.require_case():return
        if pid=='browser_traces':return self.open_browser_records()
        from plugin_records_ui import PluginRecordsDialog
        dialog=PluginRecordsDialog(self,pid,DATA/'cases'/self.cid);dialog.exec()
    def open_case_outputs(self):
        if self.busy:self.log_task('当前任务尚未结束，成果会在完成后自动归集。');return
        if not self.require_case():return
        cid=self.cid
        def collect():
            ident=self.api('cases/'+cid+'/outputs/collect',{})['task_id'];self.active_task=ident
            while True:
                state=self.api('tasks/'+ident)
                if state['status']=='completed':return state['result']
                if state['status']!='running':raise RuntimeError(state.get('error','成果归集未完成'))
                time.sleep(.2)
        def show(result):
            self.outputs_notice.setText('本案成果：'+result['directory']+'。报告、导出副本与插件结果已分类归集；打开“成果目录.html”可查看完整目录。')
            self.log_task('成果文件夹：'+result['directory']+'；共 '+str(result['files'])+' 份文件。')
            QDesktopServices.openUrl(QUrl.fromLocalFile(result['directory']))
        self.job('更新并打开案件成果',collect,show)
    def api(self,path,body=None,quiet=False):
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        payload=json.dumps(body,ensure_ascii=False).encode('utf-8') if body is not None else None
        request=urllib.request.Request(URL+'/api/'+path,data=payload,headers={'Authorization':'Bearer '+self.token,'Content-Type':'application/json'})
        try:
            with opener.open(request,timeout=30) as response:
                result=json.load(response)
            if not quiet and path.startswith('tasks/') and isinstance(result,dict) and result.get('progress'):
                sequences=getattr(self,'_progress_sequences',{});self._progress_sequences=sequences
                events=result.get('events',[])
                if events:
                    for event in events:
                        if event['seq']>sequences.get(path,0):
                            self.task_progress.emit(event);sequences[path]=event['seq']
                else:self.task_progress.emit(result['progress'])
            return result
        except urllib.error.HTTPError as error:
            try:message=json.loads(error.read()).get('detail',str(error))
            except Exception:message=str(error)
            raise RuntimeError(str(message)) from error
    def create_plugins_page(self):
        self.plugins_page,l=self.page('plugins','插件中心','APPLICATION')
        metrics=QHBoxLayout();self.plugin_metrics=[]
        for title,symbol in [('已安装','APPLICATION'),('已启用','ACCEPT'),('未启用','PAUSE')]:
            card=MetricCard(title,symbol);metrics.addWidget(card);self.plugin_metrics.append(card)
        l.addLayout(metrics)
        self.plugin_overview=CaptionLabel('管理扩展能力 · 功能请从左侧插件页面进入');l.addWidget(self.plugin_overview)
        self.plugin_combo=ComboBox();self.plugin_combo.setMinimumWidth(300);self.plugin_combo.currentIndexChanged.connect(self.plugin_selected)
        self.plugin_combo.setParent(self.plugins_page);self.plugin_combo.hide()
        self.row(l,self.button('安装插件',self.install_plugin,True),self.button('刷新列表',self.refresh_plugins))
        split=QSplitter(Qt.Orientation.Horizontal);l.addWidget(split,1)
        library=Surface();ll=QVBoxLayout(library);ll.setContentsMargins(14,16,14,14);ll.addWidget(BodyLabel('已安装插件'))
        self.plugin_search=LineEdit();self.plugin_search.setPlaceholderText('搜索插件名称');self.plugin_search.textChanged.connect(self.filter_plugin_library);ll.addWidget(self.plugin_search)
        self.plugin_library=QListWidget();self.plugin_library.setObjectName('pluginLibrary');self.plugin_library.setMinimumHeight(330);self.plugin_library.currentRowChanged.connect(self.select_library_plugin);ll.addWidget(self.plugin_library,1)
        library.setMinimumWidth(245);library.setMaximumWidth(330);split.addWidget(library)
        detail=Surface();dl=QVBoxLayout(detail);dl.setContentsMargins(22,20,22,20);dl.setSpacing(14);split.addWidget(detail);split.setStretchFactor(1,1);split.setSizes([290,800])
        self.plugin_detail_title=SubtitleLabel('插件详情');dl.addWidget(self.plugin_detail_title)
        self.plugin_state=BodyLabel('尚未选择插件');dl.addWidget(self.plugin_state)
        self.plugin_description=BodyLabel('选择已安装插件管理配置。');self.plugin_description.setWordWrap(True);dl.addWidget(self.plugin_description)
        self.row(dl,self.button('使用说明',self.show_plugin_docs),self.button('卸载插件',self.uninstall_plugin))
        self.plugin_settings_widget=QWidget();sl=QVBoxLayout(self.plugin_settings_widget);sl.setContentsMargins(0,12,0,0);dl.addWidget(self.plugin_settings_widget)
        sl.addWidget(BodyLabel('当前账户设置'))
        self.plugin_enabled=CheckBox('启用此插件');sl.addWidget(self.plugin_enabled)
        self.plugin_form=QFormLayout();sl.addLayout(self.plugin_form);self.plugin_fields={};self.plugin_rows=[]
        self.clear_key_button=self.button('清除模型密钥',self.clear_plugin_key)
        self.deepseek_defaults_button=self.button('填入DeepSeek默认配置',self.set_deepseek_defaults)
        self.row(sl,self.button('保存配置',self.save_plugin,True),self.deepseek_defaults_button,self.clear_key_button);sl.addStretch();dl.addStretch()
        note=CaptionLabel('卸载保留案件和历史产物。第三方插件安装前请先查看说明与权限。');note.setWordWrap(True);dl.addWidget(note)
        self.plugin_workspaces={};self._plugin_group_header=None
        self._placeholder_plugin_view=self.make_plugin_workspace();self._active_plugin_view=self._placeholder_plugin_view
        self.__dict__.update(self._placeholder_plugin_view);self.plugin_tabs.setParent(self);self.plugin_tabs.hide()
    def select_library_plugin(self,index):
        item=self.plugin_library.item(index)
        if item:self.plugin_combo.setCurrentIndex(self.plugin_combo.findData(item.data(Qt.ItemDataRole.UserRole)))
    def filter_plugin_library(self,text):
        query=text.strip().casefold()
        for i in range(self.plugin_library.count()):
            item=self.plugin_library.item(i);item.setHidden(query not in item.text().casefold())

    def make_plugin_workspace(self):
        previous={name:getattr(self,name) for name in PLUGIN_VIEW_FIELDS if hasattr(self,name)}
        self.plugin_tabs=QTabWidget();self.plugin_tabs.setDocumentMode(True)
        self.plugin_tabs.setStyleSheet('QTabWidget::pane{border:1px solid #dae4ef;border-radius:8px;background:white;} QTabBar::tab{padding:10px 20px;color:#53687a;} QTabBar::tab:selected{color:#146c94;background:#eaf3fb;}')
        work=QWidget();wl=QVBoxLayout(work);wl.setContentsMargins(0,12,0,0);wl.setSpacing(12)
        self.plugin_tabs.addTab(work,'工作区');self.review_buttons=[]
        split=QSplitter(Qt.Orientation.Horizontal)
        rail=Surface();rail.setMinimumWidth(256);rail.setMaximumWidth(340);left=QVBoxLayout(rail);left.setContentsMargins(12,14,12,12);left.setSpacing(10)
        from ai_flow_ui import AIFlowPanel
        self.plugin_rail=rail;self.plugin_flow=AIFlowPanel(self);self.plugin_flow.advanced.toggled.connect(rail.setVisible);wl.addWidget(self.plugin_flow);self.plugin_flow.hide();wl.addWidget(split,1)
        from workflow_ui import PluginFlow
        self.plugin_workflow=PluginFlow(self);self.plugin_workflow.advanced.toggled.connect(rail.setVisible);wl.insertWidget(1,self.plugin_workflow);self.plugin_workflow.hide()
        left.addWidget(BodyLabel('选择操作'));left.addWidget(CaptionLabel('点击卡片查看说明或设置参数'))
        self.plugin_action_search=LineEdit();self.plugin_action_search.setPlaceholderText('搜索操作，如自检、代理');self.plugin_action_search.textChanged.connect(self.filter_plugin_actions);left.addWidget(self.plugin_action_search)
        self.ai_controls_open=False;self.ai_controls_button=self.button('问题模板与工具选项',self.toggle_ai_controls);left.addWidget(self.ai_controls_button)
        self.ai_prompt_presets=ComboBox();self.ai_prompt_presets.addItems(['选择分析问题模板…','证据问答：线索与来源','证据问答：假设核查','MCP代理：交付与审计复核','MCP代理：查文件与读取记录'])
        self.ai_prompt_presets.currentIndexChanged.connect(self.apply_ai_prompt_preset);left.addWidget(self.ai_prompt_presets)
        self.plugin_prompt=TextEdit();self.plugin_prompt.setMaximumHeight(95);self.plugin_prompt.setPlaceholderText('填写分析问题或操作目标');left.addWidget(self.plugin_prompt)
        self.plugin_tool_boxes={};tools=QtFlowLayout()
        for name,label in [('search_evidence','文件查询'),('verify_case','完整交付复核'),('get_audit_log','审计记录'),('get_timeline','时间线'),('get_analysis_context','分析资料包'),('generate_report_draft','模板报告'),('software_catalog','本体目录'),('software_execute','操作本体'),('plugin_catalog','插件目录'),('plugin_execute','调用插件'),('plugin_manage','管理插件'),('web_search','联网搜索'),('learning_material','教学资料'),('software_help','软件知识'),('read_tool_result','完整结果分页'),('media_capabilities','媒体能力'),('analyze_media','媒体智能识别')]:
            box=CheckBox(label);box.setChecked(name!='generate_report_draft');tools.addWidget(box);self.plugin_tool_boxes[name]=box
        self.plugin_tools_panel=QWidget();self.plugin_tools_panel.setLayout(tools);left.addWidget(self.plugin_tools_panel)
        action_scroll=ScrollArea();action_scroll.setWidgetResizable(True);action_scroll.setFrameShape(ScrollArea.Shape.NoFrame)
        action_body=QWidget();self.plugin_actions_layout=QVBoxLayout(action_body);self.plugin_actions_layout.setContentsMargins(0,0,4,0);self.plugin_actions_layout.setSpacing(9);self.plugin_actions_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        action_scroll.setWidget(action_body);left.addWidget(action_scroll,1);self.plugin_action_buttons=[];split.addWidget(rail)
        output=Surface();right=QVBoxLayout(output);right.setContentsMargins(14,14,14,12);right.setSpacing(10)
        heading=QHBoxLayout();heading.addWidget(SubtitleLabel('分析结果'));heading.addStretch()
        copy=self.button('复制当前结果',lambda:QApplication.clipboard().setText(self.plugin_output.toPlainText()));heading.addWidget(copy);right.addLayout(heading)
        self.plugin_output=TextEdit();self.plugin_output.setReadOnly(True);self.plugin_output.setMinimumHeight(380)
        self.plugin_output.setPlaceholderText('从左侧选择操作开始。\n\n完成后，这里会显示结论、下一步建议与处理状态；引用来源及工具过程可切换查看。')
        self.ai_results=AIResults(self.plugin_output);self.plugin_flow.result_view=self.ai_results;right.addWidget(self.ai_results,1)
        self.plugin_artifacts_layout=QtFlowLayout();right.addLayout(self.plugin_artifacts_layout)
        footer=QHBoxLayout();caption=CaptionLabel('操作记录保存在当前案件');caption.setWordWrap(True);footer.addWidget(caption,1);footer.addWidget(self.button('取消任务',self.cancel_task));right.addLayout(footer)
        split.addWidget(output);split.setStretchFactor(1,1);split.setSizes([285,810])
        self.task_history=table(['时间','任务','状态','案件']);self.task_history.setMinimumHeight(240)
        self.plugin_tabs.addTab(self.task_history,'本插件任务记录')
        annotate_owner(self)
        result={name:getattr(self,name) for name in PLUGIN_VIEW_FIELDS}
        self.__dict__.update(previous)
        return result

    def record_task(self,caption,state):
        row=self.task_history.rowCount();self.task_history.insertRow(row)
        for column,value in enumerate([datetime.now().strftime('%H:%M:%S'),caption,state,self.cid or '未选择']):
            self.task_history.setItem(row,column,QTableWidgetItem(value))
        if self.task_history.rowCount()>100:self.task_history.removeRow(0)
        self.task_history.scrollToBottom()
    def filter_plugin_actions(self,text):
        query=text.strip().casefold()
        for button in self.plugin_action_buttons:button.setVisible(query in button.text().casefold())
    def open_plugins(self):
        self.switchTo(self.plugins_page);self.refresh_plugins()
    def bind_plugin_workspace(self,view):
        if self._active_plugin_view is not view:
            self._active_plugin_view.update({key:getattr(self,key) for key in PLUGIN_VIEW_FIELDS})
            self.__dict__.update(view);self._active_plugin_view=view
    def sync_plugin_navigation(self,rows):
        installed={r['id'] for r in rows}
        for pid in list(self.plugin_workspaces):
            if pid in installed:continue
            item=self.plugin_workspaces.pop(pid);page=item['page']
            if self.stackedWidget.currentWidget()==page:self.switchTo(self.plugins_page)
            if self._active_plugin_view is item['view']:self.bind_plugin_workspace(self._placeholder_plugin_view)
            self.actions=[w for w in self.actions if not page.isAncestorOf(w)]
            self.hints=[w for w in self.hints if not page.isAncestorOf(w)]
            self.progress_bars=[w for w in self.progress_bars if not page.isAncestorOf(w)]
            self.removeInterface(page,True)
        if self._plugin_group_header is None:self._plugin_group_header=self.navigationInterface.addItemHeader('插件功能')
        self._plugin_group_header.setVisible(bool(rows))
        titles={'ai_assistant':'AI案件助手','git_snapshot':'Git存证','media_transcribe':'OCR与语音转写','media_deepfake':'音视频鉴伪','browser_traces':'浏览器痕迹','report_redact':'报告脱敏'}
        icons={'ai_assistant':'ROBOT','git_snapshot':'HISTORY','media_transcribe':'DOCUMENT','media_deepfake':'VIDEO','browser_traces':'GLOBE','report_redact':'HIDE'}
        for row in rows:
            pid=row['id']
            if pid in self.plugin_workspaces:continue
            page,layout=self.page('plugin_'+pid,titles.get(pid,row['name']),icons.get(pid,'APPLICATION'))
            description=BodyLabel(row['description']);description.setWordWrap(True);layout.addWidget(description)
            state=BodyLabel('');bar=QHBoxLayout();bar.addWidget(state);bar.addStretch()
            config=PushButton('插件设置');config.clicked.connect(lambda checked=False,p=pid:self.manage_plugin(p));bar.addWidget(config);layout.addLayout(bar)
            view=self.make_plugin_workspace();layout.addWidget(view['plugin_tabs'],1)
            self.plugin_workspaces[pid]=dict(page=page,view=view,description=description,state=state,signature=None)
        self._ai_settings_available='ai_assistant' in installed
        if not self._ai_settings_available:self.ai_settings_page.close()
    def plugin_route_changed(self,*unused):
        page=self.stackedWidget.currentWidget()
        for pid,item in self.plugin_workspaces.items():
            if item['page']==page:
                index=self.plugin_combo.findData(pid)
                if index!=self.plugin_combo.currentIndex():self.plugin_combo.setCurrentIndex(index)
                else:self.plugin_selected()
                return
    def open_plugin(self,pid):
        item=self.plugin_workspaces.get(pid)
        if not item:
            self.switchTo(self.plugins_page);QMessageBox.information(self,'插件未安装','请先在插件中心安装相应插件。');return
        self.plugin_combo.setCurrentIndex(self.plugin_combo.findData(pid));self.plugin_selected();self.switchTo(item['page'])
    def manage_plugin(self,pid):
        self.plugin_combo.setCurrentIndex(self.plugin_combo.findData(pid));self.plugin_selected();self.switchTo(self.plugins_page)
    def open_ai_settings(self):
        if not self._ai_settings_available:return
        self.manage_plugin('ai_assistant')
        area=self.screen().availableGeometry();self.ai_settings_page.resize(min(1080,area.width()-70),min(800,area.height()-70))
        self.ai_settings_page.show();self.ai_settings_page.raise_();self.ai_settings_page.activateWindow();self.ai_settings.reload()
    def toggle_ai_controls(self):
        self.ai_controls_open=not self.ai_controls_open
        for widget in (self.ai_prompt_presets,self.plugin_prompt,self.plugin_tools_panel):widget.setVisible(self.ai_controls_open)
        self.ai_controls_button.setText('预设问题与本轮工具（收起）' if self.ai_controls_open else '预设问题与本轮工具（展开）')
    def open_ai_function(self,action_id):
        self.ai_settings_page.hide()
        index=self.plugin_combo.findData('ai_assistant')
        if index<0:return
        self.open_plugin('ai_assistant')
        action=next((a for a in self.current_plugin()['actions'] if a['id']==action_id),None)
        if action:self.ai_action_dialog(action)
    def uninstall_plugin(self):
        row=self.current_plugin()
        if not row:return
        pid=row['id']
        if QMessageBox.question(self,'卸载插件',f'卸载“{row["name"]}”？\n左侧对应功能页将移除，案件与历史产物保留；代码移入本机卸载存档。')!=QMessageBox.StandardButton.Yes:return
        def remove():
            result=self.api(f'plugins/{pid}/uninstall',{});return dict(result=result,plugins=self.api('plugins'))
        def removed(value):
            self.fill_plugins(value['plugins']);self.switchTo(self.plugins_page)
            self.plugin_overview.setText(value['result'].get('note','插件已卸载。'))
        self.job('卸载插件',remove,removed)
    def plugin_inventory_stamp(self):
        files=[]
        for path in sorted((BASE/'plugins').glob('*/manifest.json')):
            try:stat=path.stat();files.append((path.parent.name,stat.st_mtime_ns,stat.st_size))
            except OSError:continue
        state=DATA/'plugins.json'
        try:stamp=state.stat().st_mtime_ns
        except OSError:stamp=None
        return tuple(files),stamp
    def check_plugin_inventory(self):
        if self.busy or not self.token:return
        stamp=self.plugin_inventory_stamp()
        if stamp!=getattr(self,'_plugin_inventory_seen',None):
            self._plugin_inventory_seen=stamp;self.refresh_plugins()
    def ai_action_dialog(self,action):
        from ai_workspace_ui import wrap_text
        row=self.current_plugin()
        if not row:return
        descriptions={
            'engine_status':'检查配置和本机依赖，不联网，也不读取模型回答。',
            'test_connection':'发送一条固定测试文字，检查当前模型连接；不发送案件资料。',
            'list_sources':'扫描当前案件索引，列出可用于AI分析的文档。',
            'prepare_context':'选择文档并整理已有OCR、浏览器等记录，离线生成可预览的资料包。',
            'evidence_qa':'针对最近预览的资料包回答问题。结论、来源分别展示，不自动执行取证工具。',
            'report_draft':'使用已登记线索、来源和初步判断生成草稿；请人工核对模型解释。',
            'agent_analyze':'通过MCP调用本体和其他插件。权限、案件范围及次数由独立AI配置页控制，实际操作会留痕。',
            'qa_history':'查看当前案件最近的问答记录、模型和保存位置，不联网。',
            'tutor':'结合内置课程解释软件原理、具体操作与验收方法。教学本身不会自动修改案件。',
            'learning_status':'查看课程与学习记录。课程完成是用户自评，不等于实操自动验收。',
            'web_search':'按独立搜索配置查询公开资料，显示标题、链接与摘要；查询词会发给搜索服务。'}
        d=QDialog(self);d.setWindowTitle(action['label']);d.resize(740,430);layout=QVBoxLayout(d)
        info=QTextBrowser();info.setMaximumHeight(150);info.setHtml('<h3>'+wrap_text(action['label'])+'</h3><p>'+wrap_text(descriptions.get(action['id'],row['description']))+'</p>');layout.addWidget(info)
        edit=None
        if action.get('prompt'):
            from backend.agent_templates import DEFAULTS
            edit=TextEdit();edit.setPlaceholderText('填写具体问题或操作目标');edit.setPlainText(self.plugin_prompt.toPlainText() or (DEFAULTS['full_analysis'] if action['id']=='agent_analyze' else ''));layout.addWidget(edit)
        local_tools={}
        if action['id']=='agent_analyze':
            d.resize(800,620);layout.addWidget(BodyLabel('本轮允许的工具（具体操作权限仍按独立配置页执行）'))
            panel=QWidget();flow=QtFlowLayout();panel.setLayout(flow)
            for key,box in self.plugin_tool_boxes.items():
                item=CheckBox(box.text());item.setChecked(box.isChecked());flow.addWidget(item);local_tools[key]=item
            layout.addWidget(panel)
        settings=self.button('在插件中心配置AI',lambda:(d.reject(),self.open_ai_settings()));layout.addWidget(settings)
        if settings in self.actions:self.actions.remove(settings)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel);buttons.button(QDialogButtonBox.StandardButton.Ok).setText('开始');buttons.accepted.connect(d.accept);buttons.rejected.connect(d.reject);layout.addWidget(buttons)
        if d.exec()==QDialog.DialogCode.Accepted:
            if edit:self.plugin_prompt.setPlainText(edit.toPlainText())
            for key,box in local_tools.items():self.plugin_tool_boxes[key].setChecked(box.isChecked())
            self.run_plugin(action)
    def refresh_plugins(self):
        self.job('读取插件清单',lambda:self.api('plugins'),self.fill_plugins)
    def fill_plugins(self,rows):
        self._plugin_inventory_seen=self.plugin_inventory_stamp()
        self.plugin_overview.setText(f'已安装 {len(rows)} 个插件  ·  当前身份启用 {sum(bool(r["enabled"]) for r in rows)} 个  ·  功能在左侧独立页面')
        if hasattr(self,'workflow_hub'):self.workflow_hub.inventory(rows)
        self.plugin_rows=rows;old=self.plugin_combo.currentData();self.plugin_combo.blockSignals(True);self.plugin_combo.clear()
        for row in rows:self.plugin_combo.addItem(row['name']+' · '+row['version'],userData=row['id'])
        self.plugin_library.blockSignals(True);self.plugin_library.clear()
        for row in rows:
            item=QListWidgetItem(ui_icon(ICONS.get(row['id'],'APPLICATION')).icon(),row['name']+'\n'+row['version']+'  ·  '+('已启用' if row['enabled'] else '未启用'));item.setData(Qt.ItemDataRole.UserRole,row['id']);item.setSizeHint(QSize(220,76));self.plugin_library.addItem(item)
        self.plugin_library.blockSignals(False);self.filter_plugin_library(self.plugin_search.text())
        enabled=sum(bool(r['enabled']) for r in rows)
        for card,value in zip(self.plugin_metrics,(len(rows),enabled,len(rows)-enabled)):card.setValue(value)
        self.plugin_combo.setCurrentIndex(max(0,self.plugin_combo.findData(old)));self.plugin_combo.blockSignals(False)
        self.sync_plugin_navigation(rows);self.plugin_selected()
        self.plugin_route_changed()
    def current_plugin(self):
        return next((r for r in self.plugin_rows if r['id']==self.plugin_combo.currentData()),None)
    def plugin_selected(self,*args):
        for edit in getattr(self,'plugin_fields',{}).values():
            if edit.parent()==self.plugin_settings_widget:edit.deleteLater()
        while self.plugin_form.rowCount():self.plugin_form.removeRow(0)
        self.plugin_fields={}
        row=self.current_plugin()
        if not row:
            self.bind_plugin_workspace(self._placeholder_plugin_view);self.plugin_description.setText('尚未安装插件，请先安装插件包。');self.plugin_state.setText('');self.plugin_enabled.setChecked(False);return
        item=self.plugin_workspaces[row['id']];self.bind_plugin_workspace(item['view'])
        self.plugin_detail_title.setText(row['name']);self.plugin_library.blockSignals(True)
        for i in range(self.plugin_library.count()):
            if self.plugin_library.item(i).data(Qt.ItemDataRole.UserRole)==row['id']:self.plugin_library.setCurrentRow(i);break
        self.plugin_library.blockSignals(False)
        self.plugin_description.setText(row['description'])
        self.plugin_description.setToolTip('权限声明：'+', '.join(row.get('capabilities',[])))
        self.plugin_state.setText(('● 已启用' if row['enabled'] else '○ 未启用，请到配置页开启')+'  ·  v'+row['version']+'  ·  API '+str(row['api_version']))
        self.plugin_state.setStyleSheet('color:#15795b;font-weight:600;' if row['enabled'] else 'color:#97631b;font-weight:600;')
        item['description'].setText(row['description']);item['state'].setText(self.plugin_state.text());item['state'].setStyleSheet(self.plugin_state.styleSheet())
        self.plugin_enabled.setChecked(row['enabled'])
        for field in row.get('settings_schema',[]):
            edit=LineEdit()
            if field.get('secret'):
                edit.setEchoMode(LineEdit.EchoMode.Password)
                edit.setPlaceholderText('已配置（留空保留）' if row['settings'].get('key_configured') else '未配置；DeepSeek需要API密钥，本机加密保存')
            else:edit.setText(str(row['settings'].get(field['id'],field.get('default',''))))
            bind_help(edit,field['label'],help_catalog()['buttons'].get(field['label'],field.get('help') or '设置'+field['label']+'，保存后供当前插件使用。'),'plugin-setting:'+row['id']+':'+field['id'])
            self.plugin_fields[field['id']]=edit
            if row['id']!='ai_assistant':self.plugin_form.addRow(field['label'],edit)
            else:edit.hide();edit.setParent(self.plugin_settings_widget)
        if row['id']=='ai_assistant':
            link=PrimaryPushButton('配置AI模型、提示词与权限');link.clicked.connect(self.open_ai_settings);self.plugin_form.addRow(link)
        ai=row['id']=='ai_assistant';self.plugin_prompt.setVisible(ai);self.clear_key_button.setVisible(ai)
        self.ai_prompt_presets.setVisible(ai);self.deepseek_defaults_button.setVisible(False);self.clear_key_button.setVisible(False)
        self.ai_controls_button.setVisible(ai)
        for widget in (self.ai_prompt_presets,self.plugin_prompt,self.plugin_tools_panel):widget.setVisible(ai and self.ai_controls_open)
        self.ai_results.setTabVisible(1,ai);self.ai_results.setTabVisible(2,ai);self.ai_results.setTabVisible(3,ai)
        for box in self.plugin_tool_boxes.values():box.setVisible(ai)
        signature=(row['version'],json.dumps(row['actions'],ensure_ascii=False))
        if item['signature']!=signature:
            self.clear_dynamic_buttons()
            for button in self.plugin_action_buttons:
                self.plugin_actions_layout.removeWidget(button)
                if button in self.actions:self.actions.remove(button)
                button.deleteLater()
            self.plugin_action_buttons=[]
            while self.plugin_actions_layout.count():self.plugin_actions_layout.takeAt(0)
            actions=row['actions']
            if row['id']=='ai_assistant':
                order=['engine_status','test_connection','list_sources','prepare_context','agent_analyze','evidence_qa','report_draft','qa_history','web_search','tutor','learning_status']
                actions=sorted(actions,key=lambda a:order.index(a['id']) if a['id'] in order else len(order))
            for action in actions:
                primary=action['id'] in ('detect','analyze','transcribe','redact','create_snapshot','agent_analyze')
                button=ActionTile(action['label'],action['id'],lambda a=action:self.ai_action_dialog(a) if self.current_plugin()['id']=='ai_assistant' else self.run_plugin(a),primary);self.actions.append(button)
                bind_help(button,action['label'],help_catalog()['buttons'].get(action['label'],action.get('description') or action.get('agent',{}).get('description') or row['description']), 'plugin-action:'+row['id']+':'+action['id'])
                self.plugin_actions_layout.addWidget(button);self.plugin_action_buttons.append(button)
            item['signature']=signature
        for button in self.plugin_action_buttons:button.setEnabled(row['enabled'] and bool(self.token))
        self.filter_plugin_actions(self.plugin_action_search.text())
        self.plugin_flow.setVisible(ai);self.plugin_workflow.configure(row);self.plugin_rail.setVisible(self.plugin_flow.advanced.isChecked() if ai else self.plugin_workflow.advanced.isChecked() if not self.plugin_workflow.isHidden() else True)
    def set_deepseek_defaults(self):
        for key,value in [('base_url','https://api.deepseek.com'),('model','deepseek-flash'),('thinking_mode','disabled')]:
            if key in self.plugin_fields:self.plugin_fields[key].setText(value)
        self.plugin_state.setText('已填入DeepSeek默认配置，请输入密钥并保存；尚未发送任何案件数据。')
    def apply_ai_prompt_preset(self,index):
        prompts={1:'请根据资料包说明有哪些可核对的线索，逐条引用来源，区分观察、推测和待核查项。',
                 2:'请核对初步案情判断：现有材料支持什么、还缺少什么证据？每条观察和推测给出来源编号。',
                 3:'请复核当前案件的交付与审计。定位异常对象、可能原因和核查建议，并说明实际调用的工具及尚未完成的检查。',
                 4:'请查询当前案件中的README和NOTE文档，读取审计记录，按已有记录说明做过哪些操作，不要假设未执行的检查已经通过。'}
        if index in prompts:self.plugin_prompt.setPlainText(prompts[index])
    def save_plugin(self):
        row=self.current_plugin()
        if not row:return
        pid=row['id'];settings={key:edit.text() for key,edit in self.plugin_fields.items()}
        body=dict(enabled=self.plugin_enabled.isChecked(),settings={} if pid=='ai_assistant' else settings)
        self.job('保存插件设置',lambda:self.api(f'plugins/{pid}/settings',body),lambda r:self.refresh_plugins())
    def clear_plugin_key(self):
        row=self.current_plugin()
        if row and row['id']=='ai_assistant':self.job('清除模型密钥',lambda:self.api('plugins/ai_assistant/settings',dict(clear_key=True)),lambda r:self.refresh_plugins())
    def show_plugin_docs(self):
        row=self.current_plugin()
        if not row:return
        self.job('读取插件说明书',lambda:self.api(f'plugins/{row["id"]}/docs'),self.open_plugin_docs)
    def open_plugin_docs(self,info):
        dialog=PluginDocsDialog(info,self);dialog.exec()
    def install_plugin(self):
        path,_=QFileDialog.getOpenFileName(self,'选择插件包','','ForensicTool 插件 (*.zip)')
        if not path:return
        # 第一步：只读读取插件包（清单+说明书），展示给用户，不安装、不执行代码。
        self.job('读取插件包',lambda:self.api('plugins/inspect',dict(archive=path)),
                 lambda info:self.show_plugin_preview(info,path))
    def show_plugin_preview(self,info,path):
        dialog=PluginInspectDialog(info,path,self)
        if dialog.exec()!=QDialog.DialogCode.Accepted:return
        # 第二步：用户在看过说明书后明确选择信任，才真正安装。
        self.job('安装插件',lambda:self.api('plugins/install',dict(archive=path,trust=True)),
                 lambda r:self.refresh_plugins())
    def run_plugin(self,action,extra_args=None):
        if not self.require_case():return
        row=self.current_plugin()
        if not row or not row['enabled']:
            QMessageBox.information(self,'插件未启用','请勾选启用并保存设置。');return
        args=dict(extra_args or {});pid=row['id'];cid=self.cid
        if action.get('prompt'):
            args['prompt']=self.plugin_prompt.toPlainText().strip();args['tools']=[key for key,box in self.plugin_tool_boxes.items() if box.isChecked()]
            if not args['prompt']:QMessageBox.information(self,'填写分析任务','请先填写具体问题。');return
        if action.get('consent'):
            endpoint=row['settings'].get('search_endpoint' if action['id']=='web_search' else 'base_url','未配置')
            scope=('本次查询词将发送给独立AI配置页选择的搜索服务，使用该服务密钥' if action['id']=='web_search' else
                   '你的教学问题、内置课程与本案件初步判断' if action['id']=='tutor' else
                   '已登记线索、来源和初步判断' if action['id']=='report_draft' else
                   '你的问题与最近预览的分析资料包：所选文档片段、已有线索及已有OCR/浏览器/筛查记录；如需改变范围，请取消后重新整理资料包' if action['id']=='evidence_qa' else
                   '你的问题，以及所选MCP工具返回的当前案件路径、时间、摘要、审计和报告内容')
            if QMessageBox.question(self,'确认本次模型数据范围',f'目标：{endpoint}\n发送：{scope}。\n不自动发送整份镜像；结果需人工核对。是否授权本次调用？')!=QMessageBox.StandardButton.Yes:return
            args['consent']=True
        def submit():
            task=self.api(f'cases/{cid}/plugins/{pid}/{action["id"]}',args)['task_id'];self.active_task=task
            while True:
                status=self.api('tasks/'+task)
                if status['status']=='completed':return status['result']
                if status['status']!='running':raise RuntimeError(status.get('error','插件执行失败'))
                time.sleep(.25)
        def rendered(result):
            if pid=='ai_assistant':
                self.ai_results.render(action['id'],result);self.plugin_tabs.setCurrentIndex(0);self.add_output_buttons(result);return
            # 模型类动作保留原有专门渲染（含引用/工具调用记录）
            if 'text' in result and 'references' in result:
                self.render_result('model_report',result)
            if 'answer' in result:
                detail=['MCP 调用记录：']
                for i,item in enumerate(result.get('trace',[]),1):
                    detail.append(f"{i}. {item.get('tool','')} · {'失败' if item.get('is_error') else '完成'}")
                self.show_result('模型代理分析',
                    [('做了什么',['按你填写的问题，让模型调用本机工具分析当前案件，生成一段草稿。']),
                     ('结果',[result.get('answer','')]),
                     ('调用过程',detail),
                     ('下一步',['草稿需人工核对，不构成结论。'])])
                return
            # 其余所有插件统一走人类可读的结果框架
            headline,sections=format_result(pid,action['id'],result)
            self.show_result(headline,sections)
            # 鉴伪动作：结果下方动态加"复核播放"按钮
            if pid=='media_deepfake' and action['id']=='detect':
                self.add_review_buttons()
            # 产物文件：结果下方生成"查看产物"按钮，报告/记录可直接在软件内预览
            self.add_output_buttons(result)
        # 需要参数的动作：先取候选文件，弹窗收集，不要求用户手写 JSON。
        specs=PLUGIN_ACTION_INPUTS.get((pid,action['id']))
        if specs:
            list_actions={s['list_action'] for s in specs if s.get('list_action')}
            def gather():
                candidates={}
                for list_action in list_actions:
                    task=self.api(f'cases/{cid}/plugins/{pid}/{list_action}',{})['task_id']
                    while True:
                        st=self.api('tasks/'+task)
                        if st['status']=='completed':candidates[list_action]=st['result'];break
                        if st['status']!='running':raise RuntimeError(st.get('error','读取候选失败'))
                        time.sleep(.25)
                return candidates
            def collected(candidates):
                # 所有 spec 共用同一批候选（各动作最多一种 list_action）
                pool=[]
                details=[]
                for scan in candidates.values():
                    pool.extend(scan.get('items',[]))
                    if 'scanned' in scan:details.append('全索引扫描 %d 项，匹配 %d 个。%s'%(scan['scanned'],scan['count'],scan.get('reason','')))
                if not pool and any(s['kind']=='files' for s in specs):
                    result=next(iter(candidates.values()),{})
                    headline,sections=format_result(pid,next(iter(list_actions)),result)
                    self.show_result(headline,sections);return
                summary=('将执行：%s · 「%s」\n案件：%s · 操作人：%s\n'
                         %(row.get('name',pid),action['label'],self.cid[:12]+'…',self.actor))
                dialog=PluginArgsDialog(action['label'],specs,pool,self,summary=summary+'\n'.join(details))
                if dialog.exec()!=QDialog.DialogCode.Accepted:return
                args.update(dialog.values())
                # 参数窗已显示最终参数并由用户点击“执行”，离线操作无需重复确认。
                # 模型发送与安装代码的专门授权流程保持独立。
                self.job(action['label'],submit,rendered)
            self.job('读取选择项',gather,collected)
            return
        self.job(action['label'],submit,rendered)
    def show_result(self,headline,sections):
        """转义全部插件文本，按分区展示；证据文字不作为HTML执行。"""
        import html
        escaped=lambda v:html.escape(str(v)).replace('\n','<br>')
        blocks=['<h2 style="color:#146c94">'+escaped(headline)+'</h2>']
        for title,items in sections:
            blocks.append('<h3 style="background-color:#eaf3fb;color:#234661">'+escaped(title)+'</h3>')
            for item in items:blocks.append('<p style="color:#24384b">'+escaped(item)+'</p>')
        if self.cid:
            blocks.append('<hr><p style="color:#68798a">案件：'+escaped(self.cid)+'<br>操作人：'+escaped(self.actor or '未登录')+'<br>完成时间：'+datetime.now().strftime('%Y-%m-%d %H:%M:%S')+'<br>业务执行记录请查看案件审计。</p>')
        self.plugin_output.setHtml(''.join(blocks));self.plugin_tabs.setCurrentIndex(0)
    def clear_dynamic_buttons(self):
        """移除结果区下方的动态按钮（复核播放/查看产物），避免跨插件残留。"""
        for button in getattr(self,'review_buttons',[]):
            try:
                self.plugin_artifacts_layout.removeWidget(button)
                if button in self.actions:self.actions.remove(button)
                button.deleteLater()
            except Exception:pass
        self.review_buttons=[]
    def add_output_buttons(self,result):
        """插件产物（报告、记录、副本等）一键在软件内预览，不用到文件夹里找。"""
        for key,path in collect_result_files(result):
            btn=self.button('查看产物：'+Path(path).name,lambda p=path:self.preview_path(p,
                note='这是插件生成的产物文件（%s）。只读预览，可复制路径留档。'%key))
            self.plugin_artifacts_layout.addWidget(btn);self.review_buttons.append(btn)
    def add_review_buttons(self):
        """历史查询在工作线程执行；避免网络等待和轮询阻塞Qt事件循环。"""
        cid=self.cid
        def read():
            task=self.api(f'cases/{cid}/plugins/media_deepfake/history',{})['task_id']
            deadline=time.monotonic()+60
            while time.monotonic()<deadline:
                state=self.api('tasks/'+task)
                if state['status']=='completed':return state['result'].get('items',[])
                if state['status']!='running':raise RuntimeError(state.get('error','复核记录读取失败'))
                time.sleep(.2)
            raise TimeoutError('读取复核记录超时，可稍后在历史记录中重试。')
        def display(records):
            if cid!=self.cid:return
            for r in records[-20:]:
                if r.get('kind')=='audio' and r.get('copy') and Path(r['copy']).is_file():
                    btn=self.button('复核播放：'+Path(r.get('source','')).name,lambda rec=r:self.open_audio_review(rec))
                    self.plugin_artifacts_layout.addWidget(btn);self.review_buttons.append(btn)
        self.job('读取复核记录',read,display)
    def open_audio_review(self,record):
        dialog=AudioReviewDialog(record,self)
        if dialog.exec()!=QDialog.DialogCode.Accepted:return
        values=dialog.values()
        if not values['verdict']:
            QMessageBox.information(self,'缺少结论','请填写人工复核结论。');return
        # 调插件 review 动作登记（异步任务）
        def submit():
            task=self.api(f'cases/{self.cid}/plugins/media_deepfake/review',
                          {'id':record.get('id',''),'verdict':values['verdict'],'note':values['note']})['task_id']
            while True:
                st=self.api('tasks/'+task)
                if st['status']=='completed':return st['result']
                if st['status']!='running':raise RuntimeError(st.get('error','复核登记失败'))
                time.sleep(.2)
        self.job('登记复核结论',submit,lambda r:(self.show_result('人工复核已登记',[
            ('结果',['结论：'+values['verdict'],'复核人：'+self.actor]),
            ('下一步',['复核意见已写入案件记录与报告；引擎概率保持不变。'])]),self.add_review_buttons()))
    def log_task(self,message):
        from shiboken6 import isValid
        # 卸载插件会销毁功能页面，同时移除其状态窗引用。
        self.page_statuses=[log for log in self.page_statuses if isValid(log)]
        for log in self.page_statuses:log.append(message)
    def job(self,caption,fn,callback=None):
        if self.busy:return
        if self.startup_gate and not self.startup_complete:self.startup_stage.emit(caption)
        self.log_task(caption+' · 开始')
        self.busy=True;self.navigationInterface.setEnabled(False);self.current_caption=caption;self.status.setText(caption+'…');self.progress.show()
        self.case_combo.setEnabled(False)
        self.plugin_combo.setEnabled(False);self.plugin_enabled.setEnabled(False)
        for bar in [self.progress,*self.progress_bars]:bar.setRange(0,0);bar.show()
        for hint in self.hints:hint.setText(caption+'…')
        for action in self.actions:action.setEnabled(False)
        worker=Worker(fn);self.jobs.append(worker)
        def done(result):
            self.finish(caption+'完成');self.last_result=result;self.record_task(caption,'完成')
            if callback:
                try:callback(result)
                except Exception as error:self.fail(str(error));return
            bundle=result.get('case_outputs') if isinstance(result,dict) else None
            if bundle:
                if bundle.get('error'):self.log_task(bundle['error'])
                else:self.log_task('成果已汇集：'+bundle['directory']+' · '+str(bundle['files'])+' 份文件'+('；有未归集项目，请打开成果目录查看' if bundle.get('errors') else ''))
            self.job_finished.emit(caption,result)
        worker.signals.done.connect(done,Qt.ConnectionType.QueuedConnection);worker.signals.failed.connect(self.fail,Qt.ConnectionType.QueuedConnection);self.pool.start(worker)
    def display_progress(self,info):
        if not self.busy:return
        percent=info.get('percent');stage=info.get('stage','正在处理，请稍候')
        done,total=info.get('completed'),info.get('total')
        detail=''
        if info.get('unit')=='bytes' and total:detail=f' · {done/1048576:.1f}/{total/1048576:.1f} MB'
        elif info.get('unit')=='files' and done is not None:detail=f' · 已处理 {done} 项'
        text=stage+(f' · 阶段进度 {percent:g}%' if percent is not None else ' · 处理中')+detail
        for bar in [self.progress,*self.progress_bars]:
            bar.setRange(0,100) if percent is not None else bar.setRange(0,0)
            if percent is not None:bar.setValue(int(percent))
        for hint in self.hints:hint.setText(text);hint.setToolTip(info.get('detail',''))
        self.status.setText(text)
    def finish(self,message):
        self.log_task(message)
        self.busy=False;self.navigationInterface.setEnabled(True);self.progress.hide();self.active_task='';self.cancel_button.setEnabled(False);self.status.setText(message)
        self.case_combo.setEnabled(True)
        self.plugin_combo.setEnabled(True);self.plugin_enabled.setEnabled(True)
        for bar in self.progress_bars:bar.hide()
        for hint in self.hints:hint.setText(f'{self.actor} · 案件 {self.cid[:12] or "未选择"}')
        for action in self.actions:action.setEnabled(bool(self.token))
    def fail(self,message):
        self.record_task(getattr(self,'current_caption','操作'),'未完成')
        self.finish('操作未完成：'+message)
        if self.startup_gate and not self.startup_complete:
            self.startup_error=message;self.startup_failed.emit(message);return
        QMessageBox.warning(self,'操作未完成',message)
    def check_startup_ready(self,*unused):
        if self._startup_catalog_loaded and not self.busy and not self.startup_complete and not self.startup_error:
            self.startup_complete=True;self.startup_ready.emit()
    def initialize(self):
        self.startup_error='';self._startup_catalog_loaded=False
        self.job('启动离线取证引擎',engine_ready,self.initialized)
    def initialized(self,users):
        self.token=next(iter(users))
        self.actor=users[self.token]
        if not hasattr(self,'plugin_inventory_timer'):
            self.plugin_inventory_timer=QTimer(self);self.plugin_inventory_timer.setInterval(3000);self.plugin_inventory_timer.timeout.connect(self.check_plugin_inventory);self.plugin_inventory_timer.start()
        for action in self.actions:action.setEnabled(True)
        self.refresh_cases()
    def require_case(self):
        if self.cid:return True
        QMessageBox.information(self,'选择案件','请先新建或打开一个案件。');return False
    def refresh_cases(self):
        def read():return {'cases':self.api('cases'),'plugins':self.api('plugins')}
        self.job('读取有权访问的案件',read,self.fill_cases)
    def fill_cases(self,rows):
        if isinstance(rows,dict):
            self.fill_plugins(rows['plugins']);rows=rows['cases'];self._startup_catalog_loaded=True
        old=self.cid;self.case_combo.blockSignals(True);self.case_combo.clear()
        for row in rows:
            self.case_combo.addItem(row['id'][:12]+'  ·  '+(row['hypothesis'][:28] or '未填写初步判断'),userData=row['id'])
        index=self.case_combo.findData(old);self.case_combo.setCurrentIndex(max(0,index));self.case_combo.blockSignals(False)
        self.select_case()
    def select_case(self,*args):
        self.cid=self.case_combo.currentData() or '';self.page_number=1
        for hint in self.hints:hint.setText(f'{self.actor}  ·  案件 {self.cid[:12] or "未选择"}')
        self.hash_panel.clear();self.report_view.clear();self.references.setRowCount(0);self.last_report=None
        self.evidence_meta=None
        active=self._active_plugin_view
        for item in self.plugin_workspaces.values():
            self.bind_plugin_workspace(item['view']);self.plugin_output.clear();self.ai_results.sources.clear();self.ai_results.calls.clear();self.ai_results.raw.clear();self.clear_dynamic_buttons()
        self.bind_plugin_workspace(active)
        self.image_path.clear();self.offset.setValue(0)
        self.review_summary.setText('请执行当前案件的本次复核');self.review_table.setRowCount(0);self.review_detail.clear()
        if self.cid and not self.busy:self.files(1)
    def files(self,page=1):
        if not self.require_case():return
        cid=self.cid;q=self.query.text();suffix=self.suffix.text()
        from urllib.parse import urlencode
        path=f'cases/{cid}/files?'+urlencode(dict(q=q,suffix=suffix,page=page))
        def read():
            result=self.api(path);result['summary']=self.api(f'cases/{cid}/summary');return result
        self.job('读取文件索引',read,lambda result:self.fill_files(result,page))
    def fill_files(self,result,page):
        self.page_number=page;self.file_rows=result['items']
        info=result.get('summary',{});evidence=info.get('evidence')
        if evidence:self.evidence_meta=evidence
        if evidence and not self.hash_panel.toPlainText():
            self.image_path.setText(evidence['path']);self.offset.setValue(evidence['offset'])
            self.hash_panel.setPlainText(self.image_summary(evidence))
        populate(self.files_table,[(r['path'],r['inode'],r['size'],stamp(r['mtime']),stamp(r['atime']),stamp(r['ctime'])) for r in self.file_rows],records=self.file_rows)
        self.evidence_status.setText(f"第{page}页 · 本页{len(self.file_rows)}项。{result['integrity']}")
        stats=info.get('index_stats',{})
        if stats:self.evidence_status.setText(f"第{page}页 · 目录{stats.get('indexed',0)}项 · NTFS属性{stats.get('ntfs_metadata',0)}条 · 变体额外记录{stats.get('ntfs_variants',0)}条。{result['integrity']}")
        if result.get('needs_reindex'):self.evidence_status.setText('旧索引需要重建（编码或NTFS属性分类已更新）。请点击“校验并建立索引”，原镜像不会被修改。')
        self.directory_tree.clear();root=QTreeWidgetItem(['镜像根目录（点击返回）']);self.directory_tree.addTopLevelItem(root)
        folders=sorted({str(Path(r['path']).parent).replace('\\','/') for r in self.file_rows})
        for folder in folders:QTreeWidgetItem(root,[folder])
        self.directory_tree.expandAll()
    def directory_selected(self,item,column):
        if self.busy:return
        self.query.setText(item.text(0).rstrip('/')+'/' if item.parent() and item.text(0)!='/' else '')
        self.suffix.clear();self.files(1)
    def selected_files(self):
        records=[]
        for index in self.files_table.selectionModel().selectedRows():
            item=self.files_table.item(index.row(),0)
            record=item.data(Qt.ItemDataRole.UserRole) if item else None
            if isinstance(record,dict):records.append(record)
        return records
    def file_selected(self):
        rows=self.selected_files()
        if rows:
            row=rows[0];kind='目录（双击进入）' if row['mode'].startswith('d/') else ('普通文件（双击预览）' if row['mode'].startswith('r/') else '文件系统内部记录（双击查看说明）')
            self.file_detail.setText(f"{kind} · 来源：{row['path']} · 文件标识 {row['inode']} · {row['size']}字节")
    def preview_clicked_item(self,item):
        if self.busy:return
        self.files_table.clearSelection();self.files_table.setCurrentCell(item.row(),0);self.files_table.selectRow(item.row());self.preview_selected()
    def choose_image(self):
        filename,_=QFileDialog.getOpenFileName(self,'选择磁盘镜像（分段请选择第一段）','','磁盘镜像 (*.dd *.raw *.img *.bin *.001 *.aa *.e01 *.E01 *.aff *.vhd *.vhdx *.vmdk *.vdi *.iso)')
        if filename:self.image_path.setText(filename)
    def scan_partitions(self):
        if not self.image_path.text():self.choose_image();return
        self.job('只读识别分区',lambda:self.api('images/partitions',dict(image=self.image_path.text())),self.fill_partitions)
    def fill_partitions(self,result):
        self.partition_combo.blockSignals(True);self.partition_combo.clear();self.partition_combo.addItem('自动选择可读取的主数据分区',0)
        for r in result.get('items',[]):
            label=f"扇区 {r['offset']} · {r['bytes']/1073741824:.2f} GiB · {r.get('filesystem',r.get('status','未知'))} · {r['description']}"
            self.partition_combo.addItem(label,r['offset'])
            if not r.get('readable'):self.partition_combo.model().item(self.partition_combo.count()-1).setEnabled(False)
        recommended=result.get('recommended_offset');index=self.partition_combo.findData(recommended) if recommended is not None else 0
        self.partition_combo.setCurrentIndex(max(0,index));self.partition_combo.blockSignals(False)
        if recommended is not None:self.offset.setValue(int(recommended))
        self.evidence_status.setText(result.get('note','')+' 不可读取的加密分区没有被计入已分析范围。')
    def load_image(self,continuous=False):
        if not self.image_path.text():self.choose_image();return
        self.operation('load_index' if continuous else 'load',dict(image=self.image_path.text(),offset=self.offset.value()))
    def show_ntfs_records(self):
        if not self.require_case():return
        dialog=QDialog(self);dialog.setWindowTitle('NTFS文件名属性与变体（只读）');dialog.resize(1080,680);layout=QVBoxLayout(dialog)
        note=BodyLabel('');note.setWordWrap(True);layout.addWidget(note)
        variants=CheckBox('仅看存在变体的记录组（每组全部记录均展示）');layout.addWidget(variants)
        grid=table(['记录序号','文件路径','属性字节数','修改 UTC','创建 UTC','原始行 SHA-256']);layout.addWidget(grid,1)
        detail=QTextBrowser();detail.setMaximumHeight(140);layout.addWidget(detail)
        footer=QHBoxLayout();first=PushButton('首页');next_button=PushButton('下一页');raw_button=PushButton('查看选中记录原文');close=PushButton('关闭')
        for button in (first,next_button,raw_button,close):footer.addWidget(button)
        layout.addLayout(footer);state=dict(after=0,rows=[]);cid=self.cid
        def render(result):
            if not dialog.isVisible():return
            state['rows']=result['items'];state['next']=result['next_after'];next_button.setEnabled(result['next_after'] is not None)
            stats=result['stats'];note.setText(f"普通目录{stats.get('indexed',0)}项；NTFS属性{stats.get('ntfs_metadata',0)}条；额外变体{stats.get('ntfs_variants',0)}条。本页{len(result['items'])}条。属性大小不是文件正文大小。")
            variants.setEnabled(True);first.setEnabled(True);raw_button.setEnabled(True);grid.setEnabled(True)
            populate(grid,[(r['record_seq'],r.get('file_path',r['path']),r['size'],stamp(r['mtime']),stamp(r['crtime']),r['raw_sha256']) for r in result['items']],records=result['items']);detail.clear()
        def read(after=0):
            if self.busy:return
            for widget in (variants,first,next_button,raw_button,grid):widget.setEnabled(False)
            self.job('读取NTFS属性记录',lambda:self.api(f'cases/{cid}/index-records?after={after}&variants='+str(variants.isChecked()).lower()),render)
        first.clicked.connect(lambda:read());next_button.clicked.connect(lambda:read(state.get('next') or 0));variants.stateChanged.connect(lambda *a:read());close.clicked.connect(dialog.reject)
        def raw():
            row=grid.currentRow()
            if not 0<=row<len(state['rows']):return
            record=grid.item(row,0).data(Qt.ItemDataRole.UserRole);seq=record['record_seq']
            def display(result):
                import base64
                from backend.tool_text import decode
                if dialog.isVisible():detail.setPlainText('记录序号：'+str(seq)+'\n原始行SHA-256：'+result['raw_sha256']+'\n'+decode(base64.b64decode(result['raw_base64'])))
            self.job('读取原始属性行',lambda:self.api(f'cases/{cid}/index-records/{seq}'),display)
        raw_button.clicked.connect(raw);QTimer.singleShot(0,read);dialog.exec()
    def new_case(self):
        number,ok=QInputDialog.getText(self,'新建案件','案件编号')
        if not ok or not number.strip():return
        hypothesis,ok=QInputDialog.getMultiLineText(self,'初步案情判断','以下内容仅作为假设，不自动作为事实')
        if not ok:return
        self.job('新建案件',lambda:self.api('cases',dict(number=number,hypothesis=hypothesis,target='教学取证对象')),lambda result:self.created(result))
    def created(self,result):self.cid=result['id'];self.refresh_cases()
    def switch_actor(self):
        token,ok=QInputDialog.getText(self,'切换操作身份','输入该操作人的个人访问令牌',LineEdit.EchoMode.Password)
        if not ok:return
        users=json.loads((DATA/'users.json').read_text(encoding='utf-8'))
        if token not in users:QMessageBox.warning(self,'身份无效','该令牌不存在。');return
        self.token=token;self.actor=users[token];self.cid='';self.refresh_cases()
    def operation(self,name,body=None):
        if not self.require_case():return
        if name in ('anchor','model_report'):raise ValueError('离线桌面版不提供模型调用或许可链发布')
        names=dict(load_index='加载并连续建立索引',index='校验并建立索引',verify='重新计算 SHA-256',load='加载镜像',export_batch='导出文件',review='案件交付复核',
            timeline='生成时间线',audit='读取审计日志',report='生成报告',snapshot='签名快照',anchor='发布摘要',extract_clues='提取文本线索',model_report='生成模型草稿')
        cid=self.cid
        def run():
            if name=='anchor':ensure_optional_ledger()
            task=self.api(f'cases/{cid}/tasks/{name}',body or {})['task_id'];self.active_task=task
            while True:
                result=self.api('tasks/'+task)
                if result['status']=='completed':return result['result']
                if result['status']!='running':raise RuntimeError(result.get('error','任务未完成'))
                time.sleep(.25)
        self.cancel_button.setEnabled(True)
        self.job(names.get(name,name),run,lambda result:self.render_result(name,result))
    def cancel_task(self):
        if self.active_task:
            # 取消接口快速返回；真正中止在业务层安全检查点完成。
            try:self.api('tasks/'+self.active_task+'/cancel',{});self.status.setText('已请求取消，等待安全检查点…')
            except Exception as error:self.status.setText(str(error))
    def render_result(self,name,result):
        data=result.get('result',result) if isinstance(result,dict) else result
        if name=='load_index':
            self.evidence_meta=data['evidence'];self.hash_panel.setPlainText(self.image_summary(data['evidence']));self.files(1)
        elif name=='load':
            self.evidence_meta=data
            self.hash_panel.setPlainText(self.image_summary(data))
        elif name=='verify':
            expected=(self.evidence_meta or {}).get('sha256','案件登记值')
            self.hash_panel.setPlainText(f'原镜像完整校验通过\n加载时固定值：{expected}\n本次计算值：{data}\n结论：两次 SHA-256 一致，结果已写入审计。')
        elif name=='index':self.files(1)
        elif name=='export_batch':
            QMessageBox.information(self,'导出完成',f"已登记{len(data['exports'])}份副本。\n{data['integrity']}")
        elif name=='extract_clues':
            self.related_status.setText(f"本次规则命中{len(data['items'])}条，跳过{len(data['skipped'])}个文件；命中仍需人工核实。")
        elif name=='review':
            self.switchTo(self.review_page);self.checks=data['checks'];passed=data['valid']
            self.review_summary.setText('交付复核通过' if passed else '交付复核未通过，请先处理下方异常')
            self.review_summary.setStyleSheet('color:#087f64;' if passed else 'color:#ba3030;')
            populate(self.review_table,[(r['name'],'通过' if r['valid'] else '未通过',r.get('path',''),r.get('reason','')) for r in self.checks])
            self.review_footer.setText('复核记录：'+data['path']);self.review_table.selectRow(0)
        elif name in ('timeline','audit'):
            self.switchTo(self.timeline_page)
            if name=='timeline':
                self.events_table.setColumnCount(3);self.events_table.setHorizontalHeaderLabels(['时间 UTC','时间字段','证据路径'])
                labels=dict(mtime='修改时间',atime='访问时间',ctime='元数据变化时间',crtime='创建时间')
                populate(self.events_table,[(stamp(r['time']),labels.get(r['kind'],r['kind'])+('（文件名属性）' if r.get('record_type')=='ntfs_filename' else '（目录记录）'),r['path']) for r in data[:1000]])
                details=result.get('timeline_info',{}) if isinstance(result,dict) else {}
                self.event_notice.setText(f"共{details.get('total',len(data))}条时间记录，本页显示{min(len(data),1000)}条。两类时间分别标注，文件时间不单独证明行为；完整记录见案件 timeline.json。")
            else:
                self.events_table.setColumnCount(5);self.events_table.setHorizontalHeaderLabels(['时间 UTC','操作人','操作','对象','结果'])
                populate(self.events_table,[(r['time'],r['operator'],r['action'],r['object'],r['result']) for r in data[-1000:]])
                self.event_notice.setText(f'共{len(data)}条记录，展示最近1000条。程序不提供日志编辑和删除入口。')
        elif name in ('report','model_report'):
            self.switchTo(self.report_page);self.last_report=result['path'];self.report_view.setMarkdown(result['text'])
            populate(self.references,[(r['id'],r['source'],r['locator'],r['method']) for r in result.get('references',[])])
        elif name=='snapshot':
            self.review_detail.setPlainText(f"Git 签名验证通过\n提交：{result['commit']}\n清单 SHA-256：{result['manifest_sha256']}\n签名范围：{result['signer']}\n本操作未提交许可链。")
        elif name=='anchor':
            self.review_detail.setPlainText('教学许可链已确认提交并查询一致\n交易号：'+result['receipt']['transaction_id']+'\n清单摘要：'+result['queried']['manifest_sha256'])
    def image_summary(self,evidence):
        import re
        match=re.search(r'File System Type:\s*([^\r\n]+)',evidence.get('fsstat',''))
        filesystem=match.group(1).strip() if match else '已识别（详见技术详情）'
        return (f"镜像已成功读取 · 格式：{evidence.get('format_label','RAW')} · 文件系统：{filesystem}\n"
                f"源文件：{len(evidence.get('sources',[])) or 1} 份；解析数据大小：{evidence.get('logical_size',evidence['size'])/1048576:.1f} MB；起始扇区：{evidence['offset']}\n"
                f"加载时固定 SHA-256：{evidence['sha256']}\n"
                '可筛选/浏览已建索引；只有需要重建时再点“校验并建立索引”。独立完整性检查使用“重新计算并验证 SHA-256”。')
    def show_image_technical(self):
        if not self.evidence_meta:
            QMessageBox.information(self,'尚未加载镜像','先加载镜像后才能查看技术详情。');return
        dialog=QDialog(self);dialog.setWindowTitle('文件系统技术详情（原始输出）');dialog.resize(850,600)
        layout=QVBoxLayout(dialog)
        label=BodyLabel('以下为底层工具原始参数，供深入核查。EOF表示数据簇链结束，不是读取失败；普通浏览无需理解每个参数。');label.setWordWrap(True);layout.addWidget(label)
        text=TextEdit();text.setReadOnly(True)
        text.setPlainText('【分区信息】\n'+self.evidence_meta.get('partitions','')+'\n\n【文件系统参数】\n'+self.evidence_meta.get('fsstat',''))
        layout.addWidget(text);button=PushButton('关闭');button.clicked.connect(dialog.accept);layout.addWidget(button);dialog.exec()
    def review_selected(self):
        index=self.review_table.currentRow()
        if not 0<=index<len(self.checks):return
        r=self.checks[index];lines=[r['name']+'：'+('通过' if r['valid'] else '未通过'),'位置：'+r.get('path',''),'检查结果：'+r.get('reason','')]
        if 'expected' in r:lines+=['固定 SHA-256：'+str(r['expected']),'本次 SHA-256：'+str(r.get('current') or '无法取得')]
        if r.get('line'):lines+=['日志异常行：'+str(r['line'])]
        if r.get('causes'):lines+=['','可能原因（不是已确认的原因）：',*['• '+v for v in r['causes']],'','建议核查：'+r['next_step']]
        self.review_detail.setPlainText('\n'.join(lines))
    def export_selected(self):
        if self.busy:return
        rows=self.selected_files()
        if not rows:QMessageBox.information(self,'选择文件','请先选中一个或多个正常文件。');return
        if any(not r['mode'].startswith('r/') for r in rows):
            QMessageBox.information(self,'请选择普通文件','选择中包含目录或文件系统内部记录。目录请双击进入；内部记录可双击查看说明，不能按普通文件导出。');return
        self.operation('export_batch',dict(inodes=[r['inode'] for r in rows],paths={r['inode']:r['path'] for r in rows}))
    # ---------------- 内置文件预览（只读） ----------------
    def preview_local(self):
        path,_=QFileDialog.getOpenFileName(self,'选择要预览的本地文件','','所有文件 (*)')
        if path:self.preview_path(path)
    def preview_path(self,path,note=''):
        def read():
            def progress(done,total):
                self.task_progress.emit(dict(stage='准备只读预览：计算文件指纹',completed=done,total=total,percent=round(done/total*100,1) if total else 100,unit='bytes'))
            return {'value':file_sha256(path,progress=progress)}
        def opened(digest):
            try:
                dialog=FilePreviewDialog(path,note,self,digest_info=digest);dialog.exec()
            except Exception as error:QMessageBox.warning(self,'无法预览','预览窗口打开失败：%s\n可尝试“用系统程序打开”。'%error)
        self.job('准备只读预览',read,opened)
    def preview_selected(self):
        if self.busy:return
        rows=self.selected_files()
        if not rows:QMessageBox.information(self,'选择文件','请先选中一个文件（双击文件行也可直接预览）。');return
        if len(rows)>1:QMessageBox.information(self,'一次一个','预览一次只支持一个文件，请只选中一行。');return
        row=rows[0];cid=self.cid
        from backend.index_engine import is_filename_record
        if is_filename_record(row):
            QMessageBox.information(self,'NTFS属性记录','这是文件名属性元数据，不是文件正文。请重建旧索引，然后通过“NTFS属性与变体”查看原始记录。');return
        if row['mode'].startswith('d/'):
            self.query.setText(row['path'].rstrip('/')+'/');self.suffix.clear();self.files(1);return
        if not row['mode'].startswith('r/'):
            QMessageBox.information(self,'文件系统内部记录',f"{row['path']}\n文件标识：{row['inode']}；大小：{row['size']}字节。\n\n这是解析器生成的内部记录，不是普通文件，因此不会进入文件导出流程。普通文件可直接双击预览。");return
        def run():
            # 先找案件里已登记的导出副本（带 SHA-256），有就复用，避免重复导出。
            exports=self.api(f'cases/{cid}/exports')['items']
            for entry in exports:
                if entry.get('inode')==row['inode'] and entry.get('copy') and Path(entry['copy']).is_file():
                    if file_sha256(entry['copy'],limit=Path(entry['copy']).stat().st_size)==entry.get('sha256'):return entry
                    # 保留已改变的副本作为异常记录，另导出新副本，不把改动后的材料冒充原文件。
            # 没有副本：走正式导出流程（审计留痕 + 哈希登记），再预览
            task=self.api(f'cases/{cid}/tasks/export_batch',dict(inodes=[row['inode']],paths={row['inode']:row['path']}))['task_id'];self.active_task=task
            while True:
                status=self.api('tasks/'+task)
                if status['status']=='completed':
                    payload=status['result'];data=payload.get('result',payload)
                    entries=data.get('exports',[])
                    if not entries:raise RuntimeError('导出结果为空')
                    return entries[0]
                if status['status']!='running':raise RuntimeError(status.get('error','导出失败'))
                time.sleep(.25)
        def opened(entry):
            note=('预览基于案件导出的只读副本（来源：镜像内 %s · inode %s%s）。原件未被修改。'
                  % (entry.get('source') or row['path'], entry.get('inode') or row['inode'],
                     ' · 登记SHA-256 '+str(entry.get('sha256'))[:16]+'…' if entry.get('sha256') else ''))
            self.preview_path(entry['copy'],note)
        self.cancel_button.setEnabled(True)
        self.job('导出并预览文件',run,opened)
    def use_source(self):
        rows=self.selected_files()
        if rows:self.clue_source.setText(rows[0]['path']);self.switchTo(self.related_page)
    def add_clue(self):
        if self.require_case():
            body=dict(kind=self.clue_kind.currentText(),value=self.clue_value.text(),source=self.clue_source.text(),locator=self.clue_locator.text())
            self.job('登记有来源线索',lambda:self.api(f'cases/{self.cid}/clues',body),lambda r:self.related_status.setText('线索已登记，编号：'+r['id']))
    def related(self):
        if self.require_case():self.job('查找关联依据',lambda:self.api(f'cases/{self.cid}/related'),self.fill_related)
    def fill_related(self,result):
        self.candidates=result['candidates'];populate(self.related_table,[(r['kind'],r['value'],r['case_id'],r['left_source']+' '+r['left_locator'],r['right_source']+' '+r['right_locator']) for r in self.candidates])
        self.related_status.setText(f"找到{len(self.candidates)}条关联依据。{result['meaning']}")
    def confirm_link(self):
        i=self.related_table.currentRow()
        if not 0<=i<len(self.candidates):return
        reason,ok=QInputDialog.getMultiLineText(self,'确认关联','请填写人工判断依据，原案件保留独立存储')
        if ok and reason.strip():
            other=self.candidates[i]['case_id'];cid=self.cid
            self.job('确认案件关联',lambda:self.api(f'cases/{cid}/links',dict(other=other,reason=reason)),lambda r:self.load_links())
    def load_links(self):
        if self.require_case():self.job('读取已确认关联',lambda:self.api(f'cases/{self.cid}/links'),self.fill_links)
    def fill_links(self,rows):
        self.link_rows=rows;populate(self.links_table,[(r['id'],r['left_id'],r['right_id'],r['reason']) for r in rows])
    def revoke_link(self):
        i=self.links_table.currentRow()
        if not 0<=i<len(self.link_rows):return
        reason,ok=QInputDialog.getText(self,'撤销关联','撤销依据（原操作仍保留审计）')
        if ok and reason.strip():
            row=self.link_rows[i]
            self.job('撤销关联',lambda:self.api(f"cases/{row['left_id']}/links/{row['id']}/revoke",dict(reason=reason)),lambda r:self.load_links())
    def share(self):
        if not self.require_case():return
        user,ok=QInputDialog.getText(self,'授权协作','输入被授权的账户名称')
        if ok and user.strip():self.job('授权案件访问',lambda:self.api(f'cases/{self.cid}/share',dict(user=user)),lambda r:self.related_status.setText('案件协作访问已授权。'))
    def anchor(self):
        if QMessageBox.question(self,'发布摘要','向已配置的本机教学许可链发布签名快照的提交号和清单摘要？不发送镜像。')==QMessageBox.StandardButton.Yes:self.operation('anchor',dict(consent=True))
    def model_report(self):
        if QMessageBox.question(self,'模型数据发送授权','当前仅保留模型接口。配置服务后，会发送已登记线索、来源和初步判断，不发送整份镜像。是否明确授权本次调用？')==QMessageBox.StandardButton.Yes:self.operation('model_report',dict(consent=True))
    def open_report(self):
        if self.last_report:QDesktopServices.openUrl(QUrl.fromLocalFile(self.last_report))
    def reference_selected(self,item):
        source=self.references.item(item.row(),1)
        if source:self.query.setText(source.text());self.suffix.clear();self.switchTo(self.evidence_page);self.files(1)
    def showEvent(self,event):
        super().showEvent(event)
        if not getattr(self,'_initial_geometry_applied',False):
            self._initial_geometry_applied=True
            # pythonw独立启动时Windows可能在首次ShowWindow覆盖隐藏期的尺寸。
            # 待原生显示消息处理完成，再恢复工作区大小；以后尊重用户调整的尺寸。
            QTimer.singleShot(80,self.apply_initial_geometry)
    def apply_initial_geometry(self):
        if not self.isVisible() or self.isMaximized():return
        area=self.screen().availableGeometry();width=min(1440,max(480,area.width()-48));height=min(940,max(400,area.height()-48))
        self.setMinimumSize(min(1120,width),min(760,height));self.resize(width,height)
        self.move(area.x()+(area.width()-width)//2,area.y()+(area.height()-height)//2)
    def closeEvent(self,event):
        tray=getattr(self,'desktop_tray',None)
        if tray and tray.isVisible() and not getattr(self,'_explicit_quit',False):
            event.ignore();self.hide()
            if not getattr(self,'_tray_notice_shown',False):
                self._tray_notice_shown=True;tray.showMessage('证迹仍在运行','点击右下角证迹图标恢复窗口；右键菜单可退出。')
            return
        if self.busy or getattr(self.software_assistant,'running',False):
            QMessageBox.information(self,'任务仍在运行','请等待当前操作完成，或请求取消后再关闭。');event.ignore();return
        self.software_assistant.shutdown()
        shutdown_engine()  # 关窗即释放本窗口启动的本机服务端口
        super().closeEvent(event)
        if tray:tray.hide();QApplication.instance().quit()

def main():
    if os.name=='nt':
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('ForensicTool.Desktop')
    app=QApplication(sys.argv);app.setApplicationName('证迹 ForensicTool');app.setOrganizationName('ForensicTool')
    app.setWindowIcon(QIcon(str(BASE/'assets/app.svg')))
    # 重复双击只激活已有窗口，不产生多份界面和重复任务。
    from PySide6.QtNetwork import QLocalServer,QLocalSocket
    import hashlib
    name='ForensicToolDesktop-'+hashlib.sha256((str(DATA).casefold()+':'+str(API_PORT)).encode()).hexdigest()[:16]
    socket=QLocalSocket();socket.connectToServer(name)
    if socket.waitForConnected(150):socket.write(b'activate');socket.waitForBytesWritten(150);return 0
    QLocalServer.removeServer(name);server=QLocalServer(app)
    if not server.listen(name):raise RuntimeError('无法建立本机桌面实例，请检查已有程序。')
    configure_application(app)
    from startup_splash import StartupSplash
    splash=StartupSplash(APP_VERSION);splash.show();app.processEvents()
    window=ForensicWindow();window.startup_gate=True
    from desktop_tray import install_tray
    install_tray(window,DATA)
    def reveal():
        window.show();splash.close();window.software_assistant.pet_start_timer.start(250)
    window.startup_stage.connect(splash.set_stage);window.startup_failed.connect(splash.failed);window.startup_ready.connect(reveal)
    def retry():
        window._startup_catalog_loaded=False;splash.set_stage('重新初始化本机取证引擎');window.initialize()
    splash.retry.connect(retry);splash.quit_requested.connect(app.quit)
    app.aboutToQuit.connect(window.software_assistant.shutdown);app.aboutToQuit.connect(shutdown_engine)
    def activate():
        connection=server.nextPendingConnection()
        if connection:connection.disconnectFromServer();connection.deleteLater()
        if not window.startup_complete:splash.show();splash.raise_();return
        window.showNormal();window.raise_();window.activateWindow()
    server.newConnection.connect(activate)
    return app.exec()
if __name__=='__main__':sys.exit(main())
