"""把插件执行结果转成普通用户也能看懂的"结果说明"。

设计目标：用户点完动作，不用懂 JSON、不用了解插件内部，就能立刻回答三个问题：
  1. 我刚让它做了什么？    —— 动作说明
  2. 得到了什么结果？      —— 结果摘要 + 明细
  3. 我接下来该怎么做？    —— 下一步建议

输入：plugin_id、action_id、插件返回的 dict。
输出：(headline, sections)，sections 为 [(标题, [行...]), ...]，由界面渲染成信息栏。
"""
from pathlib import Path

ACTION_NAME = {
    ('media_transcribe', 'list_media'): '列出案件里的图片与录音',
    ('media_transcribe', 'transcribe'): '对所选图片/录音做文字转写',
    ('media_transcribe', 'import_transcript'): '导入已有转写文字',
    ('media_transcribe', 'extract_clues'): '从转写文字中抽取线索',
    ('media_transcribe', 'index'): '生成可检索文字索引',
    ('media_transcribe', 'history'): '查看转写记录',
    ('browser_traces', 'list_sources'): '列出可解析的浏览器导出文件',
    ('browser_traces', 'analyze'): '解析浏览器历史与下载记录',
    ('browser_traces', 'mark_domain'): '登记指定域名线索',
    ('browser_traces', 'report'): '生成浏览器痕迹报告',
    ('browser_traces', 'history'): '查看痕迹解析记录',
    ('report_redact', 'list_reports'): '列出案件里的报告',
    ('report_redact', 'preview'): '预览报告的脱敏命中情况（不改动文件）',
    ('report_redact', 'redact'): '生成脱敏副本',
    ('report_redact', 'history'): '查看脱敏处理记录',
    ('media_deepfake', 'list_media'): '列出案件里的音视频文件',
    ('media_deepfake', 'detect'): '对所选音视频做鉴伪初筛',
    ('media_deepfake', 'import_verdict'): '导入外部工具的鉴伪结论',
    ('media_deepfake', 'review'): '登记人工复核结论',
    ('media_deepfake', 'history'): '查看鉴伪记录',
    ('media_deepfake', 'report'): '生成鉴伪筛查报告',
    ('ai_assistant', 'test_connection'): '测试模型接口连接',
    ('ai_assistant', 'report_draft'): '生成模型辅助报告草稿',
    ('ai_assistant', 'agent_analyze'): '让模型代理分析当前案件',
    ('ai_assistant', 'list_sources'): '查看可整理的分析文档',
    ('ai_assistant', 'prepare_context'): '整理并预览AI分析资料',
    ('ai_assistant', 'evidence_qa'): '根据资料包进行证据问答',
    ('ai_assistant', 'qa_history'): '查看证据问答历史',
    ('git_snapshot', 'create_snapshot'): '创建本机签名快照',
    ('git_snapshot', 'history'): '查看版本历史',
    ('git_snapshot', 'verify_latest'): '核验最新签名与清单',
    ('git_snapshot', 'anchor_payload'): '导出区块链交接文件',
}


def _yn(value):
    return '是' if value else '否'


def _risk_label(value):
    return {'high': '高风险', 'medium': '中等', 'low': '低'}.get(value, str(value))


def _status_text(value):
    return {
        'ok': '成功', 'needs_engine': '未安装所需引擎（未产出结果）',
        'error': '出错', 'empty': '没有识别到内容',
        'bad_audio': '音频文件无效', 'unsupported_audio': '音频格式不支持',
    }.get(value, str(value))


def _fmt_score(value):
    try:
        return '%.1f%%' % (float(value) * 100)
    except (TypeError, ValueError):
        return '未提供'


def format_result(pid, action, result):
    """返回 (headline, sections)。sections = [(标题, [行...]), ...]。"""
    result = result if isinstance(result, dict) else {}
    name = ACTION_NAME.get((pid, action), action)
    headline = name + ' · 结果'
    sections = []

    def add(title, lines):
        lines = [str(x) for x in lines if x not in (None, '')]
        if lines:
            sections.append((title, lines))

    if action=='engine_status':
        add('本地引擎检查',['%s：%s。%s'%(i['name'],'依赖就绪' if i['ready'] else '尚未就绪',i['detail']) for i in result.get('items',[])])
        add('说明',[result.get('note','')]);return '插件引擎自检',sections

    # ---------- 通用：列表类 ----------
    if action in ('list_media', 'list_sources', 'list_reports'):
        items = result.get('items', [])
        add('做了什么', ['从当前案件的文件清单中筛选出可用文件，没有改动原始镜像。'])
        add('结果', [
            '共找到 %d 个：' % len(items),
        ] + ['  · %s' % (i.get('path') or i.get('name') or i.get('source', '?')) for i in items[:30]])
        if 'scanned' in result:
            add('扫描范围',['已扫描全部 %d 个索引条目，其中普通文件 %d 个。'%(result['scanned'],result.get('regular_files',0)),result.get('reason',''),result.get('note','')])
            if not items:
                add('排查方法',['当前索引后缀分布：'+('，'.join('%s：%s'%(k,v) for k,v in result.get('extensions',{}).items()) or '没有文件'),
                               '本功能支持：'+', '.join(result.get('supported_suffixes',[]))])
        if len(items) > 30:
            add('结果', ['  …… 其余 %d 个省略' % (len(items) - 30)])
        add('下一步', ['选择列出的文件继续操作；发现候选不代表已经识别或鉴伪。' if items else result.get('reason','先加载镜像并建立索引，再确认文件类型与本功能匹配。')])
        return headline, sections

    if pid=='git_snapshot' and action=='history':
        add('最近签名版本',[result.get('history') or '尚无版本历史'])
        add('说明',[result.get('note','')]);return headline,sections

    if action == 'history':
        items = result.get('items', [])
        add('做了什么', ['读取本案件已保存的操作记录，按时间展示。'])
        add('结果', ['已有 %d 条记录。' % len(items),
                    '内容保存在案件的 plugin_outputs 目录。'])
        add('记录明细', ['%s · %s · %s%s'%(i.get('source',i.get('path',i.get('id','记录'))),i.get('time',''),_status_text(i.get('status','ok')),' · '+i['reason'] if i.get('reason') else '') for i in items[:50]])
        if pid=='media_transcribe':
            add('识别文字（最近记录预览）',['%s · %s：%s'%(r.get('source',''),s.get('locator',''),s.get('text','')[:1200]) for r in items[-10:] for s in r.get('segments',[])[:3]])
        if pid=='media_deepfake':
            add('筛查明细',['%s：分数 %s；阈值 %s；%s'%(r.get('source',''),_fmt_score(r.get('score')),_fmt_score(r.get('threshold')),r.get('verdict') or r.get('reason','')) for r in items[-20:]])
        add('下一步', ['如需查看某条记录的详情，可打开记录文件；需要对外提供时请先人工复核。'])
        return headline, sections

    # ---------- 音视频鉴伪 ----------
    if pid == 'media_deepfake' and action == 'detect':
        added = result.get('added', [])
        skipped = result.get('skipped', [])
        add('做了什么', [
            '对选中的音频运行本机轻量模型，计算疑似合成分数；',
            '视频没有内置模型，不会给结论。整个过程只读取案件导出的只读副本。'])
        result_lines = []
        for item in added:
            if item.get('status') == 'needs_engine':
                result_lines.append('  · %s：未检测（%s）' % (item.get('source', '?'),item.get('reason') or '缺少对应引擎或权重'))
            elif item.get('status') == 'ok':
                threshold=item.get('threshold') or 0.5
                verdict = '疑似伪造' if item.get('score', 0) >= threshold else '暂未发现明显伪造痕迹'
                result_lines.append('  · %s：疑似合成分数 %s —— %s' % (
                    item.get('source', '?'), _fmt_score(item.get('score')), verdict+'（阈值 '+_fmt_score(threshold)+'）'))
            else:
                result_lines.append('  · %s：%s（%s）' % (
                    item.get('source', '?'), _status_text(item.get('status')), item.get('reason', '')))
            if item.get('coverage'):result_lines.append('    检测范围：'+item['coverage'])
        add('结果', ['处理 %d 个：成功检测 %d 个，未检测或失败 %d 个；跳过 %d 个。' % (len(added),sum(i.get('status')=='ok' for i in added),sum(i.get('status')!='ok' for i in added),len(skipped))] + result_lines)
        add('跳过原因',['文件标识 %s：%s'%(i.get('inode',''),i.get('reason','')) for i in skipped])
        add('怎么理解', [
            '分数来自当前模型和阈值，不是鉴定结论；',
            '百分数仅为分数显示形式，未经概率校准，不代表造假概率。请核对来源并进行人工复核。'])
        add('下一步', [
            '点下方「复核播放：文件名」亲自听一听，再登记你的判断；',
            '需要正式结论时，移交专业鉴定机构。'])
        return headline, sections

    if pid == 'media_deepfake' and action in ('review', 'import_verdict'):
        add('做了什么', ['把你的（或外部工具的）判断登记到案件记录里，并写明是谁、什么时候登记的。'])
        add('结果', ['已保存：%s' % result.get('verdict', ''),
                    '记录文件：%s' % result.get('record_file', '')])
        add('下一步', ['这条结论会出现在鉴伪报告和记录里；引擎给出的概率没有被改动。'])
        return headline, sections

    if pid == 'media_deepfake' and action == 'report':
        add('做了什么', ['把案件里已有的鉴伪结果和人工复核意见，整理成一份带免责声明的报告。'])
        add('结果', ['报告已生成：%s' % result.get('path', ''),
                    '共汇总 %d 条记录。' % result.get('records', 0)])
        add('下一步', ['打开报告核对内容；报告仅供参考，不作真伪认定。'])
        return headline, sections

    # ---------- OCR / 语音转写 ----------
    if pid == 'media_transcribe' and action == 'transcribe':
        added = result.get('added', [])
        ok = [i for i in added if i.get('status') == 'ok']
        need = [i for i in added if i.get('status') == 'needs_engine']
        others = [i for i in added if i.get('status') not in ('ok', 'needs_engine')]
        add('做了什么', ['把选中的图片交给 OCR、录音交给语音识别，变成可搜索的文字，并记录页码或时间戳。'])
        lines = ['处理 %d 个文件：成功 %d 个，未装引擎 %d 个，其它 %d 个。' % (
            len(added), len(ok), len(need), len(others))]
        for i in ok:
            lines.append('  · %s：识别出 %d 段文字' % (i.get('source', '?'), i.get('segments', 0)))
            if i.get('preview'):lines.append('    文字预览：'+i['preview'])
        for i in need:
            lines.append('  · %s：未安装识别引擎，未识别（原因：%s）' % (i.get('source', '?'), i.get('reason', '')))
        for i in others:
            lines.append('  · %s：%s（%s）' % (i.get('source', '?'), _status_text(i.get('status')),i.get('reason','')))
        add('结果', lines)
        add('跳过原因',['文件标识 %s：%s'%(i.get('inode',''),i.get('reason','')) for i in result.get('skipped',[])])
        add('下一步', [
            '识别出的文字保存在记录里，可以点「抽取线索」继续提取手机号、邮箱等；',
            '未装引擎的文件可以用「导入已有转写文本」补上别处转好的文字。'])
        return headline, sections

    if pid == 'media_transcribe' and action == 'import_transcript':
        add('做了什么', ['把外部已经转写好的文字，连同它的来源和位置，登记到案件里。'])
        add('结果', ['来源文件：%s' % result.get('source', ''),
                    '定位：%s' % result.get('locator', ''),
                    '已保存到：%s' % result.get('record_file', '')])
        add('下一步', ['点「抽取线索」从这些文字里找手机号、邮箱、域名等。'])
        return headline, sections

    if pid == 'media_transcribe' and action == 'extract_clues':
        found = result.get('registered', [])
        add('做了什么', ['按规则从已转写的文字中找出手机号、邮箱、域名、账号，登记为有来源的线索。'])
        add('结果', ['新登记 %d 条线索：' % len(found)] + [
            '  · %s：%s（来源 %s）' % (c.get('kind', ''), c.get('value', ''), c.get('source', ''))
            for c in found[:20]])
        add('怎么理解', ['规则命中只说明"这里像个账号/邮箱"，不代表它属于谁、也不代表违法。'])
        add('下一步', ['逐条核对线索的来源与上下文，确认后再作为分析依据。'])
        return headline, sections

    if pid == 'media_transcribe' and action == 'index':
        add('做了什么', ['把所有转写文字按页码/时间戳整理成一份可搜索的索引文件。'])
        add('结果', ['索引已生成：%s' % result.get('path', ''),
                    '收录 %d 条转写记录。' % result.get('records', 0)])
        add('下一步', ['打开索引文件，按关键词快速定位到某页或某个时间点。'])
        return headline, sections

    # ---------- 浏览器痕迹 ----------
    if pid=='browser_traces' and action=='history':
        add('记录数量',['共 '+str(result.get('count',0))+' 条，当前筛选 '+str(result.get('filtered_count',result.get('count',0)))+' 条。'])
        from backend.plugin_pipeline import item_lines
        add('网址与下载明细',['\n'.join(item_lines(row)) for row in result.get('items',[])])
        add('查看方式',['点击“一键流程”旁的“查看网址明细”，可筛选风险、搜索网址并复制完整记录。'])
        return headline,sections
    if pid == 'browser_traces' and action == 'analyze':
        added = result.get('added', [])
        high = [a for a in added if a.get('risk') == 'high']
        add('做了什么', ['读取浏览器导出的历史/下载记录，按时间排序，并用规则标出可疑域名。'])
        lines = ['共解析出 %d 条记录，其中高风险 %d 条。' % (result.get('added_total', len(added)), len(high))]
        for a in high[:15]:
            lines.append('  · 高风险：%s（%s）' % (a.get('host', ''), '，'.join(a.get('reasons', []))[:80]))
        if result.get('registered_high'):
            lines.append('已把高风险域名登记为线索。')
        add('结果', lines)
        from backend.plugin_pipeline import item_lines
        add('网址与下载明细',['\n'.join(item_lines(row)) for row in added])
        add('怎么理解', ['"高风险"是规则判断（如 .tk 域名、含 verify/login 等词），不等于已确认诈骗。'])
        add('下一步', ['点「生成痕迹分析报告」查看完整结果；对可疑域名可用「人工确认并登记」逐条核实。'])
        return headline, sections

    if pid == 'browser_traces' and action == 'mark_domain':
        add('做了什么', ['把指定的域名连同来源登记为线索，表示"这个人/h 工判断它值得关注"。'])
        add('结果', ['域名：%s' % result.get('domain', ''),
                    '来源：%s' % result.get('source', ''),
                    '定位：%s' % result.get('locator', '')])
        add('下一步', ['这条线索已按"需人工核实"标注，可在案件线索列表中查看。'])
        return headline, sections

    if pid == 'browser_traces' and action == 'report':
        add('做了什么', ['把解析出的浏览器痕迹整理成一份报告。'])
        add('结果', ['报告已生成：%s' % result.get('path', ''),
                    '共 %d 条记录，其中高风险 %d 条。' % (result.get('records', 0), result.get('high', 0))])
        add('下一步', ['打开报告核对；风险标注只是提示，需要人工判断。'])
        return headline, sections

    # ---------- 报告脱敏 ----------
    if pid == 'report_redact':
        counts = result.get('counts', {}) or {}
        count_text = '，'.join('%s %d 处' % (k, v) for k, v in counts.items()) if counts else '未命中'
        if action == 'preview':
            add('做了什么', ['在不改动原报告的前提下，试算会遮蔽哪些敏感信息（手机号、邮箱等）。'])
            add('结果', ['报告：%s' % result.get('report', ''), '命中情况：%s' % count_text])
            add('脱敏后的文字预览',[result.get('preview','')])
            add('下一步', ['确认命中合理后，点「生成脱敏副本」；预览本身没有写入任何文件。'])
        elif action == 'redact':
            add('做了什么', ['按规则把报告里的敏感信息遮蔽，另存一份脱敏副本，原报告保持不变。'])
            add('结果', ['脱敏副本：%s' % result.get('redacted_path', ''),
                        '命中情况：%s' % count_text,
                        '原报告摘要：%s' % str(result.get('source_sha256', ''))[:16]])
            add('下一步', ['打开脱敏副本人工检查是否还有漏网信息，确认后再对外提供；处理记录不含被遮蔽的原文。'])
        return headline, sections

    # ---------- Git 快照 ----------
    if pid == 'git_snapshot' and action == 'create_snapshot':
        add('做了什么', ['把当前案件的关键文件做一次本机签名快照，记录版本与摘要（不自动上传、不上链）。'])
        add('结果', ['快照标识：%s' % str(result.get('commit', result.get('manifest_sha256', '')))[:20],
                    '清单摘要：%s' % str(result.get('manifest_sha256', ''))[:32]])
        add('下一步', ['需要交接时才用「导出区块链交接文件」；签名有效不代表已上链。',
                      '本机快照不能替代可信时间戳。'])
        return headline, sections

    if pid == 'git_snapshot' and action == 'verify_latest':
        valid = result.get('signature_valid') or result.get('signature_verified')
        add('做了什么', ['核验最新一次快照的签名与清单是否仍然匹配。'])
        add('结果', ['签名核验：%s' % ('通过' if valid else '未通过/无法确认')])
        add('下一步', ['核验通过只说明本机记录自洽，不等于第三方背书。'])
        return headline, sections

    if pid == 'git_snapshot' and action == 'anchor_payload':
        add('做了什么', ['导出一个可用于交接的文件，里面只有提交号和清单摘要，不含原始镜像。'])
        add('结果', ['交接文件：%s' % result.get('path', ''),
                    '发布范围：%s' % result.get('scope', '仅本地导出')])
        add('下一步', ['把交接文件交给接收方自行核验；本操作没有真正上链。'])
        return headline, sections

    # ---------- AI 助手 ----------
    if pid=='ai_assistant' and action=='tutor':
        add('学习问题',[result.get('question','')]);add('教学讲解',[result.get('answer','')]);add('说明',[result.get('note','')]);return '教学助手',sections
    if pid=='ai_assistant' and action=='learning_status':
        progress=result.get('progress',{})
        for lesson in result.get('lessons',[]):
            add(lesson['title'],['目标：'+lesson['goal'],'步骤：'+' → '.join(lesson['steps']),'验收：'+lesson['acceptance'],'思考题：'+lesson['question'],'用户自评：'+('已完成' if progress.get(lesson['id'],{}).get('completed') else '未标记完成')])
        add('说明',[result.get('note','')]);return '课程与学习进度',sections
    if pid=='ai_assistant' and action=='web_search':
        add('检索结果',['查询：'+result.get('query',''),f"找到{result.get('count',0)}条可展示参考，原始返回{result.get('received',0)}条。"])
        add('参考来源',[f"[{i.get('id','')}] {i.get('title','')}\n{i.get('url','')}\n{i.get('snippet','')}" for i in result.get('items',[])])
        add('说明',[result.get('note','')]);return '联网检索',sections
    if pid == 'ai_assistant' and action == 'test_connection':
        add('做了什么', ['向配置的模型接口发一个最小请求，确认地址和密钥是否可用。'])
        add('结果', ['连接状态：%s' % ('可用' if result.get('ok') or result.get('connected') else str(result.get('status', '未确认')))])
        add('模型与回复',[result.get('model',''),result.get('message',''),result.get('note','')])
        add('下一步', ['连接可用后再使用模型辅助功能；不要把敏感镜像整份发送给外部模型。'])
        return headline, sections

    if pid=='ai_assistant' and action=='prepare_context':
        add('整理结果',[f"本机资料包已生成，共{result.get('evidence_count',0)}项；尚未发送给模型。",result.get('path','')])
        add('来源编号',[f"[{r['id']}] {r['source']} · {r['locator']}" for r in result.get('sources',[])])
        scope=result.get('scope',{})
        add('处理范围',[f"正文字符{scope.get('used_text_chars',0)}；裁剪{scope.get('clipped_items',0)}项；超出上限{scope.get('omitted_items',0)}项。"])
        add('未纳入内容',[s.get('source','')+'：'+s.get('reason','') for s in result.get('skipped',[])])
        add('下一步',[result.get('note',''),'点“查看产物”预览资料；确认范围后填写问题并点击“证据问答”。'])
        return headline,sections
    if pid=='ai_assistant' and action=='evidence_qa':
        labels={'observation':'材料观察','inference':'分析推测','unknown':'待核查'}
        add('问题与模型',[result.get('question',''),'模型：'+str(result.get('model',''))])
        for kind,label in labels.items():
            add(label,[c['text']+' '+''.join('['+r+']' for r in c.get('evidence_ids',[])) for c in result.get('claims',[]) if c.get('category')==kind])
        add('引用来源',[f"[{r['id']}] {r['source']} · {r['locator']}\n片段：{r.get('excerpt','')}" for r in result.get('references',[])])
        add('建议核查',result.get('next_steps',[]));add('范围说明',[result.get('limitation','')])
        usage=result.get('usage',{})
        if usage:
            labels={'prompt_tokens':'输入词元','completion_tokens':'输出词元','total_tokens':'总词元'}
            add('调用统计',['，'.join(f'{labels.get(k,k)}：{v}' for k,v in usage.items())])
        add('记录位置',[result.get('path','')]);return headline,sections
    if pid=='ai_assistant' and action=='qa_history':
        add('问答记录',[f"共{result.get('count',0)}条，显示最近{result.get('shown',0)}条。"]+
            [f"{r.get('created','')} · {r.get('model','')}\n问题：{r.get('question','')}\n产物：{r.get('path','')}" for r in result.get('items',[])])
        add('说明',[result.get('note','')]);return headline,sections
    if pid=='ai_assistant' and action=='agent_analyze':
        trace=result.get('trace',[])
        names={'search_evidence':'文件查询','verify_case':'完整交付复核','get_timeline':'时间线','get_audit_log':'审计记录','get_analysis_context':'分析资料包','generate_report_draft':'模板报告'}
        add('代理回答',[result.get('answer','')])
        add('实际调用',[f"共{len(trace)}次工具调用。" if trace else '本轮未调用MCP工具，回答不属于实际工具核验。']+
            [f"{i}. {names.get(r.get('tool'),r.get('tool',''))}（{r.get('tool','')}） · {'失败' if r.get('is_error') else '完成'}"+(' · 返回内容已裁剪' if r.get('truncated') else '') for i,r in enumerate(trace,1)])
        add('底层工具记录（用于追溯）',[str(r.get('arguments',{}))+'\n'+str(r.get('result',''))[:3500] for r in trace])
        add('记录',[result.get('path',''),'模型解释需人工核实；以实际工具返回为准。']);return headline,sections
    if pid=='ai_assistant' and action=='report_draft':
        add('报告草稿',[result.get('text','')])
        add('来源索引',[str(r.get('source',''))+' · '+str(r.get('locator','')) for r in result.get('references',[])])
        add('记录与说明',[result.get('path',''),'模型草稿未签发，引用存在不表示事实成立。'])
        return headline, sections

    # ---------- 兜底 ----------
    add('做了什么', ['已执行：%s。' % name])
    add('结果', ['本次执行完成，返回信息如下：'] + ['  · %s：%s' % (k, v) for k, v in result.items()
                                            if k not in ('note',) and not isinstance(v, (list, dict))][:20])
    add('下一步', ['如需了解该功能的用途，请点插件中心的「查看说明书」。'])
    return headline, sections
