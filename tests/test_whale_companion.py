"""原生透明拟人动画、气泡直聊和控件语义讲解；不访问模型和真实案件。"""
import os,sys,time,unittest
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
BASE=Path(__file__).resolve().parents[1];sys.path[:0]=[str(BASE),str(BASE/'backend')]
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from PySide6.QtCore import QPoint,Qt,QEvent
from desktop import ForensicWindow,configure_application
from whale_companion import WhaleFrames,describe_control,STATES

class WhaleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([]);configure_application(cls.app)
        cls.no_init=patch.object(ForensicWindow,'initialize',lambda self:None);cls.no_init.start()
        cls.w=ForensicWindow();cls.w.show();cls.a=cls.w.software_assistant;cls.pet=cls.a.pet
        cls.pet.show();cls.app.processEvents()
    @classmethod
    def tearDownClass(cls):
        cls.a.shutdown();cls.w.hide();cls.w.deleteLater();cls.no_init.stop()
    def test_all_animation_states_and_transparency(self):
        f=WhaleFrames()
        for state in STATES:
            self.assertGreaterEqual(f.source(state)[1],1)
            pix=f.frame(state,0);self.assertFalse(pix.isNull());self.assertEqual(pix.toImage().pixelColor(0,0).alpha(),0)
        self.assertNotEqual(f.frame('idle',0).toImage(),f.frame('idle',1).toImage())
    def test_idle_animation_advances_and_task_state_maps(self):
        self.a.running=False;self.pet.state='待命';self.pet.last_action=time.monotonic();self.pet.next_idle=time.monotonic()+40
        self.pet.animate();first=self.pet.tick;self.pet.animation_started-=2.5;self.pet.animate();self.assertGreater(self.pet.tick,first)
        self.a.running=True;self.pet.animate();self.assertEqual(self.pet.animation,'working');self.a.running=False
        self.pet.last_action=time.monotonic()-100;self.pet.animate();self.assertEqual(self.pet.animation,'sleeping')
    def test_dafeiyu_blink_and_sleep_hold_use_real_timing(self):
        f=WhaleFrames()
        self.assertNotEqual(f.frame_at('idle',.1).toImage(),f.frame_at('idle',2.45).toImage())
        self.assertEqual(f.frame_at('sleeping',4).toImage(),f.frame_at('sleeping',20).toImage())
        for state in STATES:
            clip,count,duration=f.source(state)
            self.assertEqual(count,len(clip['times']));self.assertGreater(duration,0)
    def test_compact_chat_is_separate_and_does_not_lock_workbench(self):
        b=self.pet.bubble
        self.assertLessEqual(b.width(),360);self.assertLessEqual(b.height(),380)
        self.assertLessEqual(self.pet.width(),120)
        self.assertIsNot(b,self.a);self.assertFalse(self.w.busy)
        b.entries=[dict(role='user',content='old')];b.scope=('other','old');b.render()
        self.assertFalse(b.entries);self.assertFalse(b.consent.isChecked())
    def test_button_help_and_near_cursor(self):
        buttons=self.w.findChildren(__import__('PySide6.QtWidgets',fromlist=['QAbstractButton']).QAbstractButton)
        button=next(b for b in buttons if b.isVisible() and 'SHA-256' in b.text())
        info=describe_control(button);self.assertIn('基准',info['description'])
        self.pet.bubble.hide();self.app.processEvents()
        pos=button.mapToGlobal(button.rect().center())
        # offscreen平台没有系统widgetAt，替换命中结果验证控件语义。
        with patch.object(QApplication,'widgetAt',return_value=button):self.assertIs(self.pet.near_control(pos),button)
        self.assertIsNone(self.pet.near_control(QPoint(-2000,-2000)))
    def test_transparent_window_hover_event_fallback(self):
        from PySide6.QtWidgets import QPushButton
        button=QPushButton('计算并验证 SHA-256',self.w);button.show()
        self.pet.bubble.hide();self.pet.auto_help=True
        self.pet.eventFilter(button,QEvent(QEvent.Type.Enter));self.assertIs(self.pet.hover_widget,button)
        self.pet.hover_target=button;self.pet.hover_since=time.monotonic()-2;self.pet.hover_shown=None
        with patch.object(self.pet,'near_control',return_value=None),patch.object(self.w,'isActiveWindow',return_value=True),patch.object(button,'underMouse',return_value=True):self.pet.inspect_cursor()
        self.assertTrue(self.pet.hint.isVisible());self.assertFalse(self.pet.bubble.isVisible());self.assertIn('SHA-256',self.pet.hint.title.text())
        self.pet.bubble.hide();button.hide();button.deleteLater()
    def test_notify_and_close_bubble_restore_auto_help(self):
        self.pet.bubble.hide();self.pet.hint.hide();self.pet.notify('已完成工具调用');self.assertFalse(self.pet.hint.isVisible());self.assertEqual(self.pet.state,'已完成')
        self.pet.bubble.show();self.pet.bubble.pinned=True;self.pet.bubble.hide();self.assertFalse(self.pet.bubble.pinned)
    def test_manual_chat_not_overwritten_by_auto_hint(self):
        b=self.pet.bubble;b.show_message('正在聊天');b.pinned=True;b.show_message('自动提示',automatic=True)
        self.assertEqual(b.text.toPlainText(),'正在聊天');b.hide()

    def test_destroyed_hover_target_is_ignored(self):
        from PySide6.QtWidgets import QPlainTextEdit
        import shiboken6
        edit=QPlainTextEdit(self.w);self.pet.hover_target=edit;self.pet.hover_widget=edit
        shiboken6.delete(edit)
        self.assertIsNone(describe_control(edit))
        self.assertFalse(self.pet.eventFilter(edit,QEvent(QEvent.Type.Enter)))
        with patch.object(self.pet,'near_control',return_value=edit):self.pet.inspect_cursor()
    def test_global_help_filter_does_not_reenter(self):
        from PySide6.QtWidgets import QPushButton
        button=QPushButton('生成时间线',self.w)
        def nested(*args):self.assertFalse(self.pet.eventFilter(button,QEvent(QEvent.Type.Show)))
        with patch('whale_companion.annotate_owner',side_effect=nested):self.assertFalse(self.pet.eventFilter(button,QEvent(QEvent.Type.Show)))
        button.deleteLater()

    def test_hint_grows_and_shrinks_with_text(self):
        self.pet.bubble.hide();h=self.pet.hint
        h.show_hint(dict(name='报告',description='生成报告'));small=h.size()
        h.show_hint(dict(name='长说明',description='先核对当前案件的镜像和校验结果，再按文件路径核查材料并保留来源，确认操作范围后导出报告'*5));large=h.size()
        self.assertLessEqual(len(h.text.text()),29);self.assertEqual(h.text.text().count('。'),1);self.assertFalse(h.title.isVisible());self.assertLessEqual(large.height(),small.height()+24)
        h.show_hint(dict(name='报告',description='生成报告'));self.assertEqual(h.size(),small)
        h.hide()
    def test_chat_and_hover_are_mutually_exclusive(self):
        self.pet.bubble.hide();self.pet.hint.show_hint(dict(name='报告',description='生成报告'))
        self.pet.open_chat();self.assertFalse(self.pet.hint.isVisible());self.assertTrue(self.pet.bubble.isVisible())
        self.pet.hint.show_hint(dict(name='时间线',description='查看时间线'));self.assertFalse(self.pet.hint.isVisible())
        self.assertFalse(self.pet.geometry().intersects(self.pet.bubble.geometry()));self.pet.bubble.hide()
    def test_chat_fits_answer_and_can_shrink(self):
        b=self.pet.bubble;b.sync_scope();b.entries=[dict(role='assistant',content='报告在左侧报告中心。')];b.render();small=b.height()
        b.entries=[dict(role='assistant',content='先选择案件，再选择镜像并加载，核对文件、时间和来源。'*30)];b.render();self.assertGreater(b.height(),small)
        b.entries=[dict(role='assistant',content='报告在左侧。')];b.render();self.assertLessEqual(b.height(),small)
        b.entries=[dict(role='assistant',content='打开报告中心[K1]。',references=[dict(title='报告中心',reference='K1')])];b.render()
        self.assertNotIn('[K1]',b.text.toPlainText());self.assertIn('依据：报告中心',b.text.toPlainText())
        b.entries=[];b.render()
    def test_native_tooltip_suppressed_when_pet_visible(self):
        from PySide6.QtWidgets import QPushButton
        b=QPushButton('生成时间线',self.w);self.pet.auto_help=True
        self.assertTrue(self.pet.eventFilter(b,QEvent(QEvent.Type.ToolTip)));b.deleteLater()

    def test_pet_switch_hides_both_windows_and_remembers_choice(self):
        from PySide6.QtCore import QSettings
        import tempfile
        old=self.pet.settings;enabled=self.a.pet_enabled
        with tempfile.TemporaryDirectory() as tmp:
            self.pet.settings=QSettings(str(Path(tmp)/'settings.ini'),QSettings.Format.IniFormat)
            try:
                self.a.set_pet_enabled(True);self.pet.open_chat();self.a.set_pet_enabled(False)
                self.assertFalse(self.pet.isVisible());self.assertFalse(self.pet.bubble.isVisible());self.assertFalse(self.pet.hint.isVisible());self.assertFalse(self.a.pet_switch.isChecked())
                self.a.show_pet_when_ready();self.assertFalse(self.pet.isVisible());self.assertFalse(self.pet.settings.value('enabled',True,type=bool))
                self.a.set_pet_enabled(True);self.assertTrue(self.pet.isVisible())
            finally:self.pet.settings=old;self.a.set_pet_enabled(enabled);self.pet.show()
    def test_assistant_mode_explanations_and_input_order(self):
        self.a.mode.setCurrentIndex(0);self.assertFalse(self.a.consent.isVisible());self.assertIn('不联网',self.a.mode_hint.text());self.assertEqual(self.a.send.text(),'查找帮助')
        self.a.mode.setCurrentIndex(2);self.assertEqual(self.a.send.text(),'执行取证任务');self.assertFalse(self.a.template.isHidden());self.a.mode.setCurrentIndex(0)

    def test_cloud_hint_has_transparent_corners_and_sits_at_sprite(self):
        self.pet.bubble.hide();self.pet.hint.show_hint(dict(name='生成时间线',description='显示文件时间'))
        image=self.pet.hint.grab().toImage();self.assertEqual(image.pixelColor(0,0).alpha(),0);self.assertEqual(image.pixelColor(image.width()-1,0).alpha(),0)
        box=self.pet._visible_sprite_rect;head_y=self.pet.y()+6+self.pet.width()*box.top()/256
        if self.pet.hint.tail_side=='bottom':self.assertLessEqual(abs(self.pet.hint.geometry().bottom()-head_y),4)
        self.pet.hint.hide()

if __name__=='__main__':unittest.main()
