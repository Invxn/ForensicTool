"""验证"关闭窗口自动释放端口"逻辑：只终止本窗口启动的服务，不碰外部服务。

方法：起一个真实 uvicorn 服务在 18765 端口（模拟"本窗口启动的服务"），
把 desktop.URL 指向它、ENGINE_PROCESS 设为该进程，调用 shutdown_engine，
确认进程退出、端口释放；再验证"外部服务"（ENGINE_PROCESS=None）不被误杀。
"""
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
import desktop

PORT = 18765
URL = 'http://127.0.0.1:%d' % PORT


def healthy():
    try:
        with urllib.request.urlopen(URL + '/health', timeout=1) as r:
            return r.status == 200
    except Exception:
        return False


def start_service():
    log = open(BASE / 'data' / 'port_release_test.log', 'a', encoding='utf-8')
    return subprocess.Popen([sys.executable, '-m', 'uvicorn', 'api:app', '--app-dir', 'backend',
                             '--host', '127.0.0.1', '--port', str(PORT)],
                            cwd=str(BASE), stdout=log, stderr=log,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def main():
    # 让 desktop 模块指向测试端口
    desktop.URL = URL
    # 场景一：本窗口启动的服务，关窗应释放
    proc = start_service()
    desktop.ENGINE_PROCESS = proc
    for _ in range(40):
        if healthy():
            break
        time.sleep(0.25)
    assert healthy(), '测试服务未起来'
    print('场景一：服务已启动，端口 %d 占用' % PORT)
    desktop.shutdown_engine()
    assert proc.poll() is not None, '服务进程未退出'
    assert not healthy(), '端口未释放'
    print('场景一 PASS：shutdown_engine 后进程退出、端口释放')

    # 场景二：外部服务（非本窗口启动），ENGINE_PROCESS=None，不应被误杀
    external = start_service()
    desktop.ENGINE_PROCESS = None
    for _ in range(40):
        if healthy():
            break
        time.sleep(0.25)
    assert healthy(), '外部测试服务未起来'
    desktop.shutdown_engine()
    assert external.poll() is None, '外部服务被误杀'
    assert healthy(), '外部服务端口被误关'
    print('场景二 PASS：外部服务未被终止')
    external.terminate()
    try:
        external.wait(timeout=5)
    except subprocess.TimeoutExpired:
        external.kill()
    print('ALL PASS')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
