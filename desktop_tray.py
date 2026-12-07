"""同进程Windows托盘：关闭窗口保留任务，显式退出才释放本机引擎。"""
from PySide6.QtWidgets import QSystemTrayIcon,QMenu,QApplication,QMessageBox
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
from backend.version import APP_VERSION

def install_tray(window,data):
    if not QSystemTrayIcon.isSystemTrayAvailable():return None
    tray=QSystemTrayIcon(window.windowIcon(),window)
    tray.setToolTip('证迹 ForensicTool '+APP_VERSION)
    menu=QMenu(window);menu.setStyleSheet('QMenu{background:white;color:#17334a;padding:6px;border:1px solid #cbd9e5;}QMenu::item{padding:9px 24px;}QMenu::item:selected{background:#e3f2fa;color:#125c82;}')
    def restore():
        if not window.startup_complete:return
        geometry=window.geometry();maximized=window.isMaximized()
        if window.isMinimized():window.showNormal()
        else:window.show()
        if not maximized:window.setGeometry(geometry)
        window.raise_();window.activateWindow()
    def quit_app():
        if window.busy or window.software_assistant.running:
            restore();QMessageBox.information(window,'任务仍在运行','请等待当前操作完成，或先取消任务后再退出。');return
        window._explicit_quit=True;window.close()
    menu.addAction('打开主界面',restore)
    menu.addAction('软件助手',window.software_assistant.open_float)
    pet=menu.addAction('悬浮精灵');pet.setCheckable(True);pet.setChecked(window.software_assistant.pet_enabled);pet.toggled.connect(window.software_assistant.set_pet_enabled);window.software_assistant.pet_enabled_changed.connect(pet.setChecked)
    menu.addSeparator()
    menu.addAction('打开数据目录',lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(data))))
    menu.addSeparator();menu.addAction('退出证迹',quit_app)
    tray.setContextMenu(menu)
    tray.activated.connect(lambda reason:restore() if reason in (QSystemTrayIcon.ActivationReason.Trigger,QSystemTrayIcon.ActivationReason.DoubleClick) else None)
    window.desktop_tray=tray;window.tray_restore=restore;window.tray_quit=quit_app
    QApplication.instance().setQuitOnLastWindowClosed(False);tray.show()
    return tray
