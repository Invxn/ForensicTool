"""真实初始化驱动的原生启动页，未知总量不伪造百分比。"""
import math,time
from PySide6.QtCore import Qt,QTimer,QRectF,Signal
from PySide6.QtGui import QPainter,QColor,QLinearGradient,QPen,QFont
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QApplication
from qfluentwidgets import BodyLabel,PushButton,PrimaryPushButton
from dafeiyu_frames import DafeiyuFrames

class StartupSplash(QWidget):
    retry=Signal()
    quit_requested=Signal()
    def __init__(self,version):
        super().__init__(None,Qt.WindowType.SplashScreen|Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground);self.setFixedSize(740,430)
        self.version=version;self.started=time.monotonic();self.frames=DafeiyuFrames();self.error=False
        l=QVBoxLayout(self);l.setContentsMargins(38,260,38,25)
        self.caption=BodyLabel('正在构建工作界面…');self.caption.setWordWrap(True);self.caption.setStyleSheet('color:#d4e7fc;font-size:15px;background:transparent;');l.addWidget(self.caption)
        self.detail=BodyLabel('本机引擎 · 案件与插件 · 工作界面');self.detail.setWordWrap(True);self.detail.setMaximumHeight(96);self.detail.setStyleSheet('color:#8cabc9;background:transparent;');l.addWidget(self.detail)
        row=QHBoxLayout();row.addStretch();self.retry_button=PrimaryPushButton('重新启动');self.retry_button.clicked.connect(self.retry.emit);row.addWidget(self.retry_button)
        self.quit_button=PushButton('退出');self.quit_button.clicked.connect(self.quit_requested.emit);row.addWidget(self.quit_button);l.addLayout(row)
        self.retry_button.hide();self.quit_button.hide()
        self.timer=QTimer(self);self.timer.timeout.connect(self.update);self.timer.start(40)
    def set_stage(self,text):
        self.error=False;self.caption.setText(text+'…');self.detail.setText('初始化完成后自动进入；不访问模型服务。');self.retry_button.hide();self.quit_button.hide()
    def failed(self,message):
        self.error=True;self.caption.setText('启动未完成');self.detail.setText(message);self.detail.setToolTip(message);self.retry_button.show();self.quit_button.show()
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        g=QLinearGradient(0,0,740,430);g.setColorAt(0,QColor('#0d1b36'));g.setColorAt(.6,QColor('#16365a'));g.setColorAt(1,QColor('#254d6a'))
        p.setPen(Qt.PenStyle.NoPen);p.setBrush(g);p.drawRoundedRect(0,0,740,430,23,23)
        p.setBrush(QColor(92,171,235,16));p.drawEllipse(420,-85,380,380)
        p.setPen(QColor('#80caff'));p.setFont(QFont(QApplication.font().family(),10));p.drawText(40,54,'FORENSIC WORKSPACE  /  '+self.version)
        p.setPen(QColor('#f3f8ff'));p.setFont(QFont(QApplication.font().family(),28,QFont.Weight.Bold));p.drawText(38,132,'证迹 ForensicTool')
        p.setFont(QFont(QApplication.font().family(),12));p.setPen(QColor('#b3cce5'));p.drawText(41,171,'从完整性核验，到有来源的证据分析')
        elapsed=time.monotonic()-self.started
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawPixmap(QRectF(491,33,211,211),self.frames.frame_at('idle',elapsed),QRectF(0,0,256,256))
        p.setPen(QPen(QColor('#294c6c'),4));p.drawLine(40,237,700,237)
        if not self.error:
            x=40+(math.sin(elapsed*1.5)+1)*245
            p.setPen(QPen(QColor('#79c9ff'),4));p.drawLine(int(x),237,int(x)+170,237)
        else:p.setPen(QPen(QColor('#f0b379'),4));p.drawLine(40,237,700,237)
    def closeEvent(self,event):self.timer.stop();super().closeEvent(event)
