"""构建自带运行环境的Windows桌面分发；发布物不携带开发者案件、令牌或私钥。"""
import hashlib,json,os,shutil,subprocess,sys,time
from pathlib import Path
BASE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE/'backend'))
from version import APP_VERSION
WS=BASE;OUT=WS/'dist';BUILD=WS/'build/windows'
PAYLOAD=BUILD/f'ForensicTool-{APP_VERSION}-Clean-win64';PUBLIC_PAYLOAD=OUT/PAYLOAD.name
APP=PAYLOAD/'app';RUNTIME=PAYLOAD/'runtime'
MODULES=('plugin_records_ui.py','browser_records_ui.py','workflow_ui.py','ai_flow_ui.py','compact_helper_ui.py','ai_workspace_ui.py','dafeiyu_frames.py','desktop_launch.py','desktop_tray.py','desktop.py','file_preview.py','launch.py','package_selftest.py','plugin_result_view.py','software_assistant_ui.py','startup_splash.py','ui_design.py','ui_help.py','whale_companion.py','word_preview.py')
BUILTINS=('ai_assistant','browser_traces','git_snapshot','media_deepfake','media_transcribe','report_redact')

def copytree(source,target,extra=()):
    basic=shutil.ignore_patterns('__pycache__','.git','.runtime','.cache','node_modules','*.pyc','*.pyo','direct_url.json',*extra)
    def ignore(path,names):
        excluded=set(basic(path,names))
        if Path(path).name in ('torch','PySide6'):excluded.add('include')
        return excluded
    shutil.copytree(source,target,dirs_exist_ok=True,ignore=ignore)

def build():
    started=time.monotonic();OUT.mkdir(exist_ok=True)
    if PAYLOAD.exists() or PUBLIC_PAYLOAD.exists():raise RuntimeError('必须使用全新发布目录，禁止合并旧版本缓存或配置')
    APP.mkdir(parents=True);RUNTIME.mkdir()
    # 启动器只指向随软件部署的CPython，不读取开发环境的pyvenv.cfg。
    pybase=Path(sys.base_prefix)
    for name in ('python.exe','pythonw.exe','python3.dll','python312.dll','vcruntime140.dll','vcruntime140_1.dll','LICENSE.txt'):
        shutil.copy2(pybase/name,RUNTIME/name)
    copytree(pybase/'DLLs',RUNTIME/'DLLs')
    copytree(pybase/'Lib',RUNTIME/'Lib',('site-packages','test','tests','idlelib','tkinter','turtledemo','ensurepip'))
    site_packages=Path(os.environ.get('FORENSIC_BUILD_SITE_PACKAGES',str(BASE/'.venv/Lib/site-packages')))
    for name in ('PySide6','pypdf','torch','faster_whisper'):
        if not (site_packages/name).is_dir():raise RuntimeError('构建依赖缺失：'+name)
    copytree(site_packages,RUNTIME/'Lib/site-packages',('pip','pip-*.dist-info','Scripts'))
    (RUNTIME/'python312._pth').write_text('.\nDLLs\nLib\nLib/site-packages\n../app\n../app/backend\nimport site\n',encoding='utf8')
    shutil.copy2(BASE/'packaging/sitecustomize.py',RUNTIME/'Lib/sitecustomize.py')
    print('runtime copied',flush=True)
    for name in MODULES:shutil.copy2(BASE/name,APP/name)
    (APP/'backend').mkdir()
    for file in (BASE/'backend').glob('*.py'):shutil.copy2(file,APP/'backend'/file.name)
    (APP/'plugins').mkdir()
    for name in BUILTINS:
        dest=APP/'plugins'/name;dest.mkdir()
        for file in (BASE/'plugins'/name).iterdir():
            if file.is_file() and (file.suffix in ('.py','.json','.md') or file.name=='LICENSE'):shutil.copy2(file,dest/file.name)
    for name in ('assets','models','vendor'):
        copytree(BASE/name,APP/name)
    (APP/'docs').mkdir(exist_ok=True);copytree(BASE/'docs/software_knowledge',APP/'docs/software_knowledge')
    shutil.copy2(BASE/'docs/插件开发规范.md',APP/'docs/插件开发规范.md')
    (APP/'frontend').mkdir(exist_ok=True)
    (APP/'frontend/index.html').write_text('<!doctype html><meta charset="utf-8"><title>证迹 ForensicTool</title><h1>证迹本机服务</h1><p>请通过证迹.exe使用桌面界面。</p>',encoding='utf8')
    copytree(BASE/'tools/engine',APP/'tools/engine')
    for file in BASE.glob('requirements*.txt'):shutil.copy2(file,APP/file.name)
    shutil.copy2(BASE/'packaging/PUBLIC_README.md',APP/'README.md')
    # 随包带上Git本地提交及SSH签名组件，用户不必另装Git。
    git=BASE/'vendor/git'
    if not (git/'mingw64/bin/git.exe').is_file():git=Path(shutil.which('git') or '').resolve().parents[1]
    if not (git/'mingw64/bin/git.exe').is_file():raise RuntimeError('未找到可部署Git for Windows')
    target=APP/'vendor/git';target.mkdir(exist_ok=True)
    for sub,exe in [('mingw64/bin','git.exe'),('usr/bin','ssh-keygen.exe')]:
        dest=target/sub;dest.mkdir(parents=True,exist_ok=True)
        for file in (git/sub).glob('*.dll'):shutil.copy2(file,dest/file.name)
        shutil.copy2(git/sub/exe,dest/exe)
    copytree(git/'mingw64/share/git-core/templates',target/'mingw64/share/git-core/templates')
    shutil.copy2(git/'LICENSE.txt',target/'LICENSE.txt')
    (target/'mingw64/libexec/git-core').mkdir(parents=True,exist_ok=True)
    print('application, models and Git copied',flush=True)
    # 由既有矢量Logo生成Windows多尺寸图标。
    os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
    from PySide6.QtWidgets import QApplication
    from PySide6.QtSvg import QSvgRenderer
    from PySide6.QtGui import QImage,QPainter
    from PySide6.QtCore import Qt
    from PIL import Image
    app=QApplication.instance() or QApplication([])
    image=QImage(256,256,QImage.Format.Format_ARGB32);image.fill(Qt.GlobalColor.transparent)
    p=QPainter(image);QSvgRenderer(str(BASE/'assets/app.svg')).render(p);p.end()
    image.save(str(BASE/'assets/app.png'))
    Image.open(BASE/'assets/app.png').save(BASE/'assets/app.ico',format='ICO',sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])
    for name in ('app.png','app.ico'):shutil.copy2(BASE/'assets'/name,APP/'assets'/name)
    csc=Path(os.environ.get('SystemRoot','C:/Windows'))/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    cmd=[str(csc),'/nologo','/target:winexe','/platform:x64','/optimize+',f'/win32icon:{APP / "assets/app.ico"}',f'/win32manifest:{BASE / "packaging/app.manifest"}',f'/out:{PAYLOAD / "证迹.exe"}','/reference:System.Windows.Forms.dll','/reference:System.Web.Extensions.dll',str(BASE/'packaging/Launcher.cs')]
    subprocess.run(cmd,check=True)
    # 发布目录严格不包含运行配置。后续安装只部署文件，不删除用户数据。
    if (APP/'data').exists():raise RuntimeError('发布目录不得含运行数据')
    forbidden={'users.json','ai_workbench.json','plugins.json','application_ed25519','allowed_signers','signing'}
    bad=[str(p.relative_to(PAYLOAD)) for p in APP.rglob('*') if p.name in forbidden]
    if bad:raise RuntimeError('发布目录存在账户或密钥数据：'+str(bad))
    (PAYLOAD/'使用说明.txt').write_text('双击“证迹.exe”启动。不要单独移动EXE，请保留app和runtime目录。\n右下角托盘可恢复窗口或退出，关闭窗口保留后台任务。\n安装版会自动创建桌面快捷方式及开始菜单入口。\n默认数据目录：%LOCALAPPDATA%\\ForensicTool\\data；卸载保留数据。\n',encoding='utf8')
    exe=PAYLOAD/'证迹.exe'
    manifest=dict(version=APP_VERSION,architecture='x64',python=sys.version.split()[0],files=sum(1 for p in PAYLOAD.rglob('*') if p.is_file()),bytes=sum(p.stat().st_size for p in PAYLOAD.rglob('*') if p.is_file()),launcher_sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),data_included=False,seconds=round(time.monotonic()-started,2))
    from audit_release_privacy import audit
    privacy=audit(PAYLOAD)
    qa=WS/'qa_release_privacy';qa.mkdir(exist_ok=True)
    (qa/'clean-payload-audit.json').write_text(json.dumps(privacy,ensure_ascii=False,indent=2),encoding='utf8')
    if not privacy['passed']:raise RuntimeError('隐私审计未通过，停止制作安装包；详见本机审计记录')
    manifest['privacy']=dict(passed=True,credential_matches=0,personal_identifier_matches=0,personal_path_matches=0,cache_files=0)
    (BUILD/f'ForensicTool-{APP_VERSION}-Clean-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(manifest),flush=True)
    compiler=Path(os.environ.get('FORENSIC_ISCC') or shutil.which('ISCC.exe') or BASE/'build_tools/InnoSetup7/ISCC.exe')
    result=subprocess.run([str(compiler),f'/DPayload={PAYLOAD}',f'/DOutput={BUILD}',str(BASE/'packaging/ForensicTool.iss')],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf8',errors='replace')
    (qa/'clean-installer-build.log').write_text(result.stdout,encoding='utf8')
    if result.returncode:raise RuntimeError(result.stdout[-2500:])
    installer=BUILD/f'ForensicTool-{APP_VERSION}-Clean-Setup-x64.exe'
    executable_privacy=audit(installer)
    (qa/'clean-installer-audit.json').write_text(json.dumps(executable_privacy,ensure_ascii=False,indent=2),encoding='utf8')
    if not executable_privacy['passed']:raise RuntimeError('安装程序本身的隐私扫描未通过，不应对外分发')
    manifest['installer']=dict(file=installer.name,bytes=installer.stat().st_size,sha256=hashlib.file_digest(installer.open('rb'),'sha256').hexdigest())
    # 审计通过后才原子发布，公共交付目录中不出现半成品或失败构建。
    if not PAYLOAD.resolve().is_relative_to(BUILD.resolve()) or not PUBLIC_PAYLOAD.resolve().is_relative_to(OUT.resolve()):raise RuntimeError('发布路径越界')
    PAYLOAD.rename(PUBLIC_PAYLOAD);os.replace(installer,OUT/installer.name)
    (OUT/f'ForensicTool-{APP_VERSION}-Clean-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(manifest),flush=True)

if __name__=='__main__':build()
