"""原生工作台视觉组件，复用开源Fluent CardWidget和内置矢量图标。"""
from PySide6.QtCore import Qt,QSize
from PySide6.QtWidgets import QVBoxLayout,QHBoxLayout,QLabel,QSizePolicy
from qfluentwidgets import CardWidget,IconWidget,FluentIcon,BodyLabel,CaptionLabel

def icon(name):return getattr(FluentIcon,'CERTIFICATE' if name=='SHIELD' else name,FluentIcon.DOCUMENT)
ICONS={'ai_assistant':'ROBOT','browser_traces':'GLOBE','git_snapshot':'HISTORY','media_deepfake':'VIDEO','media_transcribe':'DOCUMENT','report_redact':'HIDE'}
ACTION_INFO={
 'engine_status':('SHIELD','检查模型配置与本机依赖'), 'test_connection':('LINK','验证当前模型服务连接'),
 'prepare_context':('FOLDER','选择资料、整理来源并预览'), 'evidence_qa':('CHAT','根据证据回答并附上来源'),
 'agent_analyze':('ROBOT','调用本体及插件完成任务'), 'report_draft':('DOCUMENT','根据已登记线索生成草稿'),
 'qa_history':('HISTORY','回看问题、模型与回答记录'), 'list_sources':('SEARCH','查找当前案件可用的资料'),
 'tutor':('EDUCATION','学习原理、操作和验收方法'), 'learning_status':('BOOK_SHELF','查看课程与学习进度'),
 'web_search':('GLOBE','查询公开资料并保留链接'), 'transcribe':('DOCUMENT','识别图片或转写录音'),
 'detect':('SHIELD','分析媒体并给出初筛提示'), 'extract_clues':('SEARCH','提取账号、电话等可定位线索'),
 'list_media':('FOLDER','浏览当前案件匹配的媒体'), 'create_snapshot':('SAVE','完整复核后创建签名版本'),
 'verify_latest':('SHIELD','核对签名及已提交清单'), 'anchor_payload':('SHARE','导出提交号与清单摘要'),
 'history':('HISTORY','查看已保存的处理记录'), 'preview':('VIEW','先核对命中范围与处理效果'),
 'redact':('HIDE','保留原版，另存脱敏副本'), 'analyze':('SEARCH','解析来源记录并整理线索'),
 'report':('DOCUMENT','汇总已有记录与分析结果'), 'index':('DOCUMENT','生成带位置标记的文字索引')}

class Surface(CardWidget):
    def __init__(self,parent=None):super().__init__(parent);self.setBorderRadius(12);self.setObjectName('workSurface')

class MetricCard(Surface):
    def __init__(self,label,icon_name,parent=None):
        super().__init__(parent);self.setMinimumHeight(86);row=QHBoxLayout(self);row.setContentsMargins(18,14,18,14)
        graphic=IconWidget(icon(icon_name));graphic.setFixedSize(26,26);row.addWidget(graphic);column=QVBoxLayout();column.setSpacing(2)
        self.value=QLabel('0');self.value.setStyleSheet('font-size:25px;font-weight:600;color:#15344b;');column.addWidget(self.value)
        text=CaptionLabel(label);text.setStyleSheet('color:#61758a;');column.addWidget(text);row.addLayout(column);row.addStretch()
    def setValue(self,value):self.value.setText(str(value))

class PageHeader(Surface):
    def __init__(self,title,icon_name):
        super().__init__();row=QHBoxLayout(self);row.setContentsMargins(20,14,20,14);row.setSpacing(14)
        symbol=IconWidget(icon(icon_name));symbol.setFixedSize(30,30);row.addWidget(symbol)
        col=QVBoxLayout();col.setSpacing(2);name=QLabel(title);name.setStyleSheet('font-size:23px;font-weight:600;color:#16364b;');col.addWidget(name)
        self.caption=CaptionLabel('案件工作区  /  '+title);self.caption.setStyleSheet('color:#73879a;');col.addWidget(self.caption);row.addLayout(col);row.addStretch()
        self.context=CaptionLabel('本地工作区');self.context.setMaximumWidth(340);self.context.setWordWrap(True);self.context.setStyleSheet('color:#55738c;background:#edf4fa;border-radius:8px;padding:6px 10px;');row.addWidget(self.context)

class ActionTile(Surface):
    def __init__(self,title,action,callback,primary=False):
        super().__init__();self._title=title;self.setMinimumWidth(226);self.setMinimumHeight(84);self.setMaximumHeight(98)
        self.setClickEnabled(True);self.setCursor(Qt.CursorShape.PointingHandCursor);self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(title);row=QHBoxLayout(self);row.setContentsMargins(12,12,12,12);row.setSpacing(12)
        symbol,hint=ACTION_INFO.get(action,('APPLICATION','查看说明并执行此操作'))
        graphic=IconWidget(icon(symbol));graphic.setFixedSize(23,23);graphic.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents);row.addWidget(graphic)
        col=QVBoxLayout();col.setSpacing(4);label=BodyLabel(title);label.setWordWrap(True);label.setStyleSheet('font-size:14px;font-weight:600;color:#153b55;');label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents);col.addWidget(label)
        caption=CaptionLabel(hint);caption.setWordWrap(True);caption.setStyleSheet('font-size:11px;color:#6b8193;');caption.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents);col.addWidget(caption);row.addLayout(col,1)
        self.setToolTip(title+'\n'+hint);self.clicked.connect(callback)
        if primary:self.setStyleSheet('ActionTile {border:1px solid #c4dfec;background:#edf7fc;border-radius:12px;}')
    def text(self):return self._title
    def sizeHint(self):return QSize(258,88)
    def keyPressEvent(self,event):
        if event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter,Qt.Key.Key_Space):self.clicked.emit();event.accept()
        else:super().keyPressEvent(event)

APP_STYLE='''
QWidget#aiConfigurationDialog{background:#f4f7fb;}
QTabWidget::pane{background:#fff;border:1px solid #e0e8f0;border-radius:10px;}
QTabBar::tab{color:#687f93;background:transparent;padding:10px 16px;border:0;margin-right:3px;}
QTabBar::tab:selected{color:#126b96;background:#eaf4fb;border-bottom:2px solid #1686b7;}
QTabBar::tab:hover{background:#f0f6fb;}
QListWidget#pluginLibrary{background:transparent;border:0;outline:0;}
QListWidget#pluginLibrary::item{color:#28465b;padding:12px;margin:3px 0;border-radius:9px;}
QListWidget#pluginLibrary::item:selected{background:#e4f2fb;color:#0d6794;border-left:3px solid #1686b7;}
QListWidget#pluginLibrary::item:hover{background:#f0f6fb;}
QSplitter::handle{background:transparent;width:10px;}
QTreeWidget,QTableWidget{border:1px solid #e1e9f0;border-radius:9px;background:white;alternate-background-color:#f7fafc;gridline-color:#edf2f7;}
QHeaderView::section{background:#f2f6fa;color:#4b657b;border:0;padding:9px;font-weight:500;}
QSpinBox,QDoubleSpinBox{background:#fff;color:#24435a;border:1px solid #d6e2ec;border-radius:6px;min-height:29px;padding:2px 7px;}
QDialog{background:#f7f9fc;}
'''
