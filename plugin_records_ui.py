"""已保存插件结果的可视化：实际分数、完整文字、原媒体回放与处理历史。"""
import time,hashlib,json
from pathlib import Path
from PySide6.QtCore import Qt,QTimer,QUrl,QPointF,QRectF
from PySide6.QtGui import QPainter,QColor,QPen,QPainterPath,QPixmap
from PySide6.QtMultimedia import QMediaPlayer,QAudioOutput
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QWidget,QSplitter,QTableWidget,QTableWidgetItem,
 QHeaderView,QAbstractItemView,QTabWidget,QPlainTextEdit,QApplication,QSlider,QLabel)
from qfluentwidgets import PushButton,BodyLabel,CaptionLabel,LineEdit
from backend.plugin_reporting import NAMES,STATUS,record_text
from ui_help import bind

def verified_file(row,key,root):
    """媒体只从本案导出目录读取，并重算已登记摘要；不把篡改副本用于回放。"""
    path=Path(row.get(key) or '')
    if not row.get(key) or not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(Path(root).resolve()):raise ValueError('文件不存在或不属于当前案件，请重新运行插件。')
    digest_key={'copy':'copy_sha256','redacted_path':'redacted_sha256'}.get(key)
    if digest_key:
        expected=row.get(digest_key)
        if not expected:raise ValueError('副本缺少登记摘要，不能确认来源。')
        h=hashlib.sha256()
        with path.open('rb') as f:
            for block in iter(lambda:f.read(1<<20),b''):h.update(block)
        if h.hexdigest()!=expected:raise ValueError('副本内容已改变，摘要校验未通过；请重新导出原媒体。')
    return str(path)

class ScoreChart(QWidget):
    def __init__(self):super().__init__();self.row={};self.setMinimumHeight(180)
    def set_record(self,row):self.row=row;self.update()
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing);p.fillRect(self.rect(),QColor('#f3f7fb'));p.setPen(QColor('#29475e'))
        points=self.row.get('window_details') or []
        if not points:p.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter,'没有逐窗口检测数据');return
        area=QRectF(46,28,max(1,self.width()-70),max(1,self.height()-66));end=max(float(w.get('end',0)) for w in points) or 1
        p.drawText(12,18,'分数');p.drawText(int(area.left()-30),int(area.top()+5),'1.0');p.drawText(int(area.left()-30),int(area.bottom()),'0.0');p.drawRect(area)
        threshold=self.row.get('threshold')
        if isinstance(threshold,(int,float)):
            y=area.bottom()-max(0,min(1,threshold))*area.height();p.setPen(QPen(QColor('#d88830'),1,Qt.PenStyle.DashLine));p.drawLine(QPointF(area.left(),y),QPointF(area.right(),y));p.drawText(QPointF(area.left()+6,y-4),'阈值 '+str(threshold))
        path=QPainterPath()
        for i,w in enumerate(points):
            x=area.left()+(float(w.get('start',0))+float(w.get('end',0)))/2/end*area.width();y=area.bottom()-max(0,min(1,float(w['score'])))*area.height()
            if i:path.lineTo(x,y)
            else:path.moveTo(x,y)
        p.setPen(QPen(QColor('#147ca7'),2));p.drawPath(path)
        for w in points:
            x=area.left()+(float(w.get('start',0))+float(w.get('end',0)))/2/end*area.width();y=area.bottom()-max(0,min(1,float(w['score'])))*area.height();p.drawEllipse(QPointF(x,y),3,3)
        p.drawText(QPointF(area.left(),area.bottom()+23),'0 秒');p.drawText(QPointF(area.right()-60,area.bottom()+23),str(round(end,2))+' 秒')

class PluginRecordsDialog(QDialog):
    def __init__(self,owner,pid,case_root):
        super().__init__(owner);self.owner=owner;self.pid=pid;self.cid=owner.cid;self.root=Path(case_root);self.rows=[];self.current={}
        self.setWindowTitle(NAMES.get(pid,pid)+' · 结果明细');self.resize(1180,780)
        layout=QVBoxLayout(self);intro=BodyLabel('选择一条记录查看具体结果；文字可复制，媒体校验通过后可直接播放。');intro.setWordWrap(True);layout.addWidget(intro)
        row=QHBoxLayout();self.query=LineEdit();self.query.setPlaceholderText('搜索来源、识别文字或检测提示');self.query.textChanged.connect(self.filter);row.addWidget(self.query,1)
        refresh=PushButton('刷新结果');refresh.clicked.connect(self.fetch);row.addWidget(refresh);self.copy=PushButton('复制完整结果');self.copy.clicked.connect(lambda:QApplication.clipboard().setText(self.details.toPlainText()));row.addWidget(self.copy);layout.addLayout(row)
        self.state=CaptionLabel('正在读取案件中已保存的结果…');self.state.setWordWrap(True);layout.addWidget(self.state)
        split=QSplitter(Qt.Orientation.Vertical);layout.addWidget(split,1)
        self.table=QTableWidget(0,5);self.table.setHorizontalHeaderLabels(['来源文件 / 提交','处理时间 UTC','状态','核心结果','记录编号']);self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection);self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);self.table.setAlternatingRowColors(True);self.table.setWordWrap(False);self.table.setColumnWidth(0,350);self.table.setColumnWidth(1,180);self.table.setColumnWidth(3,320);self.table.horizontalHeader().setStretchLastSection(True);self.table.itemSelectionChanged.connect(self.selected);split.addWidget(self.table)
        lower=QWidget();box=QVBoxLayout(lower);self.metric_label=BodyLabel('');self.metric_label.setWordWrap(True);self.metric_label.setStyleSheet('background:#e8f3f9;color:#125c7e;padding:12px;border-radius:8px;font-size:16px;');box.addWidget(self.metric_label)
        self.tabs=QTabWidget();box.addWidget(self.tabs,1);self.details=QPlainTextEdit();self.details.setReadOnly(True);self.tabs.addTab(self.details,'完整结果与文字')
        self.chart=ScoreChart();self.tabs.addTab(self.chart,'检测曲线');self.tabs.setTabVisible(1,pid=='media_deepfake')
        media=QWidget();ml=QVBoxLayout(media);self.image=QLabel();self.image.setAlignment(Qt.AlignmentFlag.AlignCenter);self.image.setMinimumHeight(100);ml.addWidget(self.image)
        self.video=QVideoWidget();self.video.setMinimumHeight(180);ml.addWidget(self.video,1)
        self.player=QMediaPlayer(self);self.audio=QAudioOutput(self);self.player.setAudioOutput(self.audio);self.player.setVideoOutput(self.video)
        row=QHBoxLayout();self.play=PushButton('校验并播放原媒体');self.play.clicked.connect(self.load_media);row.addWidget(self.play);pause=PushButton('暂停 / 继续');pause.clicked.connect(self.toggle);row.addWidget(pause);stop=PushButton('停止播放');stop.clicked.connect(self.player.stop);row.addWidget(stop);ml.addLayout(row)
        self.seek=QSlider(Qt.Orientation.Horizontal);self.seek.sliderMoved.connect(self.player.setPosition);ml.addWidget(self.seek);self.clock=CaptionLabel('00:00 / 00:00');ml.addWidget(self.clock)
        self.player.durationChanged.connect(lambda n:self.seek.setRange(0,int(n)));self.player.positionChanged.connect(self.tick);self.player.errorOccurred.connect(lambda *a:self.state.setText('媒体播放失败：'+self.player.errorString()));self.tabs.addTab(media,'来源预览与播放');split.addWidget(lower);split.setSizes([220,460])
        row=QHBoxLayout();self.artifact=PushButton('查看保存文件');self.artifact.clicked.connect(self.open_artifact);row.addWidget(self.artifact);row.addStretch();close=PushButton('关闭');close.clicked.connect(self.accept);row.addWidget(close);layout.addLayout(row)
        for w,title,hint in [(self.table,'插件结果记录','选一条记录查看具体结果。'),(self.details,'完整识别与检测内容','这里保留识别全文和来源，选中文字即可复制。'),(self.chart,'逐窗口检测曲线','查看各时段的检测分数和阈值。'),(self.play,'校验并播放原媒体','检查副本摘要后播放原音频或视频。'),(self.seek,'播放进度','拖动到需要核对的时间位置。')]:bind(w,title,hint,'plugin-records:'+title)
        QTimer.singleShot(0,self.fetch)
    def fetch(self):
        if self.owner.busy:return
        cid=self.cid;pid=self.pid
        def run():
            try:
                ident=self.owner.api('cases/'+cid+'/plugins/'+pid+'/history',{})['task_id'];self.owner.active_task=ident
                while True:
                    state=self.owner.api('tasks/'+ident)
                    if state['status']=='completed':return state['result']
                    if state['status']!='running':return {'error':state.get('error','读取失败')}
                    time.sleep(.2)
            except Exception as exc:return {'error':str(exc)}
        self.owner.job('读取插件结果',run,self.render)
    def render(self,result):
        from shiboken6 import isValid
        if not isValid(self) or not self.isVisible():return
        if result.get('error'):self.state.setText(str(result['error']));return
        self.rows=result.get('items',[])
        if self.pid=='git_snapshot' and not self.rows:self.rows=[dict(source=line,status='completed') for line in result.get('history','').splitlines()]
        self.state.setText('已保存 '+str(result.get('count',len(self.rows)))+' 条记录；结果文件会随最终报告一并归集到案件成果。');self.filter()
    def filter(self,*unused):
        query=self.query.text().strip().casefold();self.visible=[r for r in reversed(self.rows) if not query or query in json.dumps(r,ensure_ascii=False).casefold()];self.table.setRowCount(len(self.visible))
        for i,r in enumerate(self.visible):
            if self.pid=='media_deepfake':summary=('模型分数 %.4f'%r['score'] if isinstance(r.get('score'),(int,float)) else '没有检测分数')+' · '+str(r.get('verdict') or r.get('reason',''))
            elif self.pid=='media_transcribe':summary=str(sum(len(s.get('text','')) for s in r.get('segments',[])))+' 字 · '+str(len(r.get('segments',[])))+' 段'
            elif self.pid=='report_redact':summary='；'.join(str(k)+' '+str(v)+' 处' for k,v in r.get('counts',{}).items())
            else:summary=r.get('subject','签名快照')
            values=[r.get('source') or r.get('commit',''),r.get('time',''),STATUS.get(r.get('status'),r.get('status','已记录')),summary,r.get('id',r.get('commit',''))]
            for j,v in enumerate(values):item=QTableWidgetItem(str(v));item.setToolTip(str(v));self.table.setItem(i,j,item)
        if self.visible:self.table.selectRow(0)
        else:self.current={};self.player.stop();self.details.setPlainText('暂无已保存结果。请先运行插件流程，或修改搜索条件。');self.metric_label.setText('没有匹配结果');self.play.setEnabled(False);self.artifact.setEnabled(False)
    def selected(self):
        index=self.table.currentRow()
        if not 0<=index<len(getattr(self,'visible',[])):return
        self.player.stop();self.player.setSource(QUrl());r=self.visible[index];self.current=r;self.image.clear();self.image.hide();self.video.hide();self.seek.setValue(0)
        text=record_text(r,self.pid)
        if self.pid=='git_snapshot':text='提交：'+str(r.get('commit',r.get('source','')))+'\n时间 UTC：'+str(r.get('time',''))+'\n说明：'+str(r.get('subject',''))
        self.details.setPlainText(text)
        if self.pid=='media_deepfake':
            score=r.get('score');threshold=r.get('threshold');seconds=lambda k:('%.2f'%r[k]) if isinstance(r.get(k),(int,float)) else '—'
            self.metric_label.setText(('模型伪造分数：%.4f'%score if isinstance(score,(int,float)) else '未检测 · 没有分数')+'   |   阈值：'+str(threshold if threshold is not None else '未提供')+'   |   覆盖：'+seconds('covered_seconds')+' / '+seconds('duration_seconds')+' 秒\n'+str(r.get('verdict') or r.get('reason',''))+'（模型分数用于筛查，不等同于已确认的伪造概率）');self.chart.set_record(r)
        elif self.pid=='media_transcribe':self.metric_label.setText('识别文字：'+str(sum(len(s.get('text','')) for s in r.get('segments',[])))+' 字   |   片段：'+str(len(r.get('segments',[])))+'   |   引擎：'+str(r.get('engine','未提供')))
        else:self.metric_label.setText(NAMES.get(self.pid,self.pid)+' · '+str(r.get('source',r.get('subject','处理记录'))))
        self.play.setEnabled(bool(r.get('copy')));self.play.setText('校验并预览原图' if r.get('kind')=='image' else '校验并播放原媒体');self.artifact.setEnabled(bool(r.get('text_path') or r.get('redacted_path')))
    def load_media(self):
        row=dict(self.current)
        def run():
            try:return dict(path=verified_file(row,'copy',self.root))
            except Exception as exc:return dict(error=str(exc))
        def ready(result):
            from shiboken6 import isValid
            if not isValid(self) or not self.isVisible() or self.current.get('id')!=row.get('id'):return
            if result.get('error'):self.state.setText(result['error']);return
            self.tabs.setCurrentIndex(2);self.state.setText('来源副本摘要校验通过。')
            if row.get('kind')=='image':
                self.image.show();pix=QPixmap(result['path']);self.image.setPixmap(pix.scaled(850,350,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
            else:self.video.setVisible(row.get('kind')=='video');self.player.setSource(QUrl.fromLocalFile(result['path']));self.player.play()
        self.owner.job('校验来源副本',run,ready)
    def toggle(self):
        if self.player.playbackState()==QMediaPlayer.PlaybackState.PlayingState:self.player.pause()
        elif not self.player.source().isEmpty():self.player.play()
    def tick(self,n):
        if not self.seek.isSliderDown():self.seek.setValue(int(n))
        fmt=lambda t:f'{int(t)//60000:02d}:{int(t)//1000%60:02d}'
        self.clock.setText(fmt(n)+' / '+fmt(self.player.duration()))
    def open_artifact(self):
        row=dict(self.current);key='redacted_path' if row.get('redacted_path') else 'text_path'
        try:path=verified_file(row,key,self.root)
        except Exception as exc:self.state.setText(str(exc));return
        self.owner.preview_path(path,note='本案插件保存的结果文件。')
    def done(self,result):self.player.stop();super().done(result)
