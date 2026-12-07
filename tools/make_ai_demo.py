"""制作可重复的离线AI演示检材；全部内容为合成样本，不访问真实用户资料。"""
import io,math,sqlite3,struct,subprocess,wave,zipfile
from pathlib import Path

def make(destination,filler=0):
    from PIL import Image,ImageDraw,ImageFont
    import imageio_ffmpeg
    out=Path(destination);out.mkdir(parents=True,exist_ok=True)
    readme='合成取证演示样本\n本机用户 0000000000000\n材料用于展示线索分析，不代表真实案件。\n请结合CHAT.TXT、PAYMENT.CSV、NOTE.DOCX核查，区分记录内容与事实认定。\n'
    chat='合成聊天记录\n2026-11-01 10:00 对方：我是主管，刚才语音已确认，先转5000元。\n2026-11-01 10:02 员工：我会通过公司通讯录回拨确认。\n2026-11-01 10:05 员工：回拨未接通，暂未付款。\n无法仅凭聊天文字确定语音真伪或是否发生转账。\n'
    payment='record_id,time,amount,status\nSIM001,2026-11-01T10:06:00,5000,pending\n'
    im=Image.new('RGB',(1400,360),'white');d=ImageDraw.Draw(im);font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',36)
    for y,text in [(25,'合成演示材料：语音确认后要求转账5000元'),(105,'操作人 本机用户 0000000000000'),(185,'联系邮箱 student@example.org'),(265,'示例号码 13812345678（测试文字）')]:d.text((22,y),text,font=font,fill='black')
    im.save(out/'NOTICE.PNG')
    # 正弦音只验证解码与推理链路，不是语音鉴伪准确率样本。
    with wave.open(str(out/'SAMPLE.WAV'),'wb') as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000)
        w.writeframes(b''.join(struct.pack('<h',int(8000*math.sin(2*math.pi*220*i/16000))) for i in range(48000)))
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-y','-v','error','-i',str(out/'SAMPLE.WAV'),str(out/'SAMPLE.MP3')],check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    hist=out/'History';hist.unlink(missing_ok=True)
    with sqlite3.connect(hist) as db:
        db.execute('CREATE TABLE urls(id INTEGER,url TEXT,title TEXT,last_visit_time INT)')
        db.execute('INSERT INTO urls VALUES(1,?,?,?)',('https://example.org/voice-check','合成：语音回拨核查说明',13438188000000000))
    doc=io.BytesIO()
    with zipfile.ZipFile(doc,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="xml" ContentType="application/xml"/></Types>')
        z.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>合成核查笔记：声音相似不能直接证明身份。转账状态为pending，不能表述为损失5000元。后续应核对原始录音、回拨记录和支付流水。</w:t></w:r></w:p></w:body></w:document>')
    files=[('A%06d'%i,'TXT',b'test-only') for i in range(filler)]+[
        ('README','TXT',readme.encode()),('CHAT','TXT',chat.encode()),('PAYMENT','CSV',payment.encode()),('NOTE','DOCX',doc.getvalue()),
        ('NOTICE','PNG',(out/'NOTICE.PNG').read_bytes()),('SAMPLE','WAV',(out/'SAMPLE.WAV').read_bytes()),('SAMPLE','MP3',(out/'SAMPLE.MP3').read_bytes()),('HISTORY','',hist.read_bytes())]
    if len(files)>512:raise ValueError('演示目录最多512项')
    image=bytearray(32768*512);image[:3]=b'\xeb\x3c\x90';image[3:11]=b'MSDOS5.0'
    struct.pack_into('<HBHBHHBHHHII',image,11,512,1,1,2,512,32768,0xf8,128,32,64,0,0)
    image[36]=128;image[38]=0x29;image[43:54]=b'AIDEMO     ';image[54:62]=b'FAT16   ';image[510:512]=b'\x55\xaa'
    for fat in (512,129*512):struct.pack_into('<HH',image,fat,0xfff8,0xffff)
    cluster=2;slot=0
    for i,(name,ext,data) in enumerate(files):
        count=max(1,(len(data)+511)//512)
        if cluster+count>32512:raise ValueError('演示检材空间不足')
        for k in range(count):
            for fat in (512,129*512):struct.pack_into('<H',image,fat+(cluster+k)*2,0xffff if k==count-1 else cluster+k+1)
            at=(289+cluster+k-2)*512;chunk=data[k*512:(k+1)*512];image[at:at+len(chunk)]=chunk
        short=(name if len(ext)<=3 else name[:6]+'~1').encode().ljust(8)+ext[:3].encode().ljust(3)
        if len(ext)>3:
            checksum=0
            for value in short:checksum=(((checksum&1)<<7)+(checksum>>1)+value)&255
            fullname=name+'.'+ext;units=list(struct.unpack('<'+'H'*len(fullname),fullname.encode('utf-16le')))+[0]
            if len(units)>13:raise ValueError('演示长文件名超过单条LFN限制')
            units += [65535]*(13-len(units));lfn=bytearray(32);lfn[0]=0x41;lfn[11]=15;lfn[13]=checksum
            for j,at in enumerate((1,3,5,7,9,14,16,18,20,22,24,28,30)):struct.pack_into('<H',lfn,at,units[j])
            image[257*512+slot*32:257*512+(slot+1)*32]=lfn;slot+=1
        entry=bytearray(32);entry[:11]=short;entry[11]=32
        struct.pack_into('<HI',entry,26,cluster,len(data));image[257*512+slot*32:257*512+(slot+1)*32]=entry;cluster+=count;slot+=1
    target=out/'ai_demo_fat16.dd';target.write_bytes(image);return target

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('directory');p.add_argument('--filler',type=int,default=0);a=p.parse_args();print(make(a.directory,a.filler))
