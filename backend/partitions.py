"""统一解析MBR/GPT分区输出；主分区推荐不是完整性结论。"""
import re
from pathlib import Path

def parse_partitions(text,size):
    rows=[]
    for line in text.splitlines():
        f=line.split()
        if len(f)<6 or not re.fullmatch(r'\d+:',f[0]):continue
        if not re.fullmatch(r'\d+(?::\d+)?',f[1]) or not all(v.isdigit() for v in f[2:5]):continue
        start,end,length=map(int,f[2:5])
        if length<1 or end<start or end-start+1!=length or (start+length)*512>size:continue
        description=' '.join(f[5:]);system=any(s in description.casefold() for s in ('efi system','reserved','recovery'))
        rows.append(dict(slot=f[1],offset=start,sectors=length,bytes=length*512,description=description,system_partition=system))
    return rows

def probe(image,tsk):
    """只读预检；调用者必须在正式登记时另行完整计算摘要。"""
    image=Path(image).resolve()
    if str(image).startswith('\\\\') or not image.is_file():raise ValueError('请选择本机存在的镜像文件')
    try:text=tsk.run('mmls',['-i','raw',image])
    except RuntimeError:text=''
    rows=parse_partitions(text,image.stat().st_size)
    if not rows:rows=[dict(slot='裸文件系统',offset=0,sectors=image.stat().st_size//512,bytes=image.stat().st_size,description='裸文件系统或无可用分区表',system_partition=False)]
    for row in rows:
        try:
            fs=tsk.run('fsstat',['-i','raw','-o',row['offset'],image]);m=re.search(r'File System Type:\s*([^\r\n]+)',fs)
            row.update(readable=True,filesystem=m.group(1).strip() if m else '已识别',fsstat=fs,status='可读取')
        except RuntimeError as error:
            reason=str(error);encrypted='bitlocker' in reason.casefold() or 'password required' in reason.casefold()
            row.update(readable=False,encrypted=encrypted,status='BitLocker加密，尚未解锁' if encrypted else '未识别或不可读取',error=reason[:500])
    readable=[r for r in rows if r['readable']]
    main=[r for r in readable if not r['system_partition']]
    recommended=max(main or readable,key=lambda r:r['bytes']) if readable else None
    return dict(items=rows,recommended_offset=recommended['offset'] if recommended else None,partitions=text,
                note='分区预检未计算镜像完整摘要；正式加载仍执行完整校验。')
