"""无控制台桌面启动器。启动失败写日志并弹出明确提示，不静默退出。"""
import sys,traceback,ctypes,os
from pathlib import Path
BASE=Path(__file__).resolve().parent
logdir=Path(os.environ.get('FORENSIC_DATA_DIR',str(BASE/'data'))).resolve();logdir.mkdir(parents=True,exist_ok=True)
with (logdir/'desktop-startup.log').open('a',encoding='utf-8') as log:
    sys.stdout=log;sys.stderr=log
    try:
        if '--package-self-test' in sys.argv:
            from package_selftest import main
        else:
            from desktop import main
        result=main()
    except Exception as error:
        traceback.print_exc();log.flush()
        ctypes.windll.user32.MessageBoxW(0,f'独立桌面版启动失败：{error}\n详情：{logdir / "desktop-startup.log"}','证迹启动提示',0x10)
        result=1
sys.exit(result)
