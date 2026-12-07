"""多格式证据接入：原件只读，派生RAW单独登记，不将容器哈希冒充扇区数据哈希。"""
import json,os,re,shutil,subprocess,tempfile,time,uuid
from pathlib import Path

FORMATS={'.dd':'raw','.raw':'raw','.img':'raw','.bin':'raw','.iso':'iso','.e01':'ewf','.aff':'aff','.vhd':'vpc','.vhdx':'vhdx','.vmdk':'vmdk','.vdi':'vdi'}
FILTER='磁盘镜像 (*.dd *.raw *.img *.bin *.001 *.aa *.e01 *.E01 *.aff *.vhd *.vhdx *.vmdk *.vdi *.iso)'

def qemu():
    base=Path(__file__).resolve().parents[1]
    for candidate in [os.environ.get('FORENSIC_QEMU_IMG',''),str(base/'vendor/qemu-img/qemu-img.exe'),shutil.which('qemu-img') or '']:
        if candidate and Path(candidate).is_file():return str(Path(candidate).resolve())
    raise ValueError('未找到qemu-img，请安装随软件提供的镜像适配组件')

def execute(command,output=None,timeout=3600):
    from legacy_core import check_cancelled
    from task_feedback import report
    with tempfile.TemporaryDirectory() as logdir,open(Path(logdir)/'errors','w+b') as errors,open(Path(logdir)/'stdout','w+b') as capture:
        process=subprocess.Popen(list(map(str,command)),stdout=output if output is not None else capture,stderr=errors,shell=False,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        deadline=time.monotonic()+timeout
        last=None
        try:
            # 仅info/version输出到PIPE且体积有界；转换直接写文件，不会堵塞stdout。
            while process.poll() is None:
                check_cancelled()
                if time.monotonic()>deadline:raise TimeoutError('镜像解析/转换超时')
                if 'convert' in command and output is None:
                    with open(Path(logdir)/'stdout','rb') as reader:
                        reader.seek(max(0,os.fstat(reader.fileno()).st_size-4096));tail=reader.read()
                    values=re.findall(rb'(\d+(?:\.\d+)?)/100%',tail)
                    if values:
                        value=float(values[-1])
                        if value!=last:report('转换镜像为解析工作副本',value,100,'percent');last=value
                time.sleep(.05)
            capture.seek(0);data=capture.read(1024*1024) if output is None else b''
            errors.seek(0)
            if process.returncode:raise ValueError('镜像适配失败：'+errors.read(3000).decode('utf-8',errors='replace'))
            return data
        finally:
            if process.poll() is None:process.kill();process.wait()

def family(image):
    ext=image.suffix.lower()
    if ext=='.001':
        parts=sorted(image.parent.glob(image.stem+'.[0-9][0-9][0-9]'))
        if [int(p.suffix[1:]) for p in parts]!=list(range(1,len(parts)+1)):raise ValueError('RAW分段不连续，请从.001选择完整分段')
        return 'split_raw',parts
    if ext=='.aa':
        parts=sorted(p for p in image.parent.glob(image.stem+'.??') if re.fullmatch(r'\.[a-z]{2}',p.suffix))
        if [p.suffix[1:] for p in parts]!=[chr(97+i//26)+chr(97+i%26) for i in range(len(parts))]:raise ValueError('RAW字母分段不连续')
        return 'split_raw',parts
    if ext=='.e01':
        parts=sorted((p for p in image.parent.glob(image.stem+'.*') if re.fullmatch(r'\.e(?:\d{2}|[a-z]{2})',p.suffix.lower())),key=lambda p:p.suffix.lower())
        numeric=[int(p.suffix[2:]) for p in parts if p.suffix[2:].isdigit()]
        if numeric!=list(range(1,len(numeric)+1)):raise ValueError('E01分段不连续')
        return 'ewf',parts
    if ext not in FORMATS:raise ValueError('不支持该镜像格式，请选择支持的容器或第一分段')
    return FORMATS[ext],[image]

def prepare(image,case_path,tsk):
    from legacy_core import sha256,check_cancelled,hash_phase
    fmt,parts=family(image)
    from task_feedback import report
    report('识别镜像格式',detail=fmt)
    if str(image).startswith('\\\\'):raise ValueError('请将镜像放在本机证据目录，不隐式读取网络路径')
    if fmt in ('vpc','vhdx','vmdk','vdi'):
        # 固定格式并拒绝外部父盘；不接受qemu协议URL或用户提供的命令参数。
        if fmt=='vmdk':
            # VMDK描述文件可引用多个extent；只允许同目录内的本地文件。
            with image.open('rb') as source:head=source.read(65536)
            if re.search(rb'parentFileNameHint\s*=\s*"[^"]+"',head):raise ValueError('VMDK快照依赖父盘，请提供独立完整镜像')
            if head.lstrip().startswith(b'# Disk DescriptorFile'):
                for name in re.findall(rb'^\s*(?:RW|RDONLY|NOACCESS)\s+\d+\s+\w+\s+"([^"]+)"',head,re.M):
                    path=(image.parent/name.decode('utf-8')).resolve()
                    if not path.is_relative_to(image.parent) or not path.is_file():raise ValueError('VMDK extent缺失或越出源目录')
                    if path not in parts:parts.append(path)
        info=json.loads(execute([qemu(),'info','--output=json','-f',fmt,str(image)]))
        if info.get('backing-filename'):raise ValueError('差分/快照镜像需要父盘，当前拒绝隐式读取；请提供独立完整镜像')
        required=info.get('virtual-size',0)
        if not isinstance(required,int) or required<=0:raise ValueError('虚拟磁盘逻辑大小无效')
        if required>shutil.disk_usage(case_path).free-64*1024*1024:raise ValueError('案件磁盘空间不足以创建RAW工作副本')
    # 全部分段/extent均须在案件库外，禁止引用案件输出或网络共享。
    originals=[]
    for p in parts:
        p=p.resolve()
        if p.is_relative_to(case_path.parent) or str(p).startswith('\\\\'):raise ValueError('证据分段必须位于案件库外的本机目录')
        before=p.stat()
        from verification_scope import protect,remember
        protect(p)  # 拒写句柄必须先于基准摘要建立；失败则维持原有全量复核。
        with hash_phase('固定镜像基准 SHA-256'):digest=sha256(p)
        remember(p,digest)
        if (before.st_size,before.st_mtime_ns)!=(p.stat().st_size,p.stat().st_mtime_ns):raise ValueError('固定摘要期间源镜像改变')
        originals.append({'path':str(p),'sha256':digest,'size':before.st_size})
    labels={'raw':'RAW','iso':'ISO','split_raw':'分段RAW','ewf':'E01/EWF','aff':'AFF','vpc':'VHD','vhdx':'VHDX','vmdk':'VMDK','vdi':'VDI'}
    result={'format':fmt,'format_label':labels[fmt],'sources':originals,'read_path':str(image),'read_format':'raw'}
    if fmt in ('raw','iso'):return result
    directory=case_path/'working';directory.mkdir(exist_ok=True)
    target=directory/('image_'+uuid.uuid4().hex[:8]+'.raw');temporary=target.with_suffix('.partial')
    try:
        with temporary.open('xb') as stream:
            if fmt=='split_raw':
                total=sum(p.stat().st_size for p in parts);done=0
                for part in parts:
                    with part.open('rb') as source:
                        for block in iter(lambda:source.read(1024*1024),b''):
                            check_cancelled();stream.write(block);done+=len(block);report('合并镜像分段',done,total,'bytes')
                method='RAW分段只读拼接'
            elif fmt=='ewf':
                report('解码E01镜像，请等待（原件保持只读）')
                execute([tsk.executable('img_cat'),'-i','ewf',*parts],stream);method='TSK img_cat -i ewf'
            elif fmt=='aff':
                report('解码AFF镜像，请等待本机读取器完成')
                affcat=shutil.which('affcat')
                if affcat:command=[affcat,str(image)]
                elif os.name=='nt':
                    linux='/mnt/'+image.drive[0].lower()+image.as_posix()[2:]
                    command=[str(Path(os.environ.get('SystemRoot','C:/Windows'))/'System32/wsl.exe'),'-d','Ubuntu','--','affcat',linux]
                else:raise ValueError('AFF需要AFFLIB affcat读取器')
                execute(command,stream);method='AFFLIB affcat（Windows默认使用本机WSL Ubuntu）'
            else:
                # qemu自行创建目标文件；先关闭占位流，输出仍固定在案件工作目录。
                stream.close();temporary.unlink()
                report('准备转换虚拟磁盘')
                execute([qemu(),'convert','-p','-f',fmt,'-O','raw',str(image),str(temporary)])
                method='qemu-img '+execute([qemu(),'--version']).decode('utf-8',errors='replace').splitlines()[0]
        if not temporary.is_file() or temporary.stat().st_size==0:raise ValueError('转换未生成有效扇区数据')
        for source in originals:
            if sha256(source['path'])!=source['sha256']:raise ValueError('转换期间原镜像改变，拒绝登记')
        temporary.replace(target)
        result.update(read_path=str(target),working={'path':str(target),'sha256':sha256(target),'size':target.stat().st_size},conversion=method)
        return result
    finally:
        if temporary.exists():temporary.unlink()

def checks(evidence):
    from verification_scope import inspect as inspect_digest
    sources=evidence.get('sources') or [{'path':evidence['path'],'sha256':evidence['sha256']}]
    rows=[dict(name='原镜像' if i==0 else '证据分段/extent',path=s['path'],**inspect_digest(s['path'],s['sha256'])) for i,s in enumerate(sources)]
    if evidence.get('format') in ('split_raw','ewf'):
        try:
            _,current=family(Path(evidence['path']))
            if {str(p.resolve()) for p in current}!={s['path'] for s in sources}:
                rows.append(dict(name='分段集合',path=evidence['path'],valid=False,status='segments_changed',reason='源目录分段集合与登记时不同'))
        except (ValueError,OSError) as error:
            rows.append(dict(name='分段集合',path=evidence['path'],valid=False,status='segments_changed',reason=str(error)))
    if evidence.get('working'):
        w=evidence['working'];rows.append(dict(name='解析工作副本',path=w['path'],**inspect_digest(w['path'],w['sha256'])))
    return rows

def read_path(evidence):return evidence.get('read_path',evidence['path'])
