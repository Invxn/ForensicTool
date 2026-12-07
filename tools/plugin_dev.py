"""清单/语法检查与ZIP打包；不导入或执行待检查插件。"""
import argparse,hashlib,json,sys,zipfile
from pathlib import Path
BASE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(BASE/'backend'))
from plugin_host import PluginHost

def validate(root):
    root=Path(root).resolve()
    manifest=PluginHost.manifest(None,root/'manifest.json')
    if root.name!=manifest['id']:raise ValueError('插件目录名必须与ID一致')
    compile((root/'plugin.py').read_text(encoding='utf-8'),str(root/'plugin.py'),'exec')
    return root,manifest

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['check','pack']);parser.add_argument('directory');parser.add_argument('output',nargs='?');args=parser.parse_args()
    root,m=validate(args.directory)
    if args.action=='check':print(json.dumps({'valid':True,'id':m['id'],'entry_executed':False}))
    else:
        if not args.output:parser.error('pack requires output ZIP path')
        out=Path(args.output).resolve()
        if out.is_relative_to(root):raise ValueError('输出ZIP必须在插件目录外')
        files=[p for p in root.rglob('*') if p.is_file() and not {'__pycache__','.git','.venv'}.intersection(p.relative_to(root).parts) and p.suffix not in ('.pyc','.zip')]
        if len(files)>200 or sum(p.stat().st_size for p in files)>10*1024*1024:raise ValueError('插件包超过大小限制')
        if any(p.is_symlink() or not p.resolve().is_relative_to(root) for p in files):raise ValueError('不打包目录外文件或符号链接')
        with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
            for p in files:z.write(p,p.relative_to(root).as_posix())
        print(json.dumps({'file':str(out),'sha256':hashlib.sha256(out.read_bytes()).hexdigest(),'files':len(files)},ensure_ascii=False))
