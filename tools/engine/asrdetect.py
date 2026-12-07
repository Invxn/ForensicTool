"""本地Whisper tiny / CPU int8语音转写，无下载、无云端调用。"""
import argparse,json,sys,hashlib
from pathlib import Path

def transcribe(audio,model=None):
    model=Path(model or Path(__file__).resolve().parents[2]/'models/faster-whisper-tiny')
    if not (model/'model.bin').is_file():return dict(status='needs_engine',reason='本地Whisper tiny模型缺失',segments=[])
    try:
        from faster_whisper import WhisperModel
        engine=WhisperModel(str(model),device='cpu',compute_type='int8',cpu_threads=4,num_workers=1,local_files_only=True)
        segments,info=engine.transcribe(str(audio),beam_size=3,vad_filter=True,condition_on_previous_text=False)
        rows=[dict(locator='%.2f—%.2f秒'%(s.start,s.end),start=round(s.start,3),end=round(s.end,3),text=s.text.strip()) for s in segments if s.text.strip()]
        return dict(status='ok' if rows else 'empty',engine='faster-whisper tiny / CPU int8',language=info.language,duration=info.duration,segments=rows,reason='' if rows else '未检测到可识别语音')
    except ImportError:return dict(status='needs_engine',reason='缺少faster-whisper依赖',segments=[])
    except Exception as e:return dict(status='error',reason='本地ASR失败：'+str(e)[:200],segments=[])

if __name__=='__main__':
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')

    p=argparse.ArgumentParser();p.add_argument('--audio',required=True);p.add_argument('--model',default='');a=p.parse_args()
    print(json.dumps(transcribe(a.audio,a.model or None),ensure_ascii=False))
