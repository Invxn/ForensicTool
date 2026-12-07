"""OCR 与语音转写插件。模块导入不执行任何取证、外部命令或文件写入。

设计边界：
- 只处理宿主授权的当前案件；输入 inode 必须来自案件清单，路径不接受用户自由拼接。
- 需要文件内容时调用公开 Service.export 导出副本，走审计与完整性校验，不改原镜像。
- 本机 OCR/ASR 引擎缺失时如实返回 needs_engine，绝不伪造识别文字。
- 输出只写插件目录；识别文本片段带页码或时间戳，可登记为有来源线索。
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path

MEDIA_SUFFIX = {'.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff', '.gif',
                '.webp', '.wav', '.mp3', '.m4a', '.flac', '.ogg', '.aac'}
IMAGE_SUFFIX = {'.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff', '.gif', '.webp'}
PATTERNS = {
    'phone': re.compile(r'(?<!\d)1[3-9]\d{9}(?!\d)'),
    'email': re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}'),
    'domain': re.compile(r'(?i)(?:[a-z0-9-]+\.)+[a-z]{2,}'),
    'account': re.compile(r'(?:收款账号|账号|account)\s*[:：=]\s*([A-Za-z0-9_-]{4,64})', re.I),
}


def _output_root(context):
    with context.service.case_lock(context.case_id):
        case = context.service.case(context.case_id, context.actor)
        base = (case.path / 'plugin_outputs' / 'media_transcribe').resolve()
        base.mkdir(parents=True, exist_ok=True)
    return case, base


def _safe_file(base, name):
    target = (base / name).resolve()
    try:
        target.relative_to(base)
    except ValueError:
        raise ValueError('输出路径越界') from None
    if target == base:
        raise ValueError('输出路径越界')
    return target


def _load(base, name, default):
    path = _safe_file(base, name)
    if not path.exists():
        return default
    value = json.loads(path.read_text(encoding='utf-8'))
    return value if isinstance(value, list) else default


def _save(base, name, value):
    path = _safe_file(base, name)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    return str(path)


def _sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def _exec(argv, timeout):
    result = subprocess.run(argv, capture_output=True, text=True,
                            encoding='utf-8', errors='replace', timeout=timeout,shell=False,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),env={**os.environ,'PYTHONIOENCODING':'utf-8','PYTHONUTF8':'1'})
    if result.returncode:
        raise RuntimeError('本地引擎执行失败：' + result.stderr[:300])
    return result.stdout


def _resolve_engine(command, fallback):
    """解析引擎命令：仅当命令可定位到真实可执行文件时才返回，否则返回空串。

    配置里写了命令名（如 'tesseract'）不代表本机已安装，须实际探测，
    否则 subprocess 会抛 FileNotFoundError 打断整个转写动作。
    """
    raw = (command or '').strip() or fallback
    if not raw:
        return ''
    if os.path.isabs(raw):
        return raw if os.path.isfile(raw) else ''
    return shutil.which(raw) or ''


def _ocr(copy, lang, command, timeout):
    exe = _resolve_engine(command, 'tesseract')
    if not exe:
        import sys,importlib.util
        adapter=Path(__file__).resolve().parents[2]/'tools/engine/ocrdetect.py'
        if command not in ('','tesseract',None) or not adapter.is_file() or importlib.util.find_spec('rapidocr_onnxruntime') is None:
            return {'status': 'needs_engine', 'reason': '未找到已配置的Tesseract或本地RapidOCR引擎，未做OCR；请运行引擎自检。', 'segments': []}
        try:
            output=_exec([sys.executable,'-B',str(adapter),'--image',str(copy)],timeout)
            return json.loads(output.strip().splitlines()[-1])
        except (OSError,ValueError,IndexError,subprocess.TimeoutExpired,RuntimeError) as exc:
            return {'status':'error','reason':'本地OCR执行失败：'+str(exc)[:160],'segments':[]}
    try:
        out = _exec([exe, str(copy), 'stdout', '-l', lang], timeout)
    except (OSError, subprocess.TimeoutExpired, RuntimeError) as exc:
        return {'status': 'error', 'reason': 'OCR 引擎执行失败：%s' % str(exc)[:200], 'segments': []}
    pages = [p for p in out.split('\f') if p.strip()] or ['']
    segments = [{'locator': '第%d页' % (i + 1), 'text': page.strip()} for i, page in enumerate(pages) if page.strip()]
    if not segments:
        return {'status': 'empty', 'reason': 'OCR 未返回可识别文字', 'segments': []}
    return {'status': 'ok', 'engine': 'tesseract', 'segments': segments}


def _srt_time(value):
    match = re.match(r'(\d+):(\d+):(\d+)[,.](\d+)', value)
    if not match:
        return ''
    h, m, s, ms = match.groups()
    return '%s:%s:%s.%s' % (h.zfill(2), m.zfill(2), s.zfill(2), ms[:3])


def _parse_asr_text(raw_text, workdir):
    if not raw_text.strip():
        return []
    segments = []
    for block in re.split(r'\n\s*\n', raw_text.strip()):
        lines = block.splitlines()
        if len(lines) >= 3 and '-->' in lines[1]:
            stamp = _srt_time(lines[1].split('-->')[0].strip())
            body = ' '.join(lines[2:]).strip()
            if body:
                segments.append({'locator': stamp or '未知时间', 'text': body})
    if not segments:
        segments = [{'locator': '整段录音（无细分时间戳）', 'text': raw_text.strip()}]
    return segments


def _asr(copy, workdir, model, command, timeout):
    if not str(command or '').strip():
        import sys,importlib.util
        adapter=Path(__file__).resolve().parents[2]/'tools/engine/asrdetect.py'
        weights=Path(__file__).resolve().parents[2]/'models/faster-whisper-tiny/model.bin'
        if adapter.is_file() and weights.is_file() and importlib.util.find_spec('faster_whisper') is not None:
            try:return json.loads(_exec([sys.executable,'-B',str(adapter),'--audio',str(copy)],max(timeout,180)).strip().splitlines()[-1])
            except Exception as exc:return dict(status='error',reason='本地ASR失败：'+str(exc)[:160],segments=[])
        return {'status':'needs_engine','reason':'本地Whisper tiny未就绪','segments':[]}
    exe = _resolve_engine(command, 'whisper')
    if not exe:
        return {'status': 'needs_engine', 'reason': '未配置 whisper 等语音转写命令，未做 ASR', 'segments': []}
    from plugin_support import local_asr_model
    model=local_asr_model(model)
    if not model:
        return {'status':'needs_engine','reason':'未找到本地Whisper模型文件；请在配置中指定已有.pt路径。离线模式不会自动下载模型。','segments':[]}
    stem = 'asr_' + uuid.uuid4().hex[:10]
    output_dir = workdir / stem
    output_dir.mkdir(exist_ok=True)
    try:
        # Whisper按输入文件名生成SRT；独立输出目录隔离同名任务，不使用不存在的output_name参数。
        _exec([exe, str(copy), '--model', model, '--output_format', 'srt',
               '--output_dir', str(output_dir)], timeout)
    except (OSError, subprocess.TimeoutExpired, RuntimeError) as exc:
        return {'status': 'error', 'reason': 'ASR 引擎执行失败：%s' % str(exc)[:200], 'segments': []}
    candidates = sorted(output_dir.glob('*'), key=lambda p: p.stat().st_mtime, reverse=True)
    srt = next((p for p in candidates if p.suffix.lower() in ('.srt', '.vtt', '.txt')), None)
    if not srt:
        return {'status': 'empty', 'reason': 'ASR 未产出转写文件', 'segments': []}
    segments = _parse_asr_text(srt.read_text(encoding='utf-8', errors='replace'), workdir)
    if not segments:
        return {'status': 'empty', 'reason': 'ASR 转写内容为空', 'segments': []}
    return {'status': 'ok', 'engine': 'whisper', 'segments': segments}


def execute(context, action, args):
    from legacy_core import check_cancelled
    if action=='engine_status':
        from plugin_support import engine_status
        return engine_status(context,'media_transcribe')

    if action in ('list_media', 'history'):
        case, base = _output_root(context)
        if action == 'history':
            records=_load(base,'transcripts.json',[])
            return {'items':records,'count':len(records)}
        from plugin_support import scan_candidates
        return scan_candidates(context,MEDIA_SUFFIX,kind=lambda suffix:'image' if suffix in IMAGE_SUFFIX else 'audio')

    if action == 'transcribe':
        inodes = args.get('inodes')
        if not isinstance(inodes, list) or not 1 <= len(inodes) <= 50:
            raise ValueError('inodes 须为 1 至 50 个文件的列表')
        settings = context.settings
        try:
            max_mb = max(1, min(200, int(settings.get('max_mb', '20'))))
        except ValueError:
            raise ValueError('max_mb 必须为整数')
        lang = settings.get('ocr_lang', 'chi_sim+eng')[:40]
        model = settings.get('asr_model', 'base')[:40]
        timeout = 180
        case, base = _output_root(context)
        records = _load(base, 'transcripts.json', [])
        with context.service.case_lock(context.case_id):
            known = {r['inode']: r for r in case.files()}
        from plugin_support import batch_copies
        eligible=[known[str(i)] for i in inodes if str(i) in known and known[str(i)].get('mode','').startswith('r/') and Path(known[str(i)]['path']).suffix.lower() in MEDIA_SUFFIX and known[str(i)]['size']<=max_mb*1024*1024]
        copies=batch_copies(context,eligible)
        added, skipped = [], []
        for inode in inodes:
            check_cancelled()
            row = known.get(str(inode))
            if not row or not row.get('mode', '').startswith('r/'):
                skipped.append({'inode': str(inode), 'reason': '不是清单中的正常文件'})
                continue
            suffix = Path(row['path']).suffix.lower()
            if suffix not in MEDIA_SUFFIX:
                skipped.append({'inode': str(inode), 'reason': '非支持的媒体后缀'})
                continue
            if row['size'] > max_mb * 1024 * 1024:
                skipped.append({'inode': str(inode), 'reason': '超过文件大小上限'})
                continue
            copy = copies[str(inode)]
            if suffix in IMAGE_SUFFIX:
                outcome = _ocr(copy, lang, settings.get('ocr_cmd', 'tesseract'), timeout)
                kind = 'image'
            else:
                outcome = _asr(copy, base, model, settings.get('asr_cmd', ''), timeout)
                kind = 'audio'
            record = {'id': uuid.uuid4().hex[:12], 'source': row['path'], 'inode': str(inode),
                      'kind': kind, 'copy_sha256': _sha(copy), 'copy': str(copy),
                      'status': outcome['status'], 'engine': outcome.get('engine', ''),
                      'reason': outcome.get('reason', ''), 'segments': outcome['segments'],
                      'requires_human_review':True,'ocr_lines':outcome.get('lines',[])[:2000],
                      'time': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}
            records.append(record)
            text_path=_safe_file(base,record['id']+'_text.txt')
            text_path.write_text('\n\n'.join('〔'+str(s.get('locator',''))+'〕\n'+s.get('text','') for s in record['segments']),encoding='utf8')
            record['text_path']=str(text_path)
            added.append({'id': record['id'], 'source': row['path'], 'kind': kind,
                          'status': record['status'], 'segments': len(outcome['segments']),
                          'reason': record['reason'], 'preview': '\n'.join(s['text'] for s in outcome['segments'])[:1200], 'text_path':str(text_path)})
        path = _save(base, 'transcripts.json', records)
        context.audit('OCR/ASR转写', 'media_transcribe：新增%d条，跳过%d条' % (len(added), len(skipped)))
        return {'added': added, 'skipped': skipped, 'record_file': path,
                'note': 'transcribe 调用真实本机引擎；needs_engine 表示未配置引擎、未识别，不含识别文字。'
                        '片段定位为页序或 ASR 时间戳；仍需人工核对。'}

    if action == 'import_transcript':
        source = str(args.get('source', '')).strip()
        text = args.get('text')
        locator = str(args.get('locator', '')).strip()[:80] or '导入全文（无细分定位）'
        if not source or not isinstance(text, str) or not text.strip():
            raise ValueError('须提供 source（案件清单文件路径）和 text（转写文字）')
        if len(text) > 1000000:
            raise ValueError('单次导入文字不得超过一百万字符')
        case, base = _output_root(context)
        with context.service.case_lock(context.case_id):
            known = {r['path'] for r in case.files() if r['mode'].startswith('r/')}
        if source not in known:
            raise ValueError('source 必须是本案件清单中的正常文件')
        records = _load(base, 'transcripts.json', [])
        records.append({'id': uuid.uuid4().hex[:12], 'source': source, 'inode': '', 'kind': 'imported',
                        'copy_sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(), 'copy': '',
                        'status': 'ok', 'engine': '外部导入', 'reason': '',
                        'segments': [{'locator': locator, 'text': text.strip()}],
                        'time': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())})
        text_path=_safe_file(base,records[-1]['id']+'_text.txt');text_path.write_text(text.strip(),encoding='utf8');records[-1]['text_path']=str(text_path)
        path = _save(base, 'transcripts.json', records)
        context.audit('导入转写文本', source + '；' + locator)
        return {'record_file': path, 'source': source, 'locator': locator,
                'note': '这是用户提供的转写文字，不是本插件调用引擎产生；定位由提供方负责真实性。'}

    if action == 'extract_clues':
        case, base = _output_root(context)
        records = _load(base, 'transcripts.json', [])
        with context.service.case_lock(context.case_id):
            known = {r['path'] for r in case.files() if r['mode'].startswith('r/')}
        found, skipped = [], []
        for record in records:
            check_cancelled()
            for segment in record.get('segments', []):
                text = segment.get('text', '')
                locator = segment.get('locator') or '未知位置'
                if record['source'] not in known:
                    skipped.append({'source': record['source'], 'reason': '来源不在当前案件清单'})
                    continue
                for kind, pattern in PATTERNS.items():
                    for hit in pattern.finditer(text):
                        value = (hit.group(1) if kind == 'account' else hit.group()).strip()
                        if not value:
                            continue
                        ident = context.service.clue(context.case_id, context.actor, kind, value,
                                                     record['source'], locator,
                                                     method='OCR/转写规则提取，需人工核实')
                        found.append({'id': ident, 'kind': kind, 'value': value,
                                      'source': record['source'], 'locator': locator})
        context.audit('转写线索抽取', 'media_transcribe：登记%d条' % len(found))
        return {'registered': found, 'count': len(found), 'skipped': skipped[:20],
                'meaning': '规则命中，不能证明账号归属或犯罪身份；需人工核实。'}

    if action == 'index':
        case, base = _output_root(context)
        records = _load(base, 'transcripts.json', [])
        lines = ['# 可检索转写索引', '', '按片段定位（页码或时间戳）组织；文本为引擎或外部导入产物，需人工核对。', '']
        for record in records:
            lines.append('## %s' % record['source'])
            lines.append('- 状态：%s；引擎：%s' % (record['status'], record.get('engine') or '无'))
            if record.get('reason'):
                lines.append('- 说明：%s' % record['reason'])
            for segment in record.get('segments', []):
                lines.append('- 〔%s〕%s' % (segment.get('locator', '未知位置'), segment.get('text', '').replace('\n', ' ')))
            lines.append('')
        path = _safe_file(base, 'searchable_index.md')
        path.write_text('\n'.join(lines), encoding='utf-8')
        context.audit('生成转写索引', 'media_transcribe：%d条转写记录' % len(records))
        return {'path': str(path), 'records': len(records),
                'note': '索引含定位与来源；needs_engine/empty 记录不含识别文字，不得据此认定文件内容。'}

    raise ValueError('未知动作')
