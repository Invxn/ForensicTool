"""扩展镜像读取成本测试：FAT16 有效文件系统不变，尾部填零增加镜像体积。"""
import sys,tempfile,json,time,statistics,tracemalloc
from pathlib import Path
BASE=Path(__file__).resolve().parents[1];WS=BASE.parents[1]
sys.path.insert(0,str(BASE/'backend'));sys.path.insert(0,str(BASE/'tools'))
from service import Service
from make_demo import make
results=[]
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp);image=make(root/'evidence')
    for mib in [16,256,1024]:
        with image.open('r+b') as stream:stream.truncate(mib*1024*1024)
        s=Service(root/f'cases_{mib}',BASE/'vendor/sleuthkit-4.15.0-win32/bin');cid=s.create('SCALE','bench','合成扩展镜像')
        load=s.operate(cid,'bench','load',image=str(image))
        tracemalloc.start();index=s.operate(cid,'bench','index');peak=tracemalloc.get_traced_memory()[1];tracemalloc.stop()
        times=[]
        for _ in range(7):
            start=time.perf_counter();s.files(cid,'bench');times.append(time.perf_counter()-start)
        results.append(dict(image_mib=mib,load_seconds=load['seconds'],index_seconds=index['seconds'],query_median_ms=statistics.median(times)*1000,python_index_peak_bytes=peak))
data={'results':results,'scope':'同样4个有效普通文件，增加尾部空白以测镜像读取成本，不代表大目录或真实案件性能；峰值仅Python分配，不含TSK进程和系统缓存。'}
(BASE/'docs/benchmark-large.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(data,ensure_ascii=False,indent=2))
