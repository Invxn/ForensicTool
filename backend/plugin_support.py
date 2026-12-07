"""插件共用的完整候选扫描与批次取证；不绕过案件授权或镜像完整性验证。"""
import json
import importlib.util,shutil,os
from collections import Counter
from pathlib import Path

def scan_candidates(context,suffixes,names=(),kind=None):
    from task_feedback import report
    from legacy_core import check_cancelled
    service=context.service;service.access(context.case_id,context.actor)
    matched=[];extensions=Counter();normal=0;scanned=0
    # 使用单次数据库快照遍历全部索引，避免第一页200项截断，也不构造完整文件清单。
    with service.db() as db:
        total=db.execute('SELECT count(*) FROM files WHERE case_id=?',(context.case_id,)).fetchone()[0]
        for raw in db.execute('SELECT body FROM files WHERE case_id=? ORDER BY path',(context.case_id,)):
            check_cancelled();row=json.loads(raw[0]);scanned+=1
            if row.get('mode','').startswith('r/'):
                normal+=1;path=Path(row['path']);suffix=path.suffix.lower();extensions[suffix or '无后缀']+=1
                if suffix in suffixes or any(n in path.name.lower() for n in names):
                    item=dict(inode=str(row['inode']),path=row['path'],size=row['size'])
                    if kind:item['kind']=kind(suffix)
                    matched.append(item)
            if scanned==1 or scanned%200==0:report('扫描插件候选文件',scanned,total or 1,'files')
    indexed=bool(service.index_stats(context.case_id,context.actor)) or (service.case(context.case_id,context.actor).path/'files.json').exists()
    status='ready' if matched else 'not_indexed' if not indexed else 'empty_index' if not total else 'no_match'
    reasons={'ready':'已完成当前案件全部索引扫描。','not_indexed':'当前案件尚未建立索引：先加载镜像，再点击“校验并建立索引”。',
             'empty_index':'文件索引为空，请核对分区起始扇区、文件系统及镜像是否包含文件。',
             'no_match':'索引已扫描完整，但没有匹配的普通文件；这不代表缺少引擎，也不代表没有可疑内容。'}
    report('候选扫描完成',scanned,total or 1,'files')
    return dict(items=matched,count=len(matched),status=status,reason=reasons[status],scanned=scanned,regular_files=normal,
                extensions=dict(extensions.most_common(10)),supported_suffixes=sorted(suffixes),
                note='扫描完整索引，仅按后缀/名称选择候选；不包含删除文件恢复、压缩包内文件或伪装后缀的内容识别。本次未重算镜像摘要。')

def batch_copies(context,rows):
    """一批次前后各完整验证一次；不能用“只验证一次”牺牲取证完整性。"""
    if not rows:return {}
    inodes=list(dict.fromkeys(str(r['inode']) for r in rows))
    exported=context.service.operate(context.case_id,context.actor,'export_batch',inodes=inodes,paths={str(r['inode']):r['path'] for r in rows})['result']['exports']
    return {str(r['inode']):Path(r['copy']) for r in exported}

def engine_status(context,pid):
    base=Path(__file__).resolve().parents[1];settings=context.settings
    installed=lambda name:importlib.util.find_spec(name) is not None
    if pid=='media_transcribe':
        cmd=str(settings.get('ocr_cmd','tesseract'));tesseract=Path(cmd).is_file() or bool(shutil.which(cmd))
        asr=str(settings.get('asr_cmd','')).strip()
        items=[dict(name='图片OCR',ready=tesseract or installed('rapidocr_onnxruntime'),detail='优先已配置Tesseract，缺省使用随包模型RapidOCR；均在本机识别。'),
               dict(name='录音语音转写',ready=bool((asr and (Path(asr).is_file() or shutil.which(asr)) and local_asr_model(settings.get('asr_model','base'))) or (installed('faster_whisper') and (base/'models/faster-whisper-tiny/model.bin').is_file())),detail='默认使用随包Whisper tiny / CPU int8，或显式配置外部Whisper；运行时不自动下载模型。')]
    else:
        model=str(settings.get('model','rawnet_lite'));weights=base/'models/rawnetlite/weights'/(model+'.pt')
        custom=str(settings.get('detector_cmd','')).strip()
        ready=bool(Path(custom).is_file()) if custom else installed('torch') and weights.is_file()
        items=[dict(name='音频鉴伪',ready=ready,detail='当前模型：'+model+'；常见格式由本地FFmpeg解码，结果需人工复核。'),
               dict(name='视频鉴伪',ready=False,detail='尚无内置视频模型；可列出视频和导入外部结论，不能据此宣称已鉴伪。')]
    return dict(items=items,note='就绪仅检查依赖和模型文件是否存在，最终能否处理以实际测试为准；不修改插件配置。')

def local_asr_model(model):
    path=Path(str(model)).expanduser()
    if path.is_file():return str(path.resolve())
    if path.name!=str(model):return ''
    cache=Path(os.environ.get('XDG_CACHE_HOME',str(Path.home()/'.cache')))/'whisper'/(str(model)+'.pt')
    return str(cache) if cache.is_file() else ''
