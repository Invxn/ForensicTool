"""从已有QEMU安装复制qemu-img及其PE导入依赖，不复制虚拟机模拟器。"""
import struct,shutil,json
from pathlib import Path
BASE=Path(__file__).resolve().parents[1]
def imports(path):
    data=path.read_bytes();pe=struct.unpack_from('<I',data,60)[0];sections=struct.unpack_from('<H',data,pe+6)[0];opt=pe+24;size=struct.unpack_from('<H',data,pe+20)[0]
    directory=opt+(112 if struct.unpack_from('<H',data,opt)[0]==523 else 96)
    entries=[]
    for i in range(sections):
        at=opt+size+40*i;vs,rva,rawsize,raw=struct.unpack_from('<IIII',data,at+8);entries.append((rva,max(vs,rawsize),raw))
    def offset(rva):
        return next(raw+rva-base for base,length,raw in entries if base<=rva<base+length)
    rva=struct.unpack_from('<I',data,directory+8)[0]
    if not rva:return []
    at=offset(rva);names=[]
    while any(data[at:at+20]):
        name=offset(struct.unpack_from('<I',data,at+12)[0]);names.append(data[name:data.index(b'\0',name)].decode('ascii'));at+=20
    return names
if __name__=='__main__':
    import sys
    source=Path(sys.argv[1]);target=BASE/'vendor/qemu-img';target.mkdir(exist_ok=True)
    available={p.name.lower():p for p in source.glob('*') if p.is_file()};pending=['qemu-img.exe'];copied=[]
    while pending:
        name=pending.pop().lower()
        if name in copied or name not in available:continue
        file=available[name];shutil.copy2(file,target/file.name);copied.append(name)
        pending.extend(imports(file))
    for name in ['COPYING','README.rst','VERSION']:
        if (source/name).is_file():shutil.copy2(source/name,target/name)
    (target/'bundle.json').write_text(json.dumps({'source':'existing local QEMU installation','components':copied,'license':'GPLv2; see COPYING; binary redistribution source must remain available at https://gitlab.com/qemu-project/qemu'},indent=2),encoding='utf-8')
    print('Bundled',len(copied),'files;',sum(p.stat().st_size for p in target.iterdir() if p.is_file()),'bytes')
