"""RawNetLite 全段语音鉴伪推理适配器（独立命令行工具）。

仅供 media_deepfake 插件以子进程方式调用：输入一个音频文件，输出一行 JSON。
设计边界：
- 不读取案件目录、不写审计、不联网；只做音频到模型分数的推理。
- 输出是概率性提示，不是鉴定结论；字段 requires_human_review 恒为 true。
- 依赖torch；FFmpeg将常见音频解码为PCM WAV，逐窗读取。缺失/异常返回结构化status。

用法：
  python rawdetect.py --audio <path.wav> [--model rawnet_lite] [--weights-dir <dir>] [--threshold 0.5]

返回 JSON（stdout 单行）：
  {"status":"ok","score":0.83,"verdict":"疑似伪造","model":"rawnet_lite",
   "model_sha256":"...","audio_sha256":"...","threshold":0.5,
   "requires_human_review":true,"method":"...","limitation":"..."}
  status 还可能为 needs_engine / error / bad_audio / unsupported_audio。
"""
import argparse
import hashlib
import json
import struct
import sys
import wave
import subprocess,os
from pathlib import Path

SUPPORTED_SUFFIX = {'.wav', '.flac', '.mp3', '.m4a', '.ogg', '.aac', '.opus'}
MODEL_NAMES = {
    'rawnet_lite', 'cross_domain_rawnet_lite', 'cross_domain_focal_rawnet_lite',
    'triple_cross_domain_focal_rawnet_lite', 'augmented_triple_cross_domain_focal_rawnet_lite',
    'finetuned_for_rerecorded',
}
TARGET_SR = 16000
TARGET_SAMPLES = TARGET_SR * 3  # 3 秒


def _sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def _base(status, **extra):
    payload = {
        'status': status,
        'requires_human_review': True,
        'method': 'RawNetLite 原始波形检测（IJCNN 2025，Di Pierno 等）',
        'limitation': '概率性提示；训练域为 FakeOrReal/ASVspoof2021/CodecFake，'
                      '对未见生成器泛化有限，不能作为鉴定结论',
    }
    payload.update(extra)
    return payload


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--audio', required=True)
    parser.add_argument('--model', default='rawnet_lite')
    parser.add_argument('--weights-dir', default='')
    parser.add_argument('--threshold', type=float, default=0.5)
    args = parser.parse_args()

    audio = Path(args.audio)
    if not audio.is_file() or audio.suffix.lower() not in SUPPORTED_SUFFIX:
        print(json.dumps(_base('bad_audio', reason='音频文件不存在或后缀不受支持'), ensure_ascii=False))
        return 0
    if args.model not in MODEL_NAMES:
        print(json.dumps(_base('error', reason='未知模型名'), ensure_ascii=False))
        return 0
    if not 0.0 < args.threshold < 1.0:
        print(json.dumps(_base('error', reason='阈值须在 0 与 1 之间'), ensure_ascii=False))
        return 0

    engine_dir = Path(__file__).resolve().parent.parent.parent / 'models' / 'rawnetlite'
    weights_dir = Path(args.weights_dir) if args.weights_dir else (engine_dir / 'weights')
    weight = weights_dir / (args.model + '.pt')
    if not weight.is_file():
        print(json.dumps(_base('needs_engine', reason='未找到模型权重：%s' % weight.name), ensure_ascii=False))
        return 0

    try:
        import torch
    except ImportError as exc:
        print(json.dumps(_base('needs_engine', reason='未安装 torch：%s' % str(exc)[:120]), ensure_ascii=False))
        return 0

    try:
        # 流式解码到临时PCM，逐窗推理，包含不足3秒的尾窗；内存不随录音长度增长。
        import tempfile,imageio_ffmpeg
        temporary=tempfile.TemporaryDirectory();decoded=Path(temporary.name)/'audio.wav'
        result=subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-v','error','-i',str(audio),'-ac','1','-ar','16000','-c:a','pcm_s16le',str(decoded)],capture_output=True,timeout=300,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if result.returncode:raise ValueError('FFmpeg解码失败')
        stream=wave.open(str(decoded),'rb');duration=stream.getnframes()/16000;sr=16000
        if duration<=0:raise ValueError('音频为空')
    except Exception as exc:
        print(json.dumps(_base('unsupported_audio',reason='音频解码失败：'+str(exc)[:160]),ensure_ascii=False));return 0
    try:
        import torch as _torch
        _torch.set_num_threads(min(4,os.cpu_count() or 1))
        sys.path.insert(0, str(engine_dir))
        from RawNetLite import RawNetLite  # noqa: E402

        model = RawNetLite()
        state = _torch.load(str(weight), map_location='cpu', weights_only=True)
        model.load_state_dict(state)
        model.eval()
        scores = []
        with _torch.no_grad():
            window_details=[];offset=0
            while True:
                block=stream.readframes(TARGET_SAMPLES)
                if not block:break
                values=[v/32768.0 for v in struct.unpack('<%dh'%(len(block)//2),block)]
                actual=len(values);peak=max((abs(v) for v in values),default=0)
                if peak:values=[v/peak for v in values]
                values += [0.0]*(TARGET_SAMPLES-actual)
                tensor=_torch.tensor([values],dtype=_torch.float32).unsqueeze(0)
                score_item=float(model(tensor).squeeze());scores.append(score_item)
                window_details.append(dict(start=offset/16000,end=(offset+actual)/16000,score=round(score_item,6)));offset+=actual
        score = sum(scores) / len(scores)
        verdict = '疑似伪造' if score >= args.threshold else '未发现明显伪造痕迹'
        print(json.dumps(_base('ok', score=round(score, 6), verdict=verdict,
                               model=args.model, model_sha256=_sha(weight),
                               audio_sha256=_sha(audio), threshold=args.threshold,
                               sample_rate=sr,windows=len(scores),duration_seconds=duration,covered_seconds=offset/16000,full_coverage=True,window_details=window_details,max_score=round(max(scores),6),coverage='全段连续窗口覆盖，含尾窗；覆盖时长%.2f/%.2f秒'%(offset/16000,duration)), ensure_ascii=False))
    except Exception as exc:
        print(json.dumps(_base('error', reason='推理失败：%s' % str(exc)[:200]), ensure_ascii=False))
    finally:
        stream.close();temporary.cleanup()
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    main()
