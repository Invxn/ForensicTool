"""浏览器痕迹分析插件。模块导入不执行任何取证、外部命令或文件写入。

设计边界：
- 只处理当前案件清单中已导出的浏览器历史/下载文件，路径由 inode 决定，不接受自由路径。
- SQLite 一律以只读方式打开，不修改用户导出文件，也不写回案件原件。
- 域名风险标注是启发式提示：关键词、高风险 TLD、Punycode、IP 直连、常见同形字替换；
  命中不等于诈骗或犯罪认定，登记线索时 method 明确标注"需人工核实"。
"""
import csv
import hashlib
import ipaddress
import json
import sqlite3
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

DEFAULT_KEYWORDS = 'verify,login,secure,account,pay,update,claim,bonus,phish'
DEFAULT_TLDS = 'tk,ml,ga,cf,gq,xyz,top,zip'
SOURCE_SUFFIX = {'.db', '.sqlite', '.sqlite3', '.csv', '.json', '.jsonl', '.html', '.htm', '.txt'}
EPOCH_1601 = datetime(1601, 1, 1, tzinfo=timezone.utc)
EPOCH_1970 = datetime(1970, 1, 1, tzinfo=timezone.utc)
BRANDS = ('paypal', 'alipay', 'taobao', 'jd', 'bank', 'wechat', 'apple', 'microsoft', 'google', 'amazon')


def _output_root(context):
    with context.service.case_lock(context.case_id):
        case = context.service.case(context.case_id, context.actor)
        base = (case.path / 'plugin_outputs' / 'browser_traces').resolve()
        base.mkdir(parents=True, exist_ok=True)
    return case, base


def _safe_file(base, name):
    from legacy_core import within
    target = (base / name).resolve()
    if not within(target, base) or target == base:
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


def _iso(value):
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    return str(value or '')[:60]


def _chrome_time(value):
    try:
        return EPOCH_1601 + timedelta(microseconds=int(value))
    except (ValueError, TypeError, OverflowError):
        return None


def _unix_time(value, micros=False):
    try:
        number = float(value)
        if number <= 0:
            return None
        if micros:
            number /= 1000000.0
        elif number > 1e11:
            number /= 1000.0
        return datetime.fromtimestamp(number, timezone.utc)
    except (ValueError, TypeError, OverflowError, OSError):
        return None


def _host(url):
    try:
        return (urlparse(url if '://' in url else 'http://' + url).hostname or '').lower()
    except ValueError:
        return ''


def _risk(host, keywords, tlds):
    reasons = []
    if not host:
        return 'info', reasons
    if 'xn--' in host:
        reasons.append('Punycode 国际化域名，需核对同形字')
    try:
        ipaddress.ip_address(host)
        reasons.append('IP 直连，无域名主体')
    except ValueError:
        pass
    parts = host.split('.')
    if parts and parts[-1] in tlds:
        reasons.append('命中高风险顶级域 .' + parts[-1])
    for word in keywords:
        if word and word in host:
            reasons.append('域名含可疑关键词 ' + word)
            break
    replaced = host.translate(str.maketrans({'0': 'o', '1': 'l', '3': 'e', '5': 's'}))
    if replaced != host:
        for brand in BRANDS:
            if brand and brand in replaced and brand not in host:
                reasons.append('疑似数字同形字仿冒 ' + brand)
                break
    strong = any(('同形字' in r) or ('Punycode' in r) or ('顶级域' in r) or ('IP 直连' in r) for r in reasons)
    if strong:
        level = 'high'
    elif reasons:
        level = 'medium'
    else:
        level = 'low'
    return level, reasons[:5]


def _read_sqlite(path, max_rows):
    rows = []
    uri = path.resolve().as_uri() + '?mode=ro'
    conn = sqlite3.connect(uri, uri=True, timeout=10)
    try:
        tables = {r[0].lower() for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'urls' in tables or 'moz_places' in tables:
            table = 'urls' if 'urls' in tables else 'moz_places'
            cols = {r[1].lower() for r in conn.execute('PRAGMA table_info(%s)' % table)}
            url_col = 'url' if 'url' in cols else 'url'
            title_col = 'title' if 'title' in cols else None
            last_col = 'last_visit_time' if 'last_visit_time' in cols else ('last_visit_date' if 'last_visit_date' in cols else None)
            select = 'SELECT id, %s%s%s FROM %s LIMIT ?' % (
                url_col, (', ' + title_col) if title_col else '',
                (', ' + last_col) if last_col else '', table)
            for item in conn.execute(select, (max_rows,)):
                ident, url = item[0], item[1]
                title = item[2] if title_col else ''
                raw_time = item[2 + int(bool(title_col))] if last_col else None
                stamp = _chrome_time(raw_time) if table == 'urls' else _unix_time(raw_time, True)
                rows.append(dict(url=str(url or ''), title=str(title or ''),
                                 time=_iso(stamp) if stamp else '',
                                 kind='history', detail='最近访问时间（来源库字段）'))
        if 'downloads' in tables or 'moz_downloads' in tables:
            table = 'downloads' if 'downloads' in tables else 'moz_downloads'
            cols = {r[1].lower() for r in conn.execute('PRAGMA table_info(%s)' % table)}
            target_col=next((c for c in ('target_path','target','current_path') if c in cols),None)
            start_col=next((c for c in ('start_time','starttime') if c in cols),None)
            url_col=next((c for c in ('url','source','source_url') if c in cols),None)
            fields=['id' if 'id' in cols else 'rowid',target_col or "''",start_col or 'NULL',url_col or "''"]
            for ident,target,raw,source in conn.execute('SELECT '+','.join(fields)+' FROM '+table+' LIMIT ?',(max_rows,)):
                if table=='downloads' and 'downloads_url_chains' in tables:
                    chain_cols={r[1].lower() for r in conn.execute('PRAGMA table_info(downloads_url_chains)')}
                    if {'id','url','chain_index'}<=chain_cols:
                        link=conn.execute('SELECT url FROM downloads_url_chains WHERE id=? ORDER BY chain_index DESC LIMIT 1',(ident,)).fetchone()
                        if link:source=link[0]
                stamp=_chrome_time(raw) if table=='downloads' else _unix_time(raw,True)
                rows.append(dict(url=str(source or ''),target_path=str(target or ''),title=Path(str(target or '')).name,time=_iso(stamp) if stamp else '',kind='download',detail='下载目标：'+str(target or '')+'；来源URL取下载记录或最终重定向。'))
        if not rows:
            rows.append(dict(url='', title='', time='', kind='note',
                             detail='未在库中识别到 urls/moz_places/downloads 表；未解析出记录'))
    finally:
        conn.close()
    return rows[:max_rows]


def _read_delimited(path, max_rows):
    text = path.read_text(encoding='utf-8-sig', errors='replace')
    suffix = path.suffix.lower()
    parsed = []
    if suffix in ('.json', '.jsonl'):
        if suffix == '.jsonl':
            for line in text.splitlines()[:max_rows]:
                if line.strip():
                    try:
                        parsed.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        else:
            value = json.loads(text)
            if isinstance(value, dict):
                value = value.get('items') or value.get('records') or value.get('history') or [value]
            parsed = value[:max_rows] if isinstance(value, list) else []
    elif suffix in ('.csv', '.txt'):
        reader = csv.DictReader(text.splitlines())
        parsed = [dict(r) for _, r in zip(range(max_rows), reader)]
    else:
        return [dict(url='', title='', time='', kind='note',
                     detail='未支持的导出格式（%s）；未解析' % suffix)]
    rows = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        url = str(item.get('url') or item.get('URL') or item.get('source') or '')
        target=str(item.get('target_path') or item.get('target') or '')
        if not url.strip() and not target.strip():continue
        title = str(item.get('title') or item.get('name') or '')
        raw = item.get('time') or item.get('visit_time') or item.get('last_visit_time') or item.get('date') or ''
        stamp = _chrome_time(raw) if item.get('last_visit_time') else _unix_time(raw)
        if not stamp and isinstance(raw, str) and raw:
            stamp = raw[:40]
        rows.append(dict(url=url, target_path=target, title=title, time=_iso(stamp) if stamp else str(raw)[:40],
                         kind='download' if (target or 'download' in str(item).lower()) else 'history',
                         detail='来自用户导出文件字段'))
    return rows[:max_rows]


def execute(context, action, args):
    from legacy_core import check_cancelled

    if action in ('list_sources', 'history'):
        case, base = _output_root(context)
        if action == 'history':
            items=_load(base,'findings.json',[]);offset=args.get('offset',0);limit=args.get('limit',200);risk=args.get('risk','');query=str(args.get('query','')).strip().casefold()
            if len(query)>200:raise ValueError('搜索内容不能超过200字')
            if not isinstance(offset,int) or isinstance(offset,bool) or offset<0 or not isinstance(limit,int) or isinstance(limit,bool) or not 1<=limit<=500 or risk not in ('','low','medium','high'):raise ValueError('痕迹明细分页或风险条件不合法')
            filtered=[r for r in items if (not risk or r.get('risk')==risk) and (not query or any(query in str(r.get(k,'')).casefold() for k in ('url','host','title','target_path','source')))]
            end=min(len(filtered),offset+limit)
            return dict(items=filtered[offset:end],count=len(items),filtered_count=len(filtered),offset=offset,next_offset=end if end<len(filtered) else None)
        from plugin_support import scan_candidates
        return scan_candidates(context,SOURCE_SUFFIX,names=('history','download','places'))

    if action == 'analyze':
        inodes = args.get('inodes')
        if not isinstance(inodes, list) or not 1 <= len(inodes) <= 20:
            raise ValueError('inodes 须为 1 至 20 个文件的列表')
        settings = context.settings
        try:
            max_rows = max(1, min(20000, int(settings.get('max_rows', '5000'))))
        except ValueError:
            raise ValueError('max_rows 必须为整数')
        keyword_raw = settings.get('suspicious_keywords') or DEFAULT_KEYWORDS
        tld_raw = settings.get('suspicious_tlds') or DEFAULT_TLDS
        keywords = [w.strip().lower() for w in keyword_raw.split(',') if w.strip()][:40]
        tlds = [t.strip().lower().lstrip('.') for t in tld_raw.split(',') if t.strip()][:40]
        register_high = args.get('register_high') is True
        case, base = _output_root(context)
        with context.service.case_lock(context.case_id):
            known = {r['inode']: r for r in case.files()}
            known_paths = {r['path'] for r in known.values() if r.get('mode', '').startswith('r/')}
        findings = _load(base, 'findings.json', [])
        from plugin_support import batch_copies
        def supported(row):
            path=Path(row['path']);name=path.name.lower()
            return path.suffix.lower() in SOURCE_SUFFIX or any(v in name for v in ('history','download','places'))
        copies=batch_copies(context,[known[str(i)] for i in inodes if str(i) in known and known[str(i)].get('mode','').startswith('r/') and supported(known[str(i)])])
        added, skipped = [], []
        for inode in inodes:
            check_cancelled()
            row = known.get(str(inode))
            if not row or not row.get('mode', '').startswith('r/'):
                skipped.append({'inode': str(inode), 'reason': '不是清单中的正常文件'})
                continue
            suffix = Path(row['path']).suffix.lower()
            if not supported(row):
                skipped.append({'inode': str(inode), 'reason': '非支持的导出格式'})
                continue
            copy = copies[str(inode)]
            try:
                with copy.open('rb') as stream:is_sqlite=stream.read(16)==b'SQLite format 3\x00'
                if is_sqlite or suffix in ('.db', '.sqlite', '.sqlite3'):
                    source_rows = _read_sqlite(copy, max_rows)
                else:
                    source_rows = _read_delimited(copy, max_rows)
            except (sqlite3.Error, ValueError, OSError, json.JSONDecodeError) as error:
                skipped.append({'inode': str(inode), 'reason': '解析失败：' + str(error)[:120]})
                continue
            source_sha256=_sha(copy)
            for item in source_rows:
                host = _host(item.get('url', ''))
                level, reasons = _risk(host, keywords, tlds)
                finding = {'id': uuid.uuid4().hex[:12], 'source': row['path'],
                           'source_sha256': source_sha256, 'url': item.get('url', '')[:8192],
                           'host': host, 'title': item.get('title', '')[:200], 'target_path': item.get('target_path','')[:2000],
                           'time': _iso(item.get('time')), 'kind': item.get('kind', ''),
                           'detail': item.get('detail', ''), 'risk': level, 'reasons': reasons,
                           'locator': (item.get('time') or '未知时间')[:60]}
                findings.append(finding)
                added.append(dict(finding))
                if register_high and level == 'high' and host and row['path'] in known_paths:
                    context.service.clue(context.case_id, context.actor, 'domain', host,
                                         row['path'], finding['locator'],
                                         method='浏览器痕迹规则命中，需人工核实')
        path = _save(base, 'findings.json', findings)
        context.audit('浏览器痕迹解析', 'browser_traces：新增%d条，跳过%d条' % (len(added), len(skipped)))
        return {'added': added[:200], 'added_total': len(added), 'skipped': skipped,
                'record_file': path, 'registered_high': register_high,
                'note': 'SQLite 只读解析；时间与域名来自导出文件字段。risk 为规则提示，'
                        'high 不等于已确认诈骗；需人工核对来源与真实性。'}

    if action == 'mark_domain':
        domain = str(args.get('domain', '')).strip().lower()
        source = str(args.get('source', '')).strip()
        locator = str(args.get('locator', '')).strip()[:80] or '人工指定位置'
        if not domain or not source:
            raise ValueError('须提供 domain 和 source（案件清单中的文件路径）')
        if not _host(domain):
            raise ValueError('域名格式无效')
        case, base = _output_root(context)
        with context.service.case_lock(context.case_id):
            known = {r['path'] for r in case.files() if r['mode'].startswith('r/')}
        if source not in known:
            raise ValueError('source 必须是本案件清单中的正常文件')
        ident = context.service.clue(context.case_id, context.actor, 'domain', _host(domain),
                                     source, locator, method='人工确认的浏览器域名线索')
        context.audit('确认域名线索', source + '；' + _host(domain))
        return {'id': ident, 'domain': _host(domain), 'source': source, 'locator': locator,
                'note': '人工确认登记；域名本身不证明诈骗或归属。'}

    if action == 'report':
        case, base = _output_root(context)
        findings = _load(base, 'findings.json', [])
        ordered = sorted(findings, key=lambda f: f.get('time', ''))
        high = [f for f in ordered if f.get('risk') == 'high']
        lines = ['# 浏览器痕迹分析报告', '', '数据来源：当前案件导出的浏览器历史/下载文件。',
                 '时间按来源字段排序；风险标注为规则提示，不代表诈骗或犯罪认定。', '',
                 '## 概览', '- 记录总数：%d' % len(ordered), '- 高风险提示：%d' % len(high), '',
                 '## 高风险域名', '']
        for item in high[:200]:
            lines.append('- 〔%s〕%s；访问时间 %s；来源 %s；理由 %s' % (
                item['risk'], item.get('url') or item.get('host',''),
                item.get('time', ''), item.get('source', ''), '；'.join(item.get('reasons', []))))
        lines += ['', '## 全部记录（前 200 条）', '']
        for item in ordered[:200]:
            lines.append('- %s | %s | %s | %s' % (
                item.get('time', ''), item.get('kind', ''),
                item.get('url') or item.get('host',''), item.get('risk', '')))
        lines+=['','## 访问与下载详情']
        for item in ordered:
            lines+=['','### '+str(item.get('title') or item.get('host') or '浏览记录'),'网址：'+str(item.get('url','')),'记录时间：'+str(item.get('time','')),'下载位置：'+str(item.get('target_path','')),'风险提示：'+{'high':'高风险','medium':'中风险','low':'低风险'}.get(item.get('risk'),'未标注'),'来源：'+str(item.get('source',''))]
        path = _safe_file(base, 'browser_traces_report.md')
        path.write_text('\n'.join(lines), encoding='utf-8')
        context.audit('生成浏览器痕迹报告', 'browser_traces：%d条记录' % len(ordered))
        return {'path': str(path), 'records': len(ordered), 'high': len(high),
                'note': '报告只呈现来源字段和规则提示；结论须人工审定。'}

    raise ValueError('未知动作')
