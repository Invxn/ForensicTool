"""比较完整校验浏览与已建索引查询，不作同等完整性服务的速度比较。"""
import sys,tempfile,time,json,statistics,platform
from pathlib import Path
BASE=Path(__file__).resolve().parents[1]; WS=BASE.parents[1]
sys.path.insert(0,str(BASE/'backend'));sys.path.insert(0,str(BASE/'tools'))
from service import Service
from make_demo import make
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp); image=make(root/'evidence'); s=Service(root/'cases',BASE/'vendor/sleuthkit-4.15.0-win32/bin')
    cid=s.create('BENCH','benchmark','合成镜像');s.operate(cid,'benchmark','load',image=str(image));s.operate(cid,'benchmark','index')
    c=s.case(cid,'benchmark');c.browse();s.files(cid,'benchmark')
    strict=[];indexed=[]
    for _ in range(7):
        start=time.perf_counter();old=c.browse();strict.append(time.perf_counter()-start)
        start=time.perf_counter();new=s.files(cid,'benchmark')['items'];indexed.append(time.perf_counter()-start)
        assert sorted(r['path'] for r in old)==sorted(r['path'] for r in new)
    result={'platform':platform.platform(),'image_bytes':image.stat().st_size,'repeats':7,'warmup':1,
        'strict_browse_seconds':strict,'index_query_seconds':indexed,'strict_median_ms':statistics.median(strict)*1000,
        'index_median_ms':statistics.median(indexed)*1000,'scope':'完整哈希校验加TSK浏览 与 已建索引查询；两者完整性保证不同，不能推断总体取证速度或大镜像表现'}
    (BASE/'docs/benchmark.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))
