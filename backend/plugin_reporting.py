"""案件内插件执行留痕与报告附录；直接收录实际记录，不依赖模型复述。"""
import hashlib,html,json,time,uuid,subprocess
from pathlib import Path

NAMES={'media_transcribe':'OCR与语音转写','media_deepfake':'音视频鉴伪','browser_traces':'浏览器痕迹','report_redact':'报告脱敏','git_snapshot':'签名快照','ai_assistant':'AI案件助手'}
STATUS={'ok':'完成','completed':'完成','running':'执行中','failed':'失败','error':'失败','empty':'未识别到内容','needs_engine':'未配置引擎','skipped':'跳过'}
LABELS={'source':'来源','inode':'文件标识','time':'时间 UTC','status':'状态','engine':'引擎','score':'模型伪造分数','max_score':'最高窗口分数','threshold':'判定阈值','duration_seconds':'媒体时长（秒）','covered_seconds':'检测覆盖（秒）','coverage':'覆盖方式','full_coverage':'完整覆盖','verdict':'检测提示','reason':'说明','copy_sha256':'来源副本 SHA-256','model_sha256':'模型 SHA-256','text_path':'识别文字文件','human_review':'人工复核','counts':'脱敏命中数','redacted_path':'脱敏副本','url':'网址','host':'域名','target_path':'下载位置','risk':'风险','locator':'定位','policy':'脱敏策略'}
SECRET={'api_key','apikey','authorization','password','secret','access_token','refresh_token','token','private_key','encrypted_key'}

def clean(value):
    if isinstance(value,dict):return {str(k):('[已隐藏]' if str(k).lower() in SECRET or str(k).lower().endswith(('_api_key','_password','_secret')) else clean(v)) for k,v in value.items()}
    if isinstance(value,list):return [clean(v) for v in value]
    return value

def write_run(case,record):
    """每次插件操作独立文件，失败同样记录；不读取或保存用户设置和调用密钥。"""
    base=case.path/'plugin_outputs'/'_usage';base.mkdir(parents=True,exist_ok=True)
    if base.is_symlink() or not base.resolve().is_relative_to(case.path.resolve()):raise ValueError('插件记录目录越界')
    path=base/(record['id']+'.json');tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(clean(record),ensure_ascii=False,indent=2),encoding='utf8');tmp.replace(path)
    return path,hashlib.sha256(path.read_bytes()).hexdigest()

def begin(case,pid,action,actor,version):
    row=dict(id=uuid.uuid4().hex,plugin=pid,version=version,action=action,operator=actor,time=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),status='running')
    write_run(case,row);return row

def _read(path):
    return json.loads(path.read_text(encoding='utf8'))

def snapshot(case):
    """只遍历当前案件的插件产物与审计；卸载或禁用插件不影响既有结果收录。"""
    root=case.path.resolve();base=root/'plugin_outputs';issues=[];runs=[];groups={};artifacts=[]
    if base.is_dir() and not base.is_symlink():
        for path in sorted(base.rglob('*')):
            if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root):continue
            if any(p.is_symlink() for p in path.parents if p!=root and p.is_relative_to(root)):continue
            rel=path.relative_to(root).as_posix()
            if path.suffix=='.tmp':continue
            artifacts.append(dict(path=rel,bytes=path.stat().st_size,sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
            if path.parent.name=='_usage' and path.suffix=='.json':
                try:
                    r=clean(_read(path));payload=r.pop('result',{})
                    r['result_fields']=list(payload) if isinstance(payload,dict) else []
                    r['result_file']=rel;r['result_sha256']=artifacts[-1]['sha256']
                    runs.append(r)
                except (ValueError,OSError):issues.append('执行记录无法读取：'+rel)
        for pid,filename in [('media_transcribe','transcripts.json'),('media_deepfake','verdicts.json'),('browser_traces','findings.json'),('report_redact','history.json')]:
            p=base/pid/filename
            if not p.is_file() or not p.resolve().is_relative_to(root) or p.is_symlink():continue
            try:
                rows=_read(p)
                if isinstance(rows,list):groups[pid]=clean(rows)
                else:issues.append('结果格式异常：'+str(p.relative_to(root)))
            except (ValueError,OSError):issues.append('结果无法读取：'+str(p.relative_to(root)))
    audit=[dict(r) for r in case.audit_rows() if r.get('action') in ('插件调用','插件完成','插件失败')]
    # 旧版本签名快照不在 plugin_outputs 中，仍纳入当前报告；不读取仓库配置或签名私钥。
    repo=root/'versions';manifest=repo/'manifest.json'
    if manifest.is_file() and not repo.is_symlink() and not manifest.is_symlink():
        artifacts.append(dict(path='versions/manifest.json',bytes=manifest.stat().st_size,sha256=hashlib.sha256(manifest.read_bytes()).hexdigest()))
        try:
            from git_runtime import git_environment
            output=subprocess.run(['git','--no-pager','-C',str(repo),'log','--no-show-signature','--format=%H%x09%aI%x09%s'],capture_output=True,text=True,encoding='utf8',errors='replace',timeout=15,env=git_environment(),creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if output.returncode:raise ValueError('历史读取失败')
            groups['git_snapshot']=[dict(zip(('commit','time','subject'),line.split('\t',2))) for line in output.stdout.splitlines() if len(line.split('\t',2))==3]
        except (OSError,ValueError,subprocess.TimeoutExpired):issues.append('签名快照历史无法读取；已保存当前清单摘要。')
    ai=base/'ai_assistant'
    if ai.is_dir() and not ai.is_symlink():
        rows=[]
        for pattern in ('answer_*.json','lesson_*.json'):
            for path in sorted(ai.glob(pattern)):
                if path.is_symlink() or not path.resolve().is_relative_to(root):continue
                try:rows.append(clean(_read(path)))
                except (ValueError,OSError):issues.append('AI记录无法读取：'+str(path.relative_to(root)))
        if rows:groups['ai_assistant']=rows
    runs.sort(key=lambda r:(r.get('time',''),r.get('id','')))
    return dict(schema_version=1,captured_at=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),case_id=root.name,records=groups,runs=runs,audit=audit,artifacts=artifacts,issues=issues)

def record_text(row,pid):
    lines=[]
    keys=('source','time','status','engine','score','max_score','threshold','duration_seconds','covered_seconds','coverage','full_coverage','verdict','reason','copy_sha256','model_sha256','url','host','target_path','risk','locator','counts','policy','redacted_path','human_review','text_path')
    for k in keys:
        v=row.get(k)
        if v is None or v=='':continue
        if k=='status':v=STATUS.get(v,v)
        if k=='human_review' and isinstance(v,dict):v='结论 '+str(v.get('verdict',''))+'；复核人 '+str(v.get('reviewer',''))+'；时间 '+str(v.get('time',''))+'；说明 '+str(v.get('note',''))
        if k=='counts' and isinstance(v,dict):v='；'.join({'phone':'手机号','email':'邮箱','id_card':'身份证号','bank_account':'银行卡号','account':'账号'}.get(a,a)+' '+str(b)+' 处' for a,b in v.items())
        if isinstance(v,(dict,list)):v=json.dumps(v,ensure_ascii=False)
        if isinstance(v,bool):v='是' if v else '否'
        lines.append(LABELS.get(k,k)+'：'+str(v))
    if row.get('segments'):
        lines.append('识别文字（全文）：')
        for s in row['segments']:lines.append('〔'+str(s.get('locator','未细分定位'))+'〕'+str(s.get('text','')))
    if row.get('window_details'):
        lines.append('逐窗口检测：')
        for w in row['window_details']:lines.append(str(w.get('start','—'))+' 至 '+str(w.get('end','—'))+' 秒；分数 '+str(w.get('score','—')))
    if pid=='git_snapshot':lines+=['提交号：'+str(row.get('commit','')),'说明：'+str(row.get('subject',''))]
    if pid=='ai_assistant':
        lines+=['问题：'+str(row.get('question','')),'模型：'+str(row.get('model',''))]
        if row.get('answer'):lines.append('回答：'+str(row['answer']))
        for claim in row.get('claims',[]):lines.append(str(claim.get('text',''))+'；依据：'+', '.join(claim.get('evidence_ids',[])))
        for ref in row.get('references',[]):lines.append('来源：'+str(ref.get('source',''))+'；'+str(ref.get('locator','')))
    return '\n'.join(lines)

def markdown(data):
    lines=['## 插件使用与结果汇总','', '记录截至：'+data['captured_at']+'。完整执行返回、来源与文件摘要随同名插件快照保存。','']
    for pid,rows in data['records'].items():
        lines+=['### '+NAMES.get(pid,pid)+'（'+str(len(rows))+'条）','']
        for i,row in enumerate(rows,1):lines+=['#### 记录 '+str(i)+' · '+str(row.get('source',row.get('id',''))),'',record_text(row,pid),'']
    lines+=['### 插件操作记录','', '|时间 UTC|操作者|插件|动作|结果|','|---|---|---|---|---|']
    def cell(v):return str(v).replace('|','／').replace('\n',' ')
    for row in data['runs']:lines.append('|'+ '|'.join(cell(v) for v in (row.get('time',''),row.get('operator',''),NAMES.get(row.get('plugin'),row.get('plugin','')),row.get('action_label',row.get('action','')),STATUS.get(row.get('status'),row.get('status',''))))+ '|')
    for row in data['runs']:lines.append('- '+NAMES.get(row.get('plugin'),row.get('plugin',''))+' / '+row.get('action','')+'：完整返回 '+row.get('result_file','')+'；摘要 '+row.get('result_sha256',''))
    if data['audit']:
        lines+=['','### 插件审计记录','']
        for r in data['audit']:lines.append('- '+str(r.get('time',''))+' · '+str(r.get('action',''))+' · '+str(r.get('result','')))
    lines+=['','### 插件成果清单','']
    for a in data['artifacts']:lines.append('- '+a['path']+'；'+str(a['bytes'])+'字节；SHA-256：'+a['sha256'])
    for issue in data['issues']:lines.append('- 记录异常：'+issue)
    return '\n'.join(lines)

def html_appendix(data):
    e=lambda v:html.escape(str(v),quote=True)
    blocks=['<h2>插件使用与结果汇总</h2><p>记录截至 '+e(data['captured_at'])+'；以下内容直接取自案件保存记录。</p>']
    for pid,rows in data['records'].items():
        blocks.append('<h3>'+e(NAMES.get(pid,pid))+' · '+str(len(rows))+' 条</h3>')
        for i,row in enumerate(rows,1):blocks.append('<details open><summary>'+str(i)+'. '+e(row.get('source',row.get('id','记录')))+'</summary><pre>'+e(record_text(row,pid))+'</pre></details>')
    blocks.append('<h3>插件操作记录</h3><table><tr><th>时间 UTC</th><th>操作者</th><th>插件 / 动作</th><th>结果</th></tr>')
    for r in data['runs']:blocks.append('<tr>'+''.join('<td>'+e(v)+'</td>' for v in (r.get('time',''),r.get('operator',''),NAMES.get(r.get('plugin'),r.get('plugin',''))+' / '+r.get('action_label',r.get('action','')),STATUS.get(r.get('status'),r.get('status',''))))+'</tr>')
    blocks.append('</table><details><summary>完整插件审计与成果目录</summary><pre>'+e('\n'.join(str(r.get('time',''))+' '+str(r.get('action',''))+' '+str(r.get('result','')) for r in data['audit']))+'</pre><ul>')
    for a in data['artifacts']:blocks.append('<li>'+e(a['path'])+' · '+str(a['bytes'])+' 字节 · SHA-256 '+e(a['sha256'])+'</li>')
    blocks.append('</ul></details>')
    for issue in data['issues']:blocks.append('<p>'+e(issue)+'</p>')
    return ''.join(blocks)

def save_snapshot(case,out):
    data=snapshot(case);path=Path(out).with_name(Path(out).stem+'_plugins.json')
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
    return data,path
