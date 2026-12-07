"""固定内存的双缓冲SHA-256；重叠读取与计算，不改变摘要算法或读取范围。"""
import hashlib
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BLOCK = 4 * 1024 * 1024
PIPELINE_THRESHOLD = 32 * 1024 * 1024


def digest_stream(source, total, progress, cancelled, *, pipeline=True):
    """只有一个预读任务，至多保留当前块和下一块；异常/取消也等待读线程退出。"""
    digest = hashlib.sha256()
    done = 0
    last = 0.0

    def consume(block):
        nonlocal done, last
        cancelled()
        digest.update(block)
        done += len(block)
        stamp = time.monotonic()
        if stamp - last > .15 or done >= total:
            progress(done, total)
            last = stamp

    if pipeline and total >= PIPELINE_THRESHOLD:
        # OpenSSL update与文件读取均可释放GIL，单个预读线程隐藏部分I/O等待。
        # 不并行拆分SHA-256，也不以抽样或分块摘要代替完整源摘要。
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix='evidence-read') as reader:
            pending = reader.submit(source.read, BLOCK)
            while True:
                cancelled()
                block = pending.result()
                if not block:
                    break
                pending = reader.submit(source.read, BLOCK)
                consume(block)
    else:
        for block in iter(lambda: source.read(BLOCK), b''):
            consume(block)
    cancelled()
    progress(done, total)
    return digest.hexdigest()


def sha256_file(path, progress, cancelled):
    path = Path(path)
    total = path.stat().st_size
    progress(0, total)
    # 无额外Python文件缓冲，块大小固定；正常读取完整文件直至EOF。
    with path.open('rb', buffering=0) as source:
        return digest_stream(source, total, progress, cancelled)
