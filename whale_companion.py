"""原生拟人大肥鱼、就近按钮讲解和气泡交互。角色素材：YunYueSama/codex-deepseek-pet。"""
import math,random,time
from shiboken6 import isValid
from collections import OrderedDict
from pathlib import Path
from PySide6.QtCore import Qt,QPoint,QRectF,QTimer,QSettings,QEvent
from PySide6.QtGui import QPainter,QColor,QPen,QFont,QPixmap,QCursor,QRegion
from PySide6.QtWidgets import QWidget,QDialog,QVBoxLayout,QHBoxLayout,QApplication,QAbstractButton,QMenu,QCheckBox,QToolTip
from qfluentwidgets import BodyLabel,LineEdit,ComboBox,PushButton,PrimaryPushButton,CheckBox
from ai_workspace_ui import browse

from dafeiyu_frames import DafeiyuFrames as WhaleFrames,STATES,ASSETS

from ui_help import describe as describe_control,target as help_target,annotate_owner,interactive

from compact_helper_ui import CompactChat as SpeechBubble,HoverHint

class Companion(QWidget):
    def __init__(self,assistant):
        super().__init__(None,Qt.WindowType.Tool|Qt.WindowType.FramelessWindowHint|Qt.WindowType.WindowStaysOnTopHint)
        self.assistant=assistant;self.offset=None;self.dragged=False;self.state='待命';self.frames=WhaleFrames();self.tick=0;self.animation='idle';self.animation_started=time.monotonic();self.last_action=time.monotonic();self.next_idle=self.last_action+15
        self.hover_widget=None;self.hover_target=None;self.hover_since=0;self.auto_help=True;self.hover_shown=None;self.bubble=SpeechBubble(self);self.hint=HoverHint(self);self.last_context_info={}
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground);self.resize(112,126)
        self.setToolTip('大肥鱼：点击气泡对话，拖动移动，右键设置')
        self.settings=QSettings('ForensicTool','WhaleCompanion');self.auto_help=self.settings.value('autoHelp',True,type=bool)
        pos=self.settings.value('position',QApplication.primaryScreen().availableGeometry().bottomRight()-QPoint(180,190))
        self.move(pos if isinstance(pos,QPoint) else QPoint(900,600));self.clamp()
        self.timer=QTimer(self);self.timer.timeout.connect(self.animate);self.timer.start(40)
        self.hover_timer=QTimer(self);self.hover_timer.timeout.connect(self.inspect_cursor);self.hover_timer.start(250)
        QApplication.instance().installEventFilter(self)
    def set_animation(self,state):
        if state!=self.animation:self.animation=state;self.tick=0;self.animation_started=time.monotonic()
    def animate(self):
        if not isValid(self) or not self.isVisible():return
        now=time.monotonic()
        if self.offset is not None:target='carrying'
        elif self.assistant.running:target='read' if '执行' in self.assistant.context.text() else 'working'
        elif now-self.last_action<4 and self.state in ('已完成','需检查'):target='done' if self.state=='已完成' else 'error'
        elif now-self.last_action>90:target='sleeping'
        elif self.animation in ('hum','stretch','tail') and self.tick<self.frames.source(self.animation)[1]:target=self.animation
        elif now>self.next_idle:
            target=random.choice(['hum','stretch','tail']);self.next_idle=now+random.randint(12,30)
        else:target='idle'
        self.set_animation(target);root,count,duration=self.frames.source(target);self.tick=int((now-self.animation_started)*count/duration);self.update()
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform,True)
        elapsed=time.monotonic()-self.animation_started
        breath=math.sin(elapsed*2.1)*.007 if self.animation in ('idle','sleeping') else 0
        p.translate(self.width()/2,self.height()-10);p.scale(1,1+breath);p.translate(-self.width()/2,-self.height()+10)
        p.drawPixmap(QRectF(0,6,self.width(),self.width()),self.frames.frame_at(self.animation,elapsed),QRectF(0,0,256,256))
    def open_chat(self):
        self.hint.hide();QToolTip.hideText();self.bubble.pinned=True;self.bubble.render();self.position_bubble();self.bubble.show();self.bubble.raise_();self.bubble.input.setFocus()
    def position_hint(self):
        r=(QApplication.screenAt(self.pos()) or QApplication.primaryScreen()).availableGeometry();hint=self.hint
        if not hasattr(self,'_visible_sprite_rect'):
            pix=self.frames.frame_at('idle',0);self._visible_sprite_rect=QRegion(pix.mask()).boundingRect()
        box=self._visible_sprite_rect
        head_x=self.x()+self.width()*(box.center().x()/256)
        head_y=self.y()+6+self.width()*(box.top()/256)
        x=max(r.left()+4,min(round(head_x-hint.width()/2),r.right()-hint.width()-4))
        y=round(head_y-hint.height()+2);hint.tail_side='bottom'
        if y<r.top()+4:
            hint.tail_side='top';y=round(self.y()+6+self.width()*(box.bottom()/256)-2)
        hint.tail_x=head_x-x;hint.move(x,max(r.top()+4,min(y,r.bottom()-hint.height()-4)));hint.text_geometry()
    def position_bubble(self):
        screen=QApplication.screenAt(self.pos()) or QApplication.primaryScreen();r=screen.availableGeometry();b=self.bubble
        x=max(r.left()+8,min(self.x()+self.width()-b.width(),r.right()-b.width()-8));y=self.y()-b.height()-8
        if y<r.top():y=min(r.bottom()-b.height(),self.y()+self.height()+8)
        b.move(x,max(r.top(),y))
    def clamp(self):
        r=(QApplication.screenAt(self.pos()) or QApplication.primaryScreen()).availableGeometry()
        self.move(max(r.left(),min(self.x(),r.right()-self.width())),max(r.top(),min(self.y(),r.bottom()-self.height())))
    def showEvent(self,event):
        self.last_action=time.monotonic();super().showEvent(event)
    def hideEvent(self,event):self.bubble.hide();self.hint.hide();super().hideEvent(event)
    def mousePressEvent(self,e):
        if e.button()==Qt.MouseButton.RightButton:
            menu=QMenu(self);check=menu.addAction('鼠标悬停时讲解功能');check.setCheckable(True);check.setChecked(self.auto_help)
            check.triggered.connect(self.toggle_help);menu.addAction('角色来源与许可',self.show_credits);menu.addAction('完整对话',self.assistant.open_float);menu.addAction('关闭悬浮精灵',lambda:self.assistant.set_pet_enabled(False));menu.exec(e.globalPosition().toPoint());return
        if e.button()!=Qt.MouseButton.LeftButton:return
        self.offset=e.globalPosition().toPoint()-self.pos();self.dragged=False;self.press=e.globalPosition().toPoint();self.last_action=time.monotonic()
    def mouseMoveEvent(self,e):
        if self.offset is not None:
            if (e.globalPosition().toPoint()-self.press).manhattanLength()>5:self.dragged=True
            self.move(e.globalPosition().toPoint()-self.offset)
            if self.bubble.isVisible():self.position_bubble()
            if self.hint.isVisible():self.position_hint()
    def mouseReleaseEvent(self,e):
        if e.button()!=Qt.MouseButton.LeftButton:return
        if self.offset is not None and not self.dragged:
            if self.bubble.isVisible():self.bubble.hide()
            else:self.open_chat()
        self.offset=None;self.clamp();self.settings.setValue('position',self.pos())
    def show_credits(self):
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.information(self,'角色来源与许可','蓝色大肥鱼\n作者：YunYueSama\n仓库：https://github.com/YunYueSama/codex-deepseek-pet\n许可：大肥鱼项目署名许可1.0（非标准MIT）。\n本软件修改：Qt原生图集播放、动作状态映射、气泡与功能讲解。\n完整许可及第三方素材边界保存在assets/companion_dafeiyu。')
    def toggle_help(self,value):self.auto_help=value;self.settings.setValue('autoHelp',value)
    def eventFilter(self,obj,event):
        # 语义登记会触发Qt的属性/提示事件；阻止全局过滤器重入，也忽略销毁中的控件。
        if getattr(self,'_help_filter_active',False) or not isValid(self) or not isValid(obj):return False
        self._help_filter_active=True
        try:
            if isinstance(obj,QWidget):
                typ=event.type()
                if typ==QEvent.Type.ToolTip and self.auto_help and self.isVisible():
                    QToolTip.hideText();return True
                if typ==QEvent.Type.Show:
                    annotate_owner(obj)
                    if obj is self.assistant.owner:annotate_owner(self.assistant.owner)
                if typ in (QEvent.Type.Enter,QEvent.Type.HoverEnter,QEvent.Type.MouseMove):
                    w=help_target(obj)
                    if w is not None and isValid(w):
                        annotate_owner(obj.window());info=describe_control(w,QCursor.pos())
                        # 精灵可见时由单一气泡讲解，避免系统工具提示重复叠加。
                        if info and not self.isVisible():w.setToolTip(info['description'])
                        if isValid(self.bubble) and not self.bubble.isAncestorOf(w) and w is not self.bubble:self.hover_widget=w
        except RuntimeError:
            self.hover_widget=None;self.hover_target=None;self.hover_shown=None
        finally:self._help_filter_active=False
        return False
    def near_control(self,pos):
        # QApplication只能命中本进程Qt控件，包含主窗口、弹窗、菜单和下拉列表。
        w=QApplication.widgetAt(pos)
        if w is not None:return help_target(w)
        import os
        if os.name=='nt':
            import ctypes
            from ctypes import wintypes
            user=ctypes.windll.user32
            user.WindowFromPoint.argtypes=[wintypes.POINT];user.WindowFromPoint.restype=wintypes.HWND
            user.GetAncestor.argtypes=[wintypes.HWND,wintypes.UINT];user.GetAncestor.restype=wintypes.HWND
            native_point=wintypes.POINT()
            # 使用Windows物理坐标命中原生窗口，避免混用Qt逻辑坐标造成高DPI偏移。
            user.GetCursorPos(ctypes.byref(native_point));native=user.GetAncestor(user.WindowFromPoint(native_point),2)
            for window in QApplication.topLevelWidgets():
                if isValid(window) and window.isVisible() and user.GetAncestor(int(window.winId()),2)==native:
                    return help_target(window.childAt(window.mapFromGlobal(pos)))
        return None
    def inspect_cursor(self):
        if not isValid(self) or not self.isVisible() or not self.auto_help:return
        target=self.near_control(QCursor.pos());now=time.monotonic()
        if target is None and (QApplication.activeWindow() is not None or self.assistant.owner.isActiveWindow()):
            # 控件事件在透明窗口上比系统命中更可靠；仅接受仍处于鼠标下的本窗口控件。
            w=self.hover_widget
            try:
                if w is not None and w.underMouse() and w.isVisible():target=help_target(w)
            except RuntimeError:self.hover_widget=None
        if target is not None and not isValid(target):target=None
        if target is not None:
            sub_info=describe_control(target,QCursor.pos())
            if not sub_info:return
            if target.metaObject().className() in ('QTabBar','TabBar','QMenu','RoundMenu','MenuActionListWidget'):
                signature=(id(target),(sub_info or {}).get('name',''))
                if signature!=getattr(self,'_hover_subitem',None):self._hover_subitem=signature;self.hover_shown=None;self.hover_since=now
        if target is not self.hover_target:self.hover_target=target;self.hover_shown=None;self.hover_since=now;return
        if target is None:self.hint.hide();return
        if target is self.hover_shown or now-self.hover_since<.85:return
        if self.bubble.isAncestorOf(target) or target is self.bubble:return
        info=describe_control(target,QCursor.pos())
        if not info:return
        self.hover_shown=target;self.last_context_info={k:info[k] for k in ('name','description')};self.bubble.current_function=info['name']
        if not self.bubble.isVisible():self.hint.show_hint(info)
    def notify(self,text,error=False):
        self.state='需检查' if error else '已完成';self.last_action=time.monotonic()
        # 完成状态通过动画表达，功能气泡只在鼠标悬停时出现。
        self.update()
    def closeEvent(self,event):
        QApplication.instance().removeEventFilter(self);self.timer.stop();self.hover_timer.stop();self.bubble.shutdown();self.bubble.close();self.hint.close();super().closeEvent(event)
