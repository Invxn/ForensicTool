"""独立本机 Git 插件。仅在案件 versions 仓库工作，不修改全局 Git。"""
import hashlib,json,subprocess,uuid,os

def execute(context,action,args):
    from git_runtime import signed_snapshot,git_environment
    if action=='create_snapshot':return signed_snapshot(context.service,context.case_id,context.actor)
    with context.service.case_lock(context.case_id):
        case=context.service.case(context.case_id,context.actor);repo=case.path/'versions'
        if not (repo/'.git').is_dir():raise ValueError('尚未创建签名快照')
        def git(*params):
            result=subprocess.run(['git','-C',str(repo),*params],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=30,env=git_environment(),creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if result.returncode:raise ValueError('Git 操作未通过：'+result.stderr[:1000])
            return result.stdout.strip()
        if action=='history':
            history=git('log','--format=%H%x09%aI%x09%s');items=[]
            for line in history.splitlines():
                fields=line.split('\t',2)
                if len(fields)==3:items.append(dict(commit=fields[0],time=fields[1],subject=fields[2],status='completed'))
            return {'history':history,'items':items,'count':len(items),'note':'本机全部提交记录，未推送远程仓库'}
        commit=git('rev-parse','HEAD');git('verify-commit',commit)
        # Git show 的换行与 strip 不作为摘要来源，直接获取 blob 的原始字节。
        raw=subprocess.run(['git','-C',str(repo),'show','HEAD:manifest.json'],capture_output=True,check=True,timeout=30,env=git_environment(),creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)).stdout
        digest=hashlib.sha256(raw).hexdigest()
        if (repo/'manifest.json').read_bytes()!=raw:raise ValueError('工作区清单已偏离已签名版本')
        result={'commit':commit,'manifest_sha256':digest,'signature_valid':True,'anchored':False,
            'note':'核验的是已提交快照；不代表当前案件材料仍与快照一致，请另行执行交付复核。'}
        if action=='verify_latest':return result
        if action=='anchor_payload':
            payload=dict(schema='forensictool.anchor.v1',git_commit=commit,manifest_sha256=digest,
                signature_verified=True,scope='仅提交号和摘要；不包含镜像、案情、身份或密钥',anchored=False)
            path=case.path/'reports'/('anchor_handoff_'+uuid.uuid4().hex[:8]+'.json')
            path.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
            return dict(payload,path=str(path),note='这是交接文件，不是链上交易回执。未来链插件可读取后调用自己的发布动作。')
        raise ValueError('未知 Git 插件动作')
