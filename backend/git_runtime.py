"""Git 自带插件签名实现；核心保留兼容委托入口。"""
import hashlib,subprocess,os
from legacy_core import now,canonical

def git_environment():
    """案件仓库使用自身配置，不继承启动器残缺的命令行配置或其他仓库指针。"""
    excluded={'GIT_CONFIG_COUNT','GIT_CONFIG_PARAMETERS','GIT_DIR','GIT_WORK_TREE','GIT_INDEX_FILE','GIT_COMMON_DIR','GIT_OBJECT_DIRECTORY','GIT_ALTERNATE_OBJECT_DIRECTORIES'}
    return {k:v for k,v in os.environ.items() if k not in excluded and not k.startswith(('GIT_CONFIG_KEY_','GIT_CONFIG_VALUE_'))}

def signed_snapshot(service,cid,actor):
    with service.case_lock(cid):
        c=service.case(cid,actor); review=c.review_case()
        if not review['valid']: raise ValueError('交付复核未通过，不能发布快照')
        with service.db() as db:
            clues=[dict(r) for r in db.execute('SELECT * FROM clues WHERE case_id=? ORDER BY id',(cid,))]
            links=[dict(r) for r in db.execute('SELECT * FROM links WHERE left_id=? OR right_id=? ORDER BY id',(cid,cid))]
        # Git 仅保存清单和关系，不保存镜像、媒体或共享数据库。
        data=dict(case_id=cid,created=now(),evidence=c.meta['evidence'],exports=c.meta['exports'],clues=clues,links=links,
            audit_sha256=hashlib.sha256((c.path/'audit.jsonl').read_bytes()).hexdigest())
        repo=c.path/'versions'; repo.mkdir(exist_ok=True)
        def git(*args):
            result=subprocess.run(['git','-C',str(repo),*args],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=60,env=git_environment(),creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if result.returncode:raise RuntimeError('Git '+args[0]+' 失败：'+result.stderr[:1500])
            return result.stdout.strip()
        if not (repo/'.git').exists(): git('init')
        # 应用专用演示签名，独立于用户全局 Git 配置；不冒充司法身份签名。
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives import serialization
        keys=service.root.parent/'signing';keys.mkdir(exist_ok=True)
        private=keys/'application_ed25519';public=keys/'application_ed25519.pub'
        if not private.exists():
            key=Ed25519PrivateKey.generate()
            private.write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.OpenSSH,serialization.NoEncryption()))
            public.write_bytes(key.public_key().public_bytes(serialization.Encoding.OpenSSH,serialization.PublicFormat.OpenSSH))
        allowed=keys/'allowed_signers'
        allowed.write_text('forensictool@local '+public.read_text(encoding='utf-8')+'\n',encoding='utf-8')
        git('config','user.name','ForensicTool local application')
        git('config','user.email','forensictool@local')
        git('config','gpg.format','ssh');git('config','user.signingkey',str(private))
        git('config','gpg.ssh.allowedSignersFile',str(allowed))
        (repo/'manifest.json').write_text(canonical(data),encoding='utf-8')
        git('add','manifest.json')
        # 使用部署者配置的签名身份；签名失败必须报错，不降级成已签名。
        git('commit','-S','-m','Case reviewed snapshot')
        commit=git('rev-parse','HEAD'); git('verify-commit',commit)
        return {'commit':commit,'manifest_sha256':hashlib.sha256((repo/'manifest.json').read_bytes()).hexdigest(),'anchored':False,'signer':'应用本地演示密钥，非个人身份认证'}
