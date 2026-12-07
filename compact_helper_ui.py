"""精灵短提示与小型软件问答窗；问答独立排队，不锁住取证界面。"""
import html,time,threading
from PySide6.QtCore import Qt,QThreadPool,QPoint,QRect,QRectF
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QLabel,QApplication,QToolTip
from qfluentwidgets import LineEdit,ComboBox,PushButton,PrimaryPushButton,CheckBox
from ai_workspace_ui import browse,assistant_markup
from backend.software_navigation import source_names
from shiboken6 import isValid
from ui_help import short_hint
from PySide6.QtGui import QPainter,QPainterPath,QColor,QPen

class HoverHint(QDialog):
    def __init__(self,pet):
        flags=Qt.WindowType.ToolTip|Qt.WindowType.FramelessWindowHint|Qt.WindowType.WindowStaysOnTopHint|Qt.WindowType.NoDropShadowWindowHint
        super().__init__(None,flags)
        self.pet=pet;self.tail_side='bottom';self.tail_x=100;self.content_height=18
        for attribute in (Qt.WidgetAttribute.WA_ShowWithoutActivating,Qt.WidgetAttribute.WA_TransparentForMouseEvents,Qt.WidgetAttribute.WA_TranslucentBackground,Qt.WidgetAttribute.WA_NoSystemBackground):self.setAttribute(attribute)
        self.setAutoFillBackground(False);self.setStyleSheet('HoverHint{background:transparent;border:none;} QLabel{background:transparent;border:none;color:#34546b;font-size:12px;}')
        self.title=QLabel(self);self.title.hide()
        self.text=QLabel(self);self.text.setWordWrap(True);self.text.setAlignment(Qt.AlignmentFlag.AlignCenter);self.text.setTextFormat(Qt.TextFormat.PlainText)
    def text_geometry(self):
        top=18 if self.tail_side=='top' else 0
        self.text.setGeometry(30,top+21,self.width()-60,self.content_height)
        self.update()
    def show_hint(self,info):
        if self.pet.bubble.isVisible():self.hide();return
        QToolTip.hideText();self.title.setText(info.get('name','这个入口'));self.text.setText(short_hint(info))
        fm=self.text.fontMetrics();screen=(QApplication.screenAt(self.pet.pos()) or QApplication.primaryScreen()).availableGeometry()
        width=min(max(190,fm.horizontalAdvance(self.text.text())+64),320,screen.width()-16);inner=max(80,width-60)
        self.content_height=fm.boundingRect(QRect(0,0,inner,10000),int(Qt.TextFlag.TextWordWrap),self.text.text()).height()+3
        self.setFixedSize(width,self.content_height+60);self.pet.position_hint();self.text_geometry();self.show()
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing,True)
        top=18 if self.tail_side=='top' else 0;rect=QRectF(3,top+3,self.width()-6,self.height()-24)
        def point(x,y):return (rect.left()+x*rect.width(),rect.top()+y*rect.height())
        cloud=QPainterPath();cloud.moveTo(*point(.14,.78))
        for points in [(.02,.79,-.01,.52,.09,.39),(.04,.16,.23,.06,.32,.23),(.39,-.02,.59,-.02,.66,.20),(.80,.04,.95,.18,.90,.39),(1.03,.42,1.02,.69,.91,.74),(.85,.97,.68,.95,.62,.81),(.51,.97,.34,.95,.28,.82),(.23,.94,.16,.92,.14,.78)]:cloud.cubicTo(*point(*points[:2]),*point(*points[2:4]),*point(*points[4:]))
        cloud.closeSubpath();p.setPen(QPen(QColor('#b6d7e7'),.9));p.setBrush(QColor('#f7fcff'));p.drawPath(cloud)
        x=max(14,min(self.tail_x,self.width()-14))
        for dx,y,radius in ((0,16,4.2),(3,5,2.5)) if self.tail_side=='top' else ((0,self.height()-16,4.2),(3,self.height()-5,2.5)):
            p.drawEllipse(QRectF(x+dx-radius,y-radius,radius*2,radius*2))

class CompactChat(QDialog):
    def __init__(self,pet):
        super().__init__(None,Qt.WindowType.Tool|Qt.WindowType.FramelessWindowHint|Qt.WindowType.WindowStaysOnTopHint)
        self.pet=pet;self.pinned=False;self.entries=[];self.scope=None;self.request_scope=None;self.working=False;self.task_id='';self.closing=threading.Event();self.jobs=[];self.pool=QThreadPool(self);self.pool.setMaxThreadCount(1)
        self.setMinimumSize(310,290);self.resize(338,310);self.setStyleSheet('CompactChat{background:#fcfdff;border:1px solid #d1dced;border-radius:12px;}')
        l=QVBoxLayout(self);l.setContentsMargins(12,9,12,10);l.setSpacing(7)
        row=QHBoxLayout();self.title=QLabel('小助手 · 软件问答');self.title.setStyleSheet('font-weight:600;color:#345271;');row.addWidget(self.title,1)
        close=PushButton('收起');close.setFixedSize(46,25);close.setStyleSheet('padding:0;color:#425a72;background:white;border:1px solid #d9e2eb;border-radius:5px;font-size:11px;');close.clicked.connect(self.hide);row.addWidget(close);l.addLayout(row)
        self.text=browse();self.text.setStyleSheet('QTextBrowser{background:white;border:0;color:#304762;font-size:13px;padding:5px;}');self.text.anchorClicked.connect(self.navigate);self.text.setMinimumHeight(66);l.addWidget(self.text,1)
        self.input=LineEdit();self.input.setPlaceholderText('问我：报告在哪、这个按钮做什么…');self.input.returnPressed.connect(self.send);l.addWidget(self.input)
        row=QHBoxLayout();self.mode=ComboBox();self.mode.addItems(['本地帮助','模型解答']);self.mode.setMaximumWidth(102);row.addWidget(self.mode)
        self.web=CheckBox('联网补充');self.web.setToolTip('使用AI配置中的搜索服务，仅发送本次查询词。');self.web.setEnabled(False);row.addWidget(self.web)
        self.send_button=PrimaryPushButton('发送');self.send_button.clicked.connect(self.send);row.addWidget(self.send_button);l.addLayout(row)
        row=QHBoxLayout();self.consent=CheckBox('允许模型接收本次问题和软件帮助');self.consent.setStyleSheet('font-size:11px;');row.addWidget(self.consent);l.addLayout(row)
        self.consent.toggled.connect(lambda yes:self.mode.setCurrentIndex(1 if yes else 0));self.mode.currentIndexChanged.connect(lambda i:self.web.setEnabled(i==1))
        row=QHBoxLayout();full=PushButton('打开完整工作台');full.clicked.connect(pet.assistant.dock);row.addWidget(full)
        settings=PushButton('AI配置');settings.clicked.connect(pet.assistant.owner.open_ai_settings);row.addWidget(settings);l.addLayout(row)
        self.follow=PushButton('追问此功能');self.follow.hide();self.current_function=''
        self.render()
    def sync_scope(self):
        o=self.pet.assistant.owner;key=(o.actor,o.cid)
        if key!=self.scope:
            self.scope=key;self.entries=[];self.consent.setChecked(False);self.web.setChecked(False)
    def render(self):
        self.sync_scope()
        parts=['<p style="color:#74849a">我在呢。可以问我功能用途和入口位置。</p>']
        for row in self.entries[-8:]:
            parts.append('<b>'+('你' if row['role']=='user' else '小助手')+'</b><div>'+assistant_markup(row['content'])+'</div>')
            names=source_names(row.get('references',[]))
            if names:parts.append('<p style="color:#78899a;font-size:11px">依据：'+html.escape('、'.join(names[:3]))+'</p>')
            for nav in row.get('navigation',[]):parts.append('<p><a href="forensic:'+html.escape(nav['id'],quote=True)+'">打开'+html.escape(nav['label'])+' →</a></p>')
        self.text.setHtml(''.join(parts));self.fit_content();self.text.verticalScrollBar().setValue(self.text.verticalScrollBar().maximum())
    def fit_content(self):
        if not isValid(self):return
        screen=(QApplication.screenAt(self.pet.pos()) or QApplication.primaryScreen()).availableGeometry()
        last=self.entries[-1]['content'] if self.entries else self.text.toPlainText()
        width=min(380 if len(last)>160 else 338,screen.width()-16)
        self.text.document().setTextWidth(max(120,width-38))
        content=min(275,max(70,int(self.text.document().size().height())+12))
        layout=self.layout();m=layout.contentsMargins()
        chrome=m.top()+m.bottom()+layout.spacing()*(layout.count()-1)+sum(layout.itemAt(i).sizeHint().height() for i in range(layout.count()) if layout.itemAt(i).widget() is not self.text)
        self.resize(width,min(max(290,chrome+content),screen.height()-16))
        if not getattr(self,'user_positioned',False) and hasattr(self.pet,'bubble'):self.pet.position_bubble()
        else:self.move(max(screen.left()+8,min(self.x(),screen.right()-self.width()-8)),max(screen.top()+8,min(self.y(),screen.bottom()-self.height()-8)))
    def showEvent(self,event):
        self.pet.hint.hide();QToolTip.hideText();self.fit_content();super().showEvent(event)
    def navigate(self,url):
        if url.scheme()!='forensic':return
        o=self.pet.assistant.owner;key=url.path();routes={'pluginPipeline':'workflow_page','reports':'report_page','timeline':'timeline_page','evidence':'evidence_page','review':'review_page','plugins':'plugins_page','softwareAssistant':'assistant_page'}
        o.show();o.raise_()
        if key=='plugin_ai_assistant':o.open_plugin('ai_assistant')
        elif key in routes:o.switchTo(getattr(o,routes[key]))
    def show_message(self,text,title='小助手 · 软件问答',automatic=False):
        if automatic and self.pinned:return
        self.pet.hint.hide();self.title.setText(title);self.text.setHtml(assistant_markup(text));self.fit_content();self.show()
    def send(self):
        q=self.input.text().strip();o=self.pet.assistant.owner
        if not q or self.working:return
        self.sync_scope();self.request_scope=self.scope
        if self.mode.currentIndex()==1 and not self.consent.isChecked():self.show_message('先勾选允许模型回答，或切换到本地帮助。');return
        current=o.stackedWidget.currentWidget()
        body=dict(question=q,mode='qa' if self.mode.currentIndex()==1 else 'local',case_id=o.cid,consent=self.consent.isChecked(),compact=True,web_search=self.web.isChecked() and self.mode.currentIndex()==1,ui_context=dict(page=current.objectName() if current else '',control=getattr(self.pet,'last_context_info',{})),history=[dict(role=r['role'],content=r['content']) for r in self.entries[-6:]])
        self.entries.append(dict(role='user',content=q));self.input.clear();self.render();self.working=True;self.pinned=True;self.send_button.setEnabled(False)
        def ask(request):
            self.task_id=o.api('assistant/tasks',request,quiet=True)['task_id']
            while not self.closing.is_set():
                state=o.api('tasks/'+self.task_id,quiet=True)
                if state['status']=='completed':return state['result']
                if state['status']!='running':return dict(error=state.get('error','问答未完成'))
                time.sleep(.25)
            return dict(error='问答已取消')
        def run():
            try:
                result=ask(body)
                if result.get('error') and body['mode']=='qa' and not self.closing.is_set():
                    reason=result['error'];result=ask(dict(body,mode='local',consent=False,web_search=False));result['model_notice']='本次使用本地帮助：'+reason
                return result
            except Exception as exc:return dict(error=str(exc))
        from desktop import Worker
        worker=Worker(run);self.jobs.append(worker);worker.signals.done.connect(self.completed);worker.signals.failed.connect(lambda text:self.completed(dict(error=text)));self.pool.start(worker)
    def completed(self,result):
        self.working=False;self.send_button.setEnabled(True)
        if self.closing.is_set():return
        self.sync_scope()
        if self.request_scope!=self.scope:self.render();return
        answer=result.get('answer') or '这次没能完成：'+result.get('error','请稍后重试')
        notice=result.get('model_notice') or result.get('web_status')
        if notice:answer+='\n'+notice
        self.entries.append(dict(role='assistant',content=answer,navigation=result.get('navigation',[]),references=result.get('references',[])+result.get('web_references',[])));self.render()
    def hideEvent(self,event):self.pinned=False;super().hideEvent(event)
    def mousePressEvent(self,e):
        if e.button()==Qt.MouseButton.LeftButton and e.position().y()<35:self.drag_offset=e.globalPosition().toPoint()-self.pos()
    def mouseMoveEvent(self,e):
        if getattr(self,'drag_offset',None) is not None:self.user_positioned=True;self.move(e.globalPosition().toPoint()-self.drag_offset)
    def mouseReleaseEvent(self,e):self.drag_offset=None
    def shutdown(self):
        self.closing.set()
        if self.working and self.task_id:
            try:self.pet.assistant.owner.api('tasks/'+self.task_id+'/cancel',{},quiet=True)
            except Exception:pass
        self.hide()
