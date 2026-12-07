"""报告脱敏插件。模块导入不执行任何取证、外部命令或文件写入。

设计边界：
- 只处理当前案件 reports 目录内由业务层生成的报告；路径经案件目录校验，不接受自由路径。
- 原版报告保持不变；脱敏副本与处理记录只写插件输出目录。
- 处理记录仅含策略、命中计数与双方摘要，绝不保存被遮蔽的明文字符串。
- 遮蔽为规则式，不保证覆盖所有敏感信息；副本仍需人工复核后方可对外提供。
"""
import hashlib
import json
import re
import time
import uuid
from pathlib import Path

PATTERNS = {
    'phone': re.compile(r'(?<!\d)1[3-9]\d{9}(?!\d)'),
    'email': re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}'),
    'idcard': re.compile(r'(?<!\d)\d{17}[\dXx](?!\d)'),
    'bankcard': re.compile(r'(?<!\d)\d{16,19}(?!\d)'),
}


def _output_root(context):
    from legacy_core import within
    with context.service.case_lock(context.case_id):
        case = context.service.case(context.case_id, context.actor)
        base = (case.path / 'plugin_outputs' / 'report_redact').resolve()
        base.mkdir(parents=True, exist_ok=True)
        reports = (case.path / 'reports').resolve()
    return case, base, reports, within


def _safe_file(base, name, within):
    target = (base / name).resolve()
    if not within(target, base) or target == base:
        raise ValueError('输出路径越界')
    return target


def _resolve_report(context, reports, within, name):
    if not name or not isinstance(name, str):
        raise ValueError('未指定报告')
    target = (reports / name).resolve()
    if not within(target, reports) or target == reports:
        raise ValueError('报告必须位于当前案件 reports 目录')
    if target.suffix.lower() not in ('.md', '.txt') or not target.is_file():
        raise ValueError('报告文件不存在或格式不支持')
    return target


def _sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def _mask(kind, value, char, head, tail):
    if kind == 'email':
        local, _, domain = value.partition('@')
        shown = local[0] if local else ''
        return shown + char * 3 + '@' + domain
    if kind == 'phone':
        shown_head=min(head,max(0,len(value)-4));shown_tail=min(tail,max(0,len(value)-shown_head-4))
        return value[:shown_head] + char * (len(value) - shown_head - shown_tail) + (value[-shown_tail:] if shown_tail else '')
    if kind == 'idcard':
        return value[:4] + char * 12 + value[-2:]
    if kind == 'bankcard':
        keep_h = min(6, head + 2)
        keep_h=min(keep_h,max(0,len(value)-4));keep_t=min(tail,max(0,len(value)-keep_h-4))
        return value[:keep_h] + char * (len(value) - keep_h - keep_t) + (value[-keep_t:] if keep_t else '')
    return char * len(value)


def _redact(text, char, head, tail):
    counts = {}
    order = ['email', 'idcard', 'phone', 'bankcard']
    result = text
    for kind in order:
        pattern = PATTERNS[kind]
        hits = []

        def replace(match):
            hits.append(match.group())
            return '\u0000%d\u0000' % (len(hits) - 1)

        result = pattern.sub(replace, result)
        counts[kind] = len(hits)
        for index, original in enumerate(hits):
            result = result.replace('\u0000%d\u0000' % index, _mask(kind, original, char, head, tail))
    return result, counts


def _load_history(base, within):
    path = _safe_file(base, 'history.json', within)
    if not path.exists():
        return []
    value = json.loads(path.read_text(encoding='utf-8'))
    return value if isinstance(value, list) else []


def execute(context, action, args):
    from legacy_core import check_cancelled

    case, base, reports, within = _output_root(context)

    if action == 'list_reports':
        items = []
        if reports.exists():
            for path in sorted(reports.glob('*')):
                if path.is_file() and path.suffix.lower() in ('.md', '.txt'):
                    items.append(dict(name=path.name, size=path.stat().st_size))
        return {'items': items, 'count': len(items),
                'note': '仅列出当前案件 reports 目录内报告；原版不会被修改。'}

    settings = context.settings
    char_raw = settings.get('mask_char', '*')
    char = char_raw[:1] if char_raw else '*'
    try:
        head = max(0, min(6, int(settings.get('keep_head', '3'))))
        tail = max(0, min(6, int(settings.get('keep_tail', '4'))))
    except ValueError:
        raise ValueError('保留位数必须为整数')

    if action == 'preview':
        target = _resolve_report(context, reports, within, str(args.get('report', '')))
        text = target.read_text(encoding='utf-8', errors='replace')
        if len(text) > 5 * 1024 * 1024:
            raise ValueError('报告过大，超出预览上限')
        masked, counts = _redact(text, char, head, tail)
        return {'report': target.name, 'counts': counts,
                'preview': masked[:4000],
                'note': '预览不落盘；命中为规则结果，仍需人工核对覆盖是否完整。'}

    if action == 'redact':
        name = str(args.get('report', ''))
        target = _resolve_report(context, reports, within, name)
        text = target.read_text(encoding='utf-8', errors='replace')
        if len(text) > 20 * 1024 * 1024:
            raise ValueError('报告过大，超出处理上限')
        check_cancelled()
        masked, counts = _redact(text, char, head, tail)
        token = uuid.uuid4().hex[:10]
        out = _safe_file(base, token + '_redacted.md', within)
        out.write_text(masked, encoding='utf-8')
        record = {'id': uuid.uuid4().hex[:12], 'source': str(target),
                  'source_sha256': _sha(target), 'redacted_path': str(out),
                  'redacted_sha256': _sha(out),
                  'policy': {'mask_char': char, 'keep_head': head, 'keep_tail': tail},
                  'counts': counts, 'time': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                  'note': '原版保持不变；记录不含被遮蔽明文，仅含策略与计数。'}
        history = _load_history(base, within)
        history.append(record)
        _safe_file(base, 'history.json', within).write_text(
            json.dumps(history, ensure_ascii=False, indent=2), encoding='utf-8')
        context.audit('报告脱敏', target.name + '；' + json.dumps(counts, ensure_ascii=False, sort_keys=True))
        return {'record_id': record['id'], 'source': str(target), 'redacted_path': str(out),
                'counts': counts, 'source_sha256': record['source_sha256'],
                'redacted_sha256': record['redacted_sha256'],
                'note': '原版未改动；处理记录仅含计数与摘要。脱敏副本仍需人工复核后对外提供。'}

    if action == 'history':
        records = _load_history(base, within)
        return {'items': records, 'count': len(records),
                'note': '记录不含被遮蔽明文。'}

    raise ValueError('未知动作')
