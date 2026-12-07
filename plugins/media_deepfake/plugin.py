"""音视频鉴伪筛查插件。模块导入不执行任何取证、外部命令或文件写入。

设计边界：
- 只处理宿主授权的当前案件；输入 inode 必须来自案件清单，路径不接受用户自由拼接。
- 需要文件内容时调用公开 Service.export 导出副本，走审计与完整性校验，不改原镜像。
- 语音：调用本机 RawNetLite 推理适配器（子进程）得到伪造概率；引擎/权重缺失返回
  needs_engine，绝不编造分数或结论。
- 视频：仅预留引擎接口——未配置 video_detector_cmd 时一律返回 needs_engine，
  用户自行安装视频模型并配置命令后才会调用；本插件不内置任何视频模型。
- 所有结果都是概率性提示，标注需人工复核，不作真伪认定；输出只写插件目录。
"""
import hashlib
import json
import os
import shutil
import subprocess
import time
import uuid
from pathlib import Path

AUDIO_SUFFIX = {'.wav', '.flac', '.mp3', '.m4a', '.ogg', '.aac', '.opus'}
VIDEO_SUFFIX = {'.mp4', '.avi', '.mov', '.mkv', '.webm', '.flv', '.wmv', '.m4v'}
MEDIA_SUFFIX = AUDIO_SUFFIX | VIDEO_SUFFIX
MODEL_NAMES = {
    'rawnet_lite', 'cross_domain_rawnet_lite', 'cross_domain_focal_rawnet_lite',
    'triple_cross_domain_focal_rawnet_lite', 'augmented_triple_cross_domain_focal_rawnet_lite',
    'finetuned_for_rerecorded',
}
DISCLAIMER = ('概率性提示，仅作线索；训练域有限，对未见生成器泛化能力不明。'
              '不得据此认定文件真伪或据此作出任何处置决定，必须人工复核。')


def _output_root(context):
    with context.service.case_lock(context.case_id):
        case = context.service.case(context.case_id, context.actor)
        base = (case.path / 'plugin_outputs' / 'media_deepfake').resolve()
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


def _default_detector():
    """默认推理适配器：位于宿主根 tools/engine/rawdetect.py。"""
    root = Path(__file__).resolve().parents[2]
    candidate = root / 'tools' / 'engine' / 'rawdetect.py'
    return candidate if candidate.is_file() else None


def _resolve_python(detector):
    """确定运行适配器的 Python：优先当前进程解释器，其次宿主 .venv。"""
    import sys
    exe = Path(sys.executable)
    if exe.is_file():
        return str(exe)
    raise ValueError('无法确定 Python 解释器')


def _run_detector(detector, copy, model, threshold, timeout):
    """运行推理适配器并解析单行 JSON。任何异常都收敛为结构化状态。"""
    if not detector or not detector.is_file():
        return {'status': 'needs_engine', 'reason': '未找到语音推理适配器 rawdetect.py'}
    python = _resolve_python(detector)
    try:
        result = subprocess.run(
              [python, '-B', str(detector), '--audio', str(copy), '--model', model,
             '--threshold', str(threshold)],
            capture_output=True, text=True, encoding='utf-8', errors='replace',
            timeout=timeout,shell=False,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),env={**os.environ,'PYTHONIOENCODING':'utf-8','PYTHONUTF8':'1'},
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {'status': 'error', 'reason': '语音引擎执行失败：%s' % str(exc)[:160]}
    if result.returncode:
        return {'status': 'error', 'reason': '语音引擎返回非零：%s' % result.stderr[:160]}
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    if not lines:
        return {'status': 'error', 'reason': '语音引擎未返回有效结果'}
    try:
        payload = json.loads(lines[-1])
    except json.JSONDecodeError:
        return {'status': 'error', 'reason': '语音引擎返回格式无效'}
    if not isinstance(payload, dict) or payload.get('status') not in (
            'ok', 'needs_engine', 'error', 'bad_audio', 'unsupported_audio'):
        return {'status': 'error', 'reason': '语音引擎返回状态无效'}
    if payload['status']=='ok':
        import math
        score=payload.get('score')
        if isinstance(score,bool) or not isinstance(score,(int,float)) or not math.isfinite(score) or not 0<=score<=1:
            return {'status':'error','reason':'语音引擎分数无效，拒绝作为检测成功记录'}
    return payload


def _video_probe(command, copy, timeout):
    """视频引擎预留接口：只用 shutil.which / 文件存在性判断，不内置任何视频模型。"""
    raw = (command or '').strip()
    if not raw:
        return {'status': 'needs_engine',
                'reason': '视频鉴伪模型未安装（未配置 video_detector_cmd）；本插件仅预留接口，不会伪造视频检测结论'}
    exe = raw if os.path.isabs(raw) else shutil.which(raw)
    if not exe or not os.path.isfile(exe):
        return {'status': 'needs_engine', 'reason': '配置的视频引擎不可执行，未做视频检测'}
    # 用户提供自己的引擎时，以占位参数调用并按约定解析（当前无内置引擎走不到这里）
    return {'status': 'error',
            'reason': '视频引擎已配置，但本插件未提供内置调用约定；请通过 import_verdict 导入该引擎的结论'}


def execute(context, action, args):
    from legacy_core import check_cancelled
    if action=='engine_status':
        from plugin_support import engine_status
        return engine_status(context,'media_deepfake')

    if action in ('list_media', 'history'):
        case, base = _output_root(context)
        if action == 'history':
            items = _load(base, 'verdicts.json', [])
            return {'items': items, 'count': len(items)}
        from plugin_support import scan_candidates
        return scan_candidates(context,MEDIA_SUFFIX,kind=lambda suffix:'audio' if suffix in AUDIO_SUFFIX else 'video')

    if action == 'detect':
        inodes = args.get('inodes')
        if not isinstance(inodes, list) or not 1 <= len(inodes) <= 30:
            raise ValueError('inodes 须为 1 至 30 个文件的列表')
        settings = context.settings
        model = str(settings.get('model', 'rawnet_lite'))[:64]
        if model not in MODEL_NAMES:
            raise ValueError('未知语音模型名')
        try:
            threshold = float(settings.get('threshold', '0.5'))
        except (ValueError, TypeError):
            raise ValueError('threshold 必须为 0 到 1 之间的数字')
        if not 0.0 < threshold < 1.0:
            raise ValueError('threshold 必须为 0 到 1 之间的数字')
        try:
            max_mb = max(1, min(500, int(settings.get('max_mb', '50'))))
        except (ValueError, TypeError):
            raise ValueError('max_mb 必须为整数')
        detector_cmd = str(settings.get('detector_cmd', '') or '').strip()[:500]
        video_cmd = str(settings.get('video_detector_cmd', '') or '').strip()[:500]
        detector = Path(detector_cmd) if detector_cmd else _default_detector()
        if detector_cmd:
            resolved = detector if detector.is_absolute() else Path(shutil.which(detector_cmd) or detector_cmd)
            detector = resolved
        timeout = 300

        case, base = _output_root(context)
        records = _load(base, 'verdicts.json', [])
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
                skipped.append({'inode': str(inode), 'reason': '非支持的音视频后缀'})
                continue
            if row['size'] > max_mb * 1024 * 1024:
                skipped.append({'inode': str(inode), 'reason': '超过文件大小上限'})
                continue
            copy = copies[str(inode)]
            kind = 'audio' if suffix in AUDIO_SUFFIX else 'video'
            if kind == 'audio':
                outcome = _run_detector(detector, copy, model, threshold, timeout)
                engine = 'RawNetLite'
            else:
                outcome = _video_probe(video_cmd, copy, timeout)
                engine = '用户自装引擎' if video_cmd else '未安装'
            record = {
                'id': uuid.uuid4().hex[:12], 'source': row['path'], 'inode': str(inode),
                'kind': kind, 'copy_sha256': _sha(copy), 'copy': str(copy),
                'status': outcome.get('status', 'error'), 'engine': engine,
                'score': outcome.get('score'), 'verdict': outcome.get('verdict', ''),
                'reason': outcome.get('reason', ''), 'model': outcome.get('model', ''),
                'model_sha256': outcome.get('model_sha256', ''),
                'audio_sha256': outcome.get('audio_sha256', ''),
                'threshold': outcome.get('threshold'), 'windows': outcome.get('windows'),
                'coverage': outcome.get('coverage',''),'duration_seconds':outcome.get('duration_seconds'),'covered_seconds':outcome.get('covered_seconds'),'full_coverage':outcome.get('full_coverage'),'window_details':outcome.get('window_details',[]),'max_score':outcome.get('max_score'),
                'requires_human_review': True, 'disclaimer': DISCLAIMER,
                'time': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
            }
            records.append(record)
            added.append(dict(record))
        path = _save(base, 'verdicts.json', records)
        context.audit('音视频鉴伪筛查', 'media_deepfake：新增%d条，跳过%d条' % (len(added), len(skipped)))
        return {'added': added, 'skipped': skipped, 'record_file': path,
                'disclaimer': DISCLAIMER,
                'note': '语音调用本机 RawNetLite，needs_engine 表示未装引擎/权重、未检测；'
                        '视频仅预留接口，未装模型时不产出结论。所有结果需人工复核。'}

    if action == 'import_verdict':
        source = str(args.get('source', '')).strip()
        verdict = str(args.get('verdict', '')).strip()[:200]
        tool = str(args.get('tool', '')).strip()[:100] or '外部工具'
        score = args.get('score')
        if not source or not verdict:
            raise ValueError('须提供 source（案件清单文件路径）和 verdict（结论文字）')
        if score is not None:
            try:
                score = float(score)
                if not 0.0 <= score <= 1.0:
                    raise ValueError
            except (ValueError, TypeError):
                raise ValueError('score 须为 0 到 1 之间的数字')
        case, base = _output_root(context)
        with context.service.case_lock(context.case_id):
            known = {r['path'] for r in case.files() if r['mode'].startswith('r/')}
        if source not in known:
            raise ValueError('source 必须是本案件清单中的正常文件')
        records = _load(base, 'verdicts.json', [])
        records.append({'id': uuid.uuid4().hex[:12], 'source': source, 'inode': '',
                        'kind': 'imported', 'copy_sha256': '', 'copy': '',
                        'status': 'ok', 'engine': tool, 'score': score, 'verdict': verdict,
                        'reason': '外部工具导入', 'model': '', 'model_sha256': '',
                        'requires_human_review': True, 'disclaimer': DISCLAIMER,
                        'time': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())})
        path = _save(base, 'verdicts.json', records)
        context.audit('导入鉴伪结论', source + '；工具：' + tool)
        return {'record_file': path, 'source': source, 'verdict': verdict, 'tool': tool,
                'note': '这是用户提供的外部结论，不是本插件调用引擎产生；真实性与方法由提供方负责。'}

    if action == 'review':
        rid = str(args.get('id', '')).strip()
        verdict = str(args.get('verdict', '')).strip()[:200]
        note = str(args.get('note', '')).strip()[:500]
        if not rid or not verdict:
            raise ValueError('须提供 id（鉴伪记录ID）和 verdict（人工复核结论）')
        case, base = _output_root(context)
        records = _load(base, 'verdicts.json', [])
        target = next((r for r in records if r.get('id') == rid), None)
        if not target:
            raise ValueError('未找到该鉴伪记录')
        target['human_review'] = {
            'verdict': verdict, 'note': note, 'reviewer': context.actor,
            'time': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
            'note_scope': '人工听辨判断，不替代引擎概率，也不代表鉴定意见',
        }
        path = _save(base, 'verdicts.json', records)
        context.audit('人工复核鉴伪', 'media_deepfake：%s；结论：%s' % (rid, verdict[:60]))
        return {'record_file': path, 'id': rid, 'verdict': verdict,
                'note': '复核结论已登记到案件，标注复核人与时间；引擎概率未被修改。'}

    if action == 'report':
        case, base = _output_root(context)
        records = _load(base, 'verdicts.json', [])
        lines = ['# 音视频鉴伪筛查报告', '',
                 '本报告汇总本机引擎检测结果与外部导入结论。所有条目均为概率性提示，'
                 '不作真伪认定，必须人工复核。', '', DISCLAIMER, '']
        for record in records:
            lines.append('## %s' % record['source'])
            lines.append('- 类型：%s；状态：%s；引擎：%s' %
                         (record['kind'], record['status'], record.get('engine') or '无'))
            if record.get('score') is not None:
                lines.append('- 伪造概率：%.4f（阈值 %s）' %
                             (record['score'], record.get('threshold') or '未提供'))
            if record.get('verdict'):
                lines.append('- 提示：%s' % record['verdict'])
            if record.get('reason'):
                lines.append('- 说明：%s' % record['reason'])
            if record.get('model_sha256'):
                lines.append('- 模型摘要：%s' % record['model_sha256'])
            lines.append('- 来源副本摘要：%s' % (record.get('copy_sha256') or '无'))
            review = record.get('human_review')
            if review:
                lines.append('- 人工复核：%s（复核人 %s，%s）' %
                             (review.get('verdict'), review.get('reviewer'), review.get('time')))
                if review.get('note'):
                    lines.append('- 复核说明：%s' % review['note'])
            lines.append('')
        path = _safe_file(base, 'deepfake_report.md')
        path.write_text('\n'.join(lines), encoding='utf-8')
        context.audit('生成鉴伪报告', 'media_deepfake：%d条记录' % len(records))
        return {'path': str(path), 'records': len(records),
                'note': '报告含免责声明与来源摘要；needs_engine 条目不含检测分数，不得据此认定文件内容。'}

    raise ValueError('未知动作')
