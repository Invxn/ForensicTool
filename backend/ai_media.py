"""模型视觉/官方ASR与本地插件能力路由；鉴伪始终使用实际检测引擎。"""
import base64,json,hashlib,subprocess,tempfile,wave
from pathlib import Path
from urllib.parse import urlsplit

def capabilities(settings):
    official=urlsplit(settings.get('base_url','')).hostname=='api.deepseek.com'
    flash=settings.get('model') in ('deepseek-flash','deepseek-v4-flash','deepseek-v4-flash-vision-exp')
    vision=settings.get('supports_vision',official and flash)
    asr=settings.get('supports_asr',official)
    return dict(route=settings.get('media_mode','auto'),image_reading=bool(vision),speech_transcription_api=bool(official and asr),audio_authenticity_model=False,local_plugins=dict(ocr='media_transcribe/transcribe',asr='media_transcribe/transcribe',audio_authenticity='media_deepfake/detect'),note='语音转写与音频鉴伪是不同任务。')

def local(context,inode,task):
    from ai_control import invoke
    pid,action=('media_deepfake','detect') if task=='authenticity' else ('media_transcribe','transcribe')
    return dict(route='local_plugin',plugin=pid,**invoke(context,pid,action,dict(inodes=[inode])))

def analyze(context,inode,task):
    from ai_workbench import model_settings
    from ai_runtime import completion
    from plugin_support import scan_candidates
    from ai_control import check
    check(context,'core.write');settings=model_settings(context);caps=capabilities(settings)
    if task not in ('ocr','transcribe','authenticity'):raise ValueError('任务应为ocr、transcribe或authenticity')
    if task=='authenticity' or caps['route']=='local':return local(context,str(inode),task)
    if task=='ocr' and not caps['image_reading'] or task=='transcribe' and not caps['speech_transcription_api']:return local(context,str(inode),task)
    suffixes={'.png','.jpg','.jpeg','.webp','.gif'} if task=='ocr' else {'.wav','.mp3','.flac','.m4a','.ogg','.opus','.aac'}
    rows=scan_candidates(context,suffixes)['items'];row=next((r for r in rows if str(r['inode'])==str(inode)),None)
    if not row:raise ValueError('文件不是本次任务支持的普通文件')
    if row['size']>32*1024*1024:return local(context,str(inode),task)
    copy=Path(context.service.operate(context.case_id,context.actor,'export',inode=str(inode))['result'])
    try:
        if task=='ocr':
            from PIL import Image
            with Image.open(copy) as im:fmt=im.format.lower();im.verify()
            mime='image/'+('jpeg' if fmt in ('jpg','jpeg') else fmt)
            msg=completion(settings,[dict(role='system',content='提取图片可见文字，按阅读顺序输出文字，不推断图片未显示的事实。'),dict(role='user',content=[dict(type='text',text='识别这张图片中的文字，保留金额、日期、账号和表格关系。'),dict(type='image_url',image_url=dict(url='data:'+mime+';base64,'+base64.b64encode(copy.read_bytes()).decode()))])])
            result=dict(status='ok',engine=settings['model']+' / vision',segments=[dict(locator='第1页',text=msg['content'])])
        else:
            import httpx,imageio_ffmpeg
            with tempfile.TemporaryDirectory() as temp:
                pcm=Path(temp)/'speech.wav';run=subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-v','error','-i',str(copy),'-ac','1','-ar','16000','-c:a','pcm_s16le',str(pcm)],capture_output=True,timeout=90,creationflags=getattr(__import__('subprocess'),'CREATE_NO_WINDOW',0))
                if run.returncode:raise ValueError('ASR音频解码失败')
                with wave.open(str(pcm)) as w:duration=w.getnframes()/w.getframerate()
                if duration>120 or pcm.stat().st_size>8*1024*1024:return local(context,str(inode),task)
                with httpx.Client(trust_env=False,timeout=settings.get('timeout',90),follow_redirects=False) as client,pcm.open('rb') as source:
                    response=client.post('https://api.deepseek.com/v1/tools/asr',headers={'Authorization':'Bearer '+settings.get('api_key','')},files={'file':('speech.wav',source,'audio/wav')})
                if response.status_code!=200:raise ValueError('官方ASR返回HTTP '+str(response.status_code))
                data=response.json();text=str(data.get('text','')).strip()
                result=dict(status='ok' if text else 'empty',engine='DeepSeek ASR API',duration=duration,segments=[dict(locator='整段录音',text=text)] if text else [])
        result.update(route='model_api',source=row['path'],inode=str(inode),copy_sha256=hashlib.sha256(copy.read_bytes()).hexdigest())
        folder=context.service.case(context.case_id,context.actor).path/'plugin_outputs/ai_assistant';folder.mkdir(parents=True,exist_ok=True)
        import uuid
        path=folder/('media_'+uuid.uuid4().hex+'.json');path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8');result['path']=str(path)
        context.audit('AI媒体识别',task+'；'+row['path']+'；'+result['engine']);return result
    except Exception as exc:
        if caps['route']=='cloud':raise ValueError('模型媒体识别失败：'+type(exc).__name__+'；可切换自动或本地模式') from None
        result=local(context,str(inode),task);result['fallback_reason']='云端识别不可用，已使用本地插件：'+type(exc).__name__;return result
