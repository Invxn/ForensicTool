"""驱动自有 Qt 控件检查独立桌面界面，不启动浏览器。"""
import sys,time,json,faulthandler
faulthandler.dump_traceback_later(30,repeat=False)
from pathlib import Path
BASE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(BASE))
from PySide6.QtWidgets import QApplication,QMessageBox
from PySide6.QtTest import QTest
from PySide6.QtCore import QTimer
from qfluentwidgets import setTheme,Theme,setThemeColor
from desktop import ForensicWindow,configure_application
import socket,webbrowser,subprocess
original_connect=socket.socket.connect
def local_only(sock,address):
    if isinstance(address,tuple) and address[0] not in ('127.0.0.1','localhost','::1'):
        raise AssertionError('核心桌面流程不应连接外网')
    return original_connect(sock,address)
socket.socket.connect=local_only
def no_browser(*args,**kwargs):raise AssertionError('桌面流程不应启动浏览器')
webbrowser.open=no_browser
original_popen=subprocess.Popen
def no_network_services(command,*args,**kwargs):
    exe=str(command[0] if isinstance(command,(list,tuple)) else command).lower()
    if 'wsl' in exe or 'docker' in exe:raise AssertionError('离线桌面启动不应启动WSL或Docker')
    return original_popen(command,*args,**kwargs)
subprocess.Popen=no_network_services
app=QApplication([]);configure_application(app)
print('Creating native Fluent window...',flush=True)
window=ForensicWindow();errors=[]
print('Native widgets constructed.',flush=True)
def fail(message):window.finish('操作未完成：'+message);errors.append(message)
window.fail=fail
def dialogs():
    for w in QApplication.topLevelWidgets():
        if isinstance(w,QMessageBox):
            if w.windowTitle()=='操作未完成':errors.append(w.text())
            w.accept()
timer=QTimer();timer.timeout.connect(dialogs);timer.start(100)
def wait(condition,seconds=60):
    end=time.monotonic()+seconds
    while not condition():
        QTest.qWait(50)
        if errors:raise AssertionError(errors)
        if time.monotonic()>end:raise TimeoutError(window.status.text())
window.show();print('Window shown; initializing engine.',flush=True);wait(lambda:bool(window.cid) and bool(window.file_rows) and not window.busy)
scenario=json.loads((BASE/'docs/scenario-result.json').read_text(encoding='utf-8'))
window.case_combo.setCurrentIndex(window.case_combo.findData(scenario['cases'][0]['id']));wait(lambda:not window.busy)
assert window.files_table.columnCount()==6
assert len(window.plugin_rows)>=2
ai=next(r for r in window.plugin_rows if r['id']=='ai_assistant')
assert ai['enabled'] is False,'默认不启用AI或发送数据'
window.open_plugins();wait(lambda:not window.busy)
window.plugin_combo.setCurrentIndex(window.plugin_combo.findData('git_snapshot'))
window.run_plugin(next(a for a in window.current_plugin()['actions'] if a['id']=='create_snapshot'));wait(lambda:not window.busy)
assert '快照标识' in window.plugin_output.toPlainText()
window.run_plugin(next(a for a in window.current_plugin()['actions'] if a['id']=='verify_latest'));wait(lambda:not window.busy)
assert '签名核验：通过' in window.plugin_output.toPlainText()
QTest.qWait(250)
window.grab().save(str(BASE/'docs/native-plugin-git.png'))
window.plugin_combo.setCurrentIndex(window.plugin_combo.findData('ai_assistant'))
assert window.plugin_fields['api_key'].echoMode().name=='Password'
QTest.qWait(250)
window.grab().save(str(BASE/'docs/native-plugin-ai.png'))
window.switchTo(window.evidence_page)
assert '加载时固定 SHA-256' in window.hash_panel.toPlainText()
window.operation('verify');wait(lambda:not window.busy)
assert '加载时固定值' in window.hash_panel.toPlainText() and '本次计算值' in window.hash_panel.toPlainText()
window.grab().save(str(BASE/'docs/native-evidence.png'))
window.switchTo(window.related_page);window.related();wait(lambda:not window.busy)
assert window.related_table.rowCount()>=2
window.grab().save(str(BASE/'docs/native-related.png'))
window.operation('review');wait(lambda:not window.busy)
assert '通过' in window.review_summary.text()
assert 'SHA-256' in window.review_detail.toPlainText()
window.grab().save(str(BASE/'docs/native-review.png'))
window.operation('timeline');wait(lambda:not window.busy)
assert window.events_table.rowCount()>0
assert window.events_table.item(0,1).text() in ('修改时间','访问时间','元数据变化时间','创建时间')
window.operation('audit');wait(lambda:not window.busy)
assert window.events_table.columnCount()==5
window.operation('report');wait(lambda:not window.busy)
assert 'SHA-256' in window.report_view.toPlainText()
assert window.references.rowCount()>=2
window.grab().save(str(BASE/'docs/native-report.png'))
assert not errors,errors
assert not any(name.startswith('PySide6.QtWebEngine') for name in sys.modules)
window.close();app.processEvents()
from desktop import shutdown_engine
shutdown_engine()
(BASE/'docs/native-validation.json').write_text(json.dumps({'ui':'PySide6 FluentWindow','browser_opened':False,'client_external_connections_blocked':True,'docker_wsl_start_blocked':True,'checks':['native_window','plugin_discovery','ai_disabled_default','secret_password_field','git_plugin_snapshot_and_verify','case_files_MAC','sha256_pair','related_provenance','review_details','timeline_labels','audit','referenced_markdown'],'result':'passed'},ensure_ascii=False,indent=2),encoding='utf-8')
print('Native Fluent desktop: case files, related evidence, review, timeline, audit and report passed; no browser opened.')
faulthandler.cancel_dump_traceback_later()
