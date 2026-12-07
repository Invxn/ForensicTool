"""安装版原生桌面验收，仅在显式--self-test及隔离数据目录下运行。"""
import json,sys,time,os,importlib,traceback
from pathlib import Path

def main():
    import desktop
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QTimer
    from desktop_tray import install_tray
    result={'version':desktop.APP_VERSION,'python':sys.executable,'sys_path':sys.path,'status':'running'}
    folder=desktop.DATA;folder.mkdir(parents=True,exist_ok=True)
    out=folder/'package-selftest.json';started=time.monotonic()
    app=QApplication([]);desktop.configure_application(app)
    w=desktop.ForensicWindow();w.startup_gate=True;install_tray(w,folder)
    def finish(ok,error=''):
        result.update(status='passed' if ok else 'failed',error=error,seconds=round(time.monotonic()-started,2))
        out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
        w._explicit_quit=True;w.busy=False;w.software_assistant.running=False;w.close();app.exit(0 if ok else 1)
    def ready():
        try:
            result['ready_seconds']=round(time.monotonic()-started,2)
            result['window_size']=[w.width(),w.height()]
            result['screen_size']=[app.primaryScreen().availableGeometry().width(),app.primaryScreen().availableGeometry().height()]
            assert w.width()>=min(1120,app.primaryScreen().availableGeometry().width()-48),'首次窗口宽度异常'
            result['imports']={name:str(importlib.import_module(name).__file__) for name in ('PySide6','fastapi','mcp','rapidocr_onnxruntime','faster_whisper','torch','cryptography')}
            result['icon_present']=not w.windowIcon().isNull()
            tray=getattr(w,'desktop_tray',None);result['tray_visible']=bool(tray and tray.isVisible())
            assert result['tray_visible'],'Windows托盘未就绪'
            w.show();app.processEvents();w.grab().save(str(folder/'package-main.png'))
            w.close();app.processEvents();assert not w.isVisible() and tray.isVisible(),'关窗未转入托盘'
            w.tray_restore();app.processEvents();assert w.isVisible(),'托盘未恢复主界面'
            assert w.width()==result['window_size'][0],'托盘恢复改变窗口尺寸'
            result['close_to_tray']=True;result['restore']=True
            result['plugin_names']=[r['id'] for r in w.api('plugins')]
            result['users_loaded']=bool(w.token and w.actor)
            assert result['users_loaded'],'身份初始化失败'
            finish(True)
        except Exception:finish(False,traceback.format_exc())
    w.startup_ready.connect(lambda:(w.showNormal(),QTimer.singleShot(500,ready)));w.startup_failed.connect(lambda message:finish(False,message))
    QTimer.singleShot(60000,lambda:finish(False,'初始化超时'))
    app.aboutToQuit.connect(desktop.shutdown_engine)
    return app.exec()
