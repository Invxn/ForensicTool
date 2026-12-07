"""同案跨线程/进程写锁，不让一个案件的长哈希阻塞其他案件。"""
import threading
from contextlib import contextmanager
from pathlib import Path
from filelock import FileLock
_guard=threading.Lock();_locks={}
@contextmanager
def case_lock(path):
    path=Path(path).resolve();key=str(path)
    with _guard:
        if key not in _locks:_locks[key]=(threading.RLock(),FileLock(str(path/'.case-write.lock')))
        local,process=_locks[key]
    with local:
        if not path.is_dir():yield;return  # 非法/不存在案件仍由授权层拒绝，不创建目录
        with process.acquire(timeout=3600):yield
