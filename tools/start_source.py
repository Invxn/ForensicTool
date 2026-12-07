"""源码启动入口：加载本包Git、选择空闲本机端口，使用自己的数据目录。"""
import os,socket,subprocess,sys
from pathlib import Path

def environment():
    root=Path(__file__).resolve().parents[1];env=dict(os.environ)
    paths=[root/'vendor/git/mingw64/bin',root/'vendor/git/usr/bin']
    env['PATH']=os.pathsep.join([str(p) for p in paths if p.is_dir()]+[env.get('PATH','')])
    env.setdefault('FORENSIC_DATA_DIR',str(root/'data'));env['PYTHONIOENCODING']='utf-8';env['PYTHONUTF8']='1';env['HF_HUB_OFFLINE']='1'
    if not env.get('FORENSIC_API_PORT'):
        for port in range(8765,8865):
            with socket.socket() as sock:
                try:sock.bind(('127.0.0.1',port))
                except OSError:continue
                env['FORENSIC_API_PORT']=str(port);break
        else:raise RuntimeError('没有可用的本机服务端口')
    return root,env

def main():
    root,env=environment();python=Path(sys.executable).with_name('pythonw.exe')
    if not python.is_file():raise RuntimeError('缺少Python桌面运行时，请先运行setup.ps1')
    subprocess.Popen([str(python),'-B',str(root/'desktop_launch.py')],cwd=root,env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))

if __name__=='__main__':main()
