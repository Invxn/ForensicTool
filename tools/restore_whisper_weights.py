"""按源码随附的来源与 SHA-256 恢复第三方 Whisper 权重；默认下载，也支持本地文件。"""
import argparse,hashlib,json,shutil,urllib.request
from pathlib import Path

def main():
    p=argparse.ArgumentParser();p.add_argument('--from-file',type=Path);args=p.parse_args()
    root=Path(__file__).resolve().parents[1]/'models/faster-whisper-tiny';info=json.loads((root/'source.json').read_text(encoding='utf8'));record=next(r for r in info['files'] if r['file']=='model.bin');target=root/'model.bin';tmp=root/'model.bin.download'
    def valid(path):
        if not path.is_file() or path.stat().st_size!=record['bytes']:return False
        h=hashlib.sha256()
        with path.open('rb') as f:
            for block in iter(lambda:f.read(1<<20),b''):h.update(block)
        return h.hexdigest()==record['sha256']
    if valid(target):print('Whisper 权重已存在且校验通过。');return
    if target.exists():raise ValueError('已有同名权重校验未通过，请先保留并检查，程序不会覆盖。')
    if args.from_file:shutil.copyfile(args.from_file,tmp)
    else:
        url=info['source'].rstrip('/')+'/resolve/main/model.bin'
        with urllib.request.urlopen(url,timeout=60) as r,tmp.open('wb') as f:shutil.copyfileobj(r,f)
    if not valid(tmp):tmp.unlink(missing_ok=True);raise ValueError('下载或复制的权重与课程源码记录不一致，未安装。')
    tmp.replace(target);print('Whisper 权重恢复完成，SHA-256 校验通过。')

if __name__=='__main__':main()
