"""源代码首次安装检查；不创建案件、不读取凭据、不调用模型。"""
import argparse,importlib,json,os,struct,subprocess,sys,hashlib
from pathlib import Path

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--full',action='store_true');parser.add_argument('--output',type=Path);args=parser.parse_args();root=Path(__file__).resolve().parents[1];rows=[]
    def add(name,ok,detail=''):rows.append(dict(name=name,ok=bool(ok),detail=detail))
    add('Python 3.12 x64',sys.version_info[:2]==(3,12) and struct.calcsize('P')==8,sys.version.split()[0])
    modules=['PySide6.QtWidgets','PySide6.QtMultimediaWidgets','qfluentwidgets','fastapi','mcp','cryptography','jsonschema','rapidocr_onnxruntime','pypdf']
    if args.full:modules+=['torch','faster_whisper','ctranslate2','av']
    for name in modules:
        try:importlib.import_module(name);add(name,True)
        except Exception as exc:add(name,False,type(exc).__name__+': '+str(exc)[:180])
    for folder,name,params in [('vendor/sleuthkit-4.15.0-win32/bin','fls.exe',['-V']),('vendor/qemu-img','qemu-img.exe',['--version']),('vendor/git/mingw64/bin','git.exe',['--version'])]:
        path=root/folder/name
        try:
            r=subprocess.run([str(path),*params],capture_output=True,timeout=20,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0));add(name,r.returncode==0,r.stdout.decode('utf8',errors='replace').splitlines()[0] if r.stdout else str(r.returncode))
        except Exception as exc:add(name,False,type(exc).__name__+': '+str(exc)[:150])
    for path in ['vendor/git/usr/bin/ssh-keygen.exe','assets','docs/software_knowledge','plugins/ai_assistant/manifest.json']:add(path,(root/path).exists())
    if args.full:
        add('RawNetLite权重',(root/'models/rawnetlite/weights/rawnet_lite.pt').is_file())
        model=root/'models/faster-whisper-tiny/model.bin';expected=json.loads((model.parent/'source.json').read_text(encoding='utf8'));entry=next(x for x in expected['files'] if x['file']=='model.bin')
        with model.open('rb') if model.is_file() else open(os.devnull,'rb') as f:sha=hashlib.file_digest(f,'sha256').hexdigest()
        add('Whisper tiny权重',model.is_file() and sha==entry['sha256'])
    result=dict(passed=all(r['ok'] for r in rows),python=sys.executable,full_media=args.full,checks=rows)
    if args.output:args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(dict(passed=result['passed'],checks=len(rows),failed=[r for r in rows if not r['ok']]),ensure_ascii=True));return 0 if result['passed'] else 1

if __name__=='__main__':raise SystemExit(main())
