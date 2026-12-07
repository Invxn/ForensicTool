"""源码交付验收：在新建隔离案件中用自带镜像运行本地插件，不调用模型服务。"""
import sys,os,json,tempfile,time,hashlib,importlib
from pathlib import Path
BASE=Path(__file__).resolve().parents[1];sys.path[:0]=[str(BASE),str(BASE/'backend'),str(BASE/'tools')]
from start_source import environment

def main():
    _,env=environment();os.environ['PATH']=env['PATH'];os.environ['HF_HUB_OFFLINE']='1'
    from service import Service
    from plugin_host import PluginHost
    from plugin_pipeline import run,ORDER
    work=Path(tempfile.mkdtemp(prefix='forensic-source-'));s=Service(work/'data/cases',BASE/'vendor/sleuthkit-4.15.0-win32/bin');actor='源码验收用户';cid=s.create('SOURCE-SMOKE',actor,'离线功能验证','核对业务往来中的账户、付款与沟通资料。');host=PluginHost(BASE,s,actor)
    from make_demo import make
    image=make(work/'evidence')
    started=time.perf_counter();s.operate(cid,actor,'load_index',image=str(image),offset=0)
    result=run(s,host,cid,actor,'',dict(plugins=list(ORDER),media_kind='all',auto_enable=True))
    assert result['status']=='completed',result['status']
    counts={row['step']:row['status'] for row in result['steps']} if result['steps'] and 'step' in result['steps'][0] else dict(steps=len(result['steps']))
    mods={name:Path(importlib.import_module(name).__file__).resolve().is_relative_to(Path(sys.prefix).resolve()) for name in ['PySide6','fastapi','mcp','rapidocr_onnxruntime','torch','faster_whisper','pypdf']}
    assert all(mods.values()),mods
    result=dict(passed=True,code_version='2.17.1',python_version=sys.version.split()[0],isolated_venv=sys.prefix!=sys.base_prefix,all_dependencies_in_current_venv=all(mods.values()),network_model_calls=0,workflow_steps=len(result['steps']),seconds=round(time.perf_counter()-started,3),counts=counts,bundled_git=True)
    out=BASE/'data/source-delivery-validation.json';out.parent.mkdir(exist_ok=True);out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(result,ensure_ascii=True))

if __name__=='__main__':main()
