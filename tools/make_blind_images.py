"""生成隔离的盲取证练习镜像。制作信息只写外部记录，不放入镜像。"""
import io,json,struct,hashlib,sqlite3,tempfile,zipfile,uuid,zlib,subprocess
from datetime import datetime,timedelta,timezone
from pathlib import Path
from xml.sax.saxutils import escape

BASE=Path(__file__).resolve().parents[1]

class FAT16:
    def __init__(self,seed):
        self.b=bytearray(65536*512);b=self.b;b[:3]=b'\xeb\x3c\x90';b[3:11]=b'MSDOS5.0'
        struct.pack_into('<HBHBHHBHHHII',b,11,512,2,1,2,512,0,0xf8,128,32,64,0,65536)
        b[36]=128;b[38]=41;struct.pack_into('<I',b,39,zlib.crc32(seed.encode()));b[43:54]=b'DATA       ';b[54:62]=b'FAT16   ';b[510:512]=b'\x55\xaa'
        for fat in (512,129*512):struct.pack_into('<HH',b,fat,0xfff8,0xffff)
        self.next=2;self.serial=0;self.dirs={'':(257*512,0,0)};self.files=[];self.seed=seed
    def alloc(self,data):
        count=max(1,(len(data)+1023)//1024);first=self.next;self.next+=count
        if self.next>32620:raise ValueError('文件系统空间不足')
        for i in range(count):
            cluster=first+i
            for fat in (512,129*512):struct.pack_into('<H',self.b,fat+cluster*2,0xffff if i==count-1 else cluster+1)
            offset=289*512+(cluster-2)*1024;block=data[i*1024:(i+1)*1024];self.b[offset:offset+len(block)]=block
        return first
    def entry(self,short,attr,cluster,size,when):
        e=bytearray(32);e[:11]=short;e[11]=attr
        date=((when.year-1980)<<9)|(when.month<<5)|when.day;t=(when.hour<<11)|(when.minute<<5)|(when.second//2)
        struct.pack_into('<HHH',e,14,t,date,date);struct.pack_into('<HHHI',e,22,t,date,cluster,size);return e
    def record(self,parent,name,attr,cluster,size,when,deleted=False):
        base,cl,slot=self.dirs[parent];self.serial+=1
        suffix=name.rsplit('.',1)[-1].upper() if '.' in name else ''
        short=('F%07d'%self.serial).encode()+(''.join(x for x in suffix if x.isascii() and x.isalnum())[:3]).encode().ljust(3)
        checksum=0
        for x in short:checksum=(((checksum&1)<<7)+(checksum>>1)+x)&255
        raw=name.encode('utf-16le');units=list(struct.unpack('<'+'H'*(len(raw)//2),raw))+[0]
        units.extend([0xffff]*((-len(units))%13));entries=[]
        for seq in range(len(units)//13,0,-1):
            e=bytearray(32);e[0]=seq|(0x40 if seq==len(units)//13 else 0);e[11]=15;e[13]=checksum
            for value,offset in zip(units[(seq-1)*13:seq*13],(1,3,5,7,9,14,16,18,20,22,24,28,30)):struct.pack_into('<H',e,offset,value)
            entries.append(e)
        entries.append(self.entry(short,attr,cluster,size,when))
        if slot+len(entries)>(512 if not parent else 128):raise ValueError('目录项容量不足')
        for e in entries:
            if deleted:e[0]=0xe5
            self.b[base+slot*32:base+(slot+1)*32]=e;slot+=1
        self.dirs[parent]=(base,cl,slot)
    def mkdir(self,path,when):
        if path in self.dirs:return
        parent,_,name=path.rpartition('/');self.mkdir(parent,when);cluster=self.alloc(bytes(4096));offset=289*512+(cluster-2)*1024
        self.record(parent,name,0x10|(2 if name.startswith('.') else 0),cluster,0,when)
        self.dirs[path]=(offset,cluster,2)
        for i,short,cl in [(0,b'.          ',cluster),(1,b'..         ',self.dirs[parent][1])]:self.b[offset+i*32:offset+(i+1)*32]=self.entry(short,16,cl,0,when)
    def add(self,path,data,when,deleted=False):
        data=data.encode('utf8') if isinstance(data,str) else data
        parent,_,name=path.rpartition('/');self.mkdir(parent,when);cluster=self.alloc(data)
        self.record(parent,name,32,cluster,len(data),when,deleted)
        self.files.append(dict(path='/'+path,size=len(data),sha256=hashlib.sha256(data).hexdigest(),deleted=deleted))

def docx(title,paragraphs):
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'+''.join('<w:p><w:r><w:t xml:space="preserve">'+escape(t)+'</w:t></w:r></w:p>' for t in [title,*paragraphs])+'<w:sectPr/></w:body></w:document>')
    return stream.getvalue()

def png(title,lines):
    # 排版文字材料，使用原生绘图，不借用用户截图或真实个人资料。
    from PySide6.QtGui import QImage,QPainter,QFont,QColor,QFontDatabase
    from PySide6.QtCore import QBuffer,QIODevice
    ident=QFontDatabase.addApplicationFont('C:/Windows/Fonts/msyh.ttc');families=QFontDatabase.applicationFontFamilies(ident);family=families[0] if families else 'Microsoft YaHei'
    im=QImage(1280,780,QImage.Format.Format_RGB32);im.fill(QColor('#f5f6f8'));p=QPainter(im)
    p.fillRect(60,50,1160,675,QColor('white'));p.setPen(QColor('#24384c'));p.setFont(QFont(family,25,QFont.Weight.Bold));p.drawText(100,120,title)
    p.setFont(QFont(family,19))
    for i,line in enumerate(lines):p.drawText(100,205+i*68,line)
    p.end();buffer=QBuffer();buffer.open(QIODevice.OpenModeFlag.WriteOnly);im.save(buffer,'PNG');return bytes(buffer.data())

def history(rows):
    with tempfile.TemporaryDirectory() as t:
        p=Path(t)/'History'
        with sqlite3.connect(p) as db:
            db.execute('CREATE TABLE urls(id INTEGER PRIMARY KEY,url TEXT,title TEXT,visit_count INTEGER,typed_count INTEGER,last_visit_time INTEGER,hidden INTEGER)')
            db.execute('CREATE TABLE visits(id INTEGER PRIMARY KEY,url INTEGER,visit_time INTEGER,from_visit INTEGER,transition INTEGER)')
            for i,(url,title,when) in enumerate(rows,1):
                stamp=int((when.replace(tzinfo=timezone(timedelta(hours=8))).astimezone(timezone.utc)-datetime(1601,1,1,tzinfo=timezone.utc)).total_seconds()*1000000)
                db.execute('INSERT INTO urls VALUES(?,?,?,?,?,?,?)',(i,url,title,2,1,stamp,0));db.execute('INSERT INTO visits VALUES(?,?,?,?,?)',(i,i,stamp,0,1))
        db.close()
        return p.read_bytes()

def bundle(files):
    s=io.BytesIO()
    with zipfile.ZipFile(s,'w',zipfile.ZIP_DEFLATED) as z:
        for name,data in files.items():z.writestr(name,data)
    return s.getvalue()

def content(index):
    t=datetime(2026,10,12+index,8,15);files=[]
    def add(name,data,minutes=0,deleted=False):files.append((name,data,t+timedelta(minutes=minutes),deleted))
    if index==0:
        add('财务/供应商台账.csv','供应商,联系人,邮箱,账号后四位,变更日期\n海岚机电,林栀,lin.zhi@example.net,7086,2026-10-01\n远桥配件,陈程,chen.cheng@example.org,2519,2026-09-21\n')
        add('财务/付款批次1012.csv','单号,供应商,金额,状态,处理时间\nPO-1012-07,海岚机电,48600,待复核,2026-10-12 10:42\nPO-1012-08,远桥配件,3150,已支付,2026-10-12 10:47\n')
        add('工作/采购进度.docx',docx('十月设备采购进度',['海岚批次已收到到货单，财务安排本周三付款。','原联系人电话未接通。收到的新账户信息与台账不一致，暂不提交付款。','核对项目：PO-1012-07；报价总额48600元。']),140)
        add('沟通/1012会话.txt','09:21 林栀：这批货的尾款请打到新账户，原账户今天维护。\n09:24 周岚：请用原邮箱再发一次变更函。\n09:31 林栀：先按群里那张截图操作就行。\n10:12 周岚：还没有收到变更函，先挂起。\n',55)
        add('下载/账户变更.png',png('账户信息更新',['海岚机电结算中心','经办人：林栀','联系邮箱：lin.zhi@example.net','结算账号：7329001048007086','请在10月12日下班前完成更新。']),60)
        add('邮件/结算通知.eml','From: account@hailan-settle.example\nTo: zhou.lan@example.org\nSubject: October settlement\nDate: Mon, 12 Oct 2026 09:18:00 +0800\nContent-Type: text/plain; charset=utf-8\n\n请按附件中的账户信息办理。原合同编号PO-1012-07。',65)
        add('浏览器/Default/History',history([('https://mail.example.org/inbox','邮件',t),('https://hailan-settle.example/pay/verify','结算确认',t+timedelta(minutes=62)),('https://procurement.example.org/orders/PO-1012-07','采购单',t+timedelta(minutes=125))]),160)
        add('工作/旧账户备注.txt','林栀，lin.zhi@example.net。合同纸质页上的账户后四位7086。\n',-1440,True)
    elif index==1:
        add('项目/预算明细.csv','编号,项目,单价,数量,小计\nC01,机柜,4200,8,33600\nC02,交换设备,2800,12,33600\nC03,布线,180,60,10800\n')
        add('项目/报价沟通.docx',docx('云间项目报价沟通',['本次客户报价仍使用10月8日版本。','对外材料不得包含内部成本列。','唐舟负责汇总附件，林栀负责渠道对接：lin.zhi@example.net。']),80)
        add('邮件/附件发送.eml','From: tang.zhou@example.org\nTo: lin.zhi@example.net\nSubject: Updated files\nDate: Tue, 13 Oct 2026 18:22:00 +0800\nContent-Type: text/plain; charset=utf-8\n\n按电话里说的，资料已经放到共享目录，链接有效期三天。',605)
        add('下载/上传回执.png',png('文件上传完成',['目录：资料交换 / 1013','文件：预算明细.csv；报价归档.zip','上传时间：2026-10-13 18:14','操作账户：tz-071','分享给：lin.zhi@example.net']),599)
        add('归档/报价归档.zip',bundle({'预算明细.csv':'编号,项目,内部成本\nC01,机柜,3100\nC02,交换设备,1800\n','联络记录.txt':'林栀 lin.zhi@example.net\n渠道对接记录，10月13日。'}),590)
        add('记录/文件操作.csv','时间,账户,动作,路径\n2026-10-13 18:09,tz-071,压缩,/项目/预算明细.csv\n2026-10-13 18:14,tz-071,上传,/归档/报价归档.zip\n2026-10-13 18:27,tz-071,移动,/归档/报价归档.zip\n',620)
        add('浏览器/Default/History',history([('https://cloud.example.net/share/1013','资料交换',t+timedelta(minutes=590)),('https://mail.example.org/sent','已发送邮件',t+timedelta(minutes=607)),('https://help.example.org/account/activity','账户活动',t+timedelta(minutes=621))]),625)
        add('.cache/transfer.json',json.dumps(dict(user='tz-071',batch='1013',dest='lin.zhi@example.net',completed='2026-10-13T18:14:12+08:00'),ensure_ascii=False),600)
    else:
        add('值班/交接记录.docx',docx('北岸仓储交接记录',['10月14日晚班，C区门禁记录与值班登记存在时间差。','登记簿记载21:20离场，通道记录显示21:47刷卡。','承运方联系邮箱：dispatch@example.net，复核时应核对发货单与称重记录。']),720)
        add('记录/门禁1014.csv','时间,卡号,通道,方向\n2026-10-14 20:55:08,A017,C区侧门,进\n2026-10-14 21:47:12,A017,C区侧门,出\n2026-10-14 22:02:40,B003,正门,出\n',840)
        add('发运/发货登记.csv','单号,货物,数量,登记时间,承运\nWH-1014-12,电源组件,36,2026-10-14 21:10,北栈运输\nWH-1014-13,连接线,120,2026-10-14 21:18,北栈运输\n',795)
        add('照片/交接条.png',png('夜班交接',['2026年10月14日','C区临时出库：电源组件 48件','经办卡号：A017','车辆尾号：K730','请次日补齐签字。']),818)
        add('工作/盘点便签.txt','上午盘点电源组件比登记少12件。\nWH-1014-12需要复核。称重记录在备份盘的十月目录。\n',1560)
        add('浏览器/Default/History',history([('https://warehouse.example.org/orders/WH-1014-12','出库单',t+timedelta(minutes=780)),('https://mail.example.org/inbox','邮件',t+timedelta(minutes=840))]),900)
    # 日常文件和日志，不把调查目标写成显眼的说明或答案。
    for i in range(1,13):
        add('日常/备忘%02d.txt'%i,'日期：%s\n会议室预约：%s\n办公用品领用：%s\n周五核对出勤。\n'%((t+timedelta(days=i%4)).strftime('%Y-%m-%d'),['A203','B106','A105'][i%3],['便签纸','文件夹','签字笔'][i%3]),i*11)
    add('记录/客户端访问.log','\n'.join('%s user=u%03d action=%s result=ok'%((t+timedelta(minutes=i)).isoformat(' '),i%7,['login','open','sync','logout'][i%4]) for i in range(180)),180)
    add('通讯录.csv','姓名,部门,邮箱\n周岚,财务,zhou.lan@example.org\n唐舟,项目,tang.zhou@example.org\n林栀,渠道,lin.zhi@example.net\n')
    return files

def mbr(fs):
    struct.pack_into('<I',fs.b,28,2048);head=bytearray(2048*512)
    head[446:462]=struct.pack('<B3sB3sII',0,b'\0\2\0',6,b'\xfe\xff\xff',2048,65536);head[510:512]=b'\x55\xaa'
    return head+fs.b

def gpt(first,second):
    total=137216;b=bytearray(total*512);b[446:462]=struct.pack('<B3sB3sII',0,b'\0\2\0',0xee,b'\xff\xff\xff',1,total-1);b[510:512]=b'\x55\xaa'
    table=bytearray(16384);kind=uuid.UUID('EBD0A0A2-B9E5-4433-87C0-68B6B72699C7').bytes_le
    for i,(start,fs,name) in enumerate([(2048,first,'DATA'),(69632,second,'ARCHIVE')]):
        struct.pack_into('<I',fs.b,28,start);b[start*512:(start+65536)*512]=fs.b
        record=struct.pack('<16s16sQQQ',kind,uuid.uuid5(uuid.NAMESPACE_DNS,name+'.local').bytes_le,start,start+65535,0)+name.encode('utf-16le').ljust(72,b'\0');table[i*128:(i+1)*128]=record
    crc=zlib.crc32(table);guid=uuid.uuid5(uuid.NAMESPACE_DNS,'archive-volume.local').bytes_le
    def header(current,other,entries):
        h=bytearray(struct.pack('<8sIIIIQQQQ16sQIII',b'EFI PART',65536,92,0,0,current,other,34,total-34,guid,entries,128,128,crc));struct.pack_into('<I',h,16,zlib.crc32(h));return h
    b[1024:1024+len(table)]=table;b[(total-33)*512:(total-1)*512]=table
    b[512:604]=header(1,total-1,2);b[(total-1)*512:(total-1)*512+92]=header(total-1,1,total-33)
    return b

def build(output,private):
    output=Path(output);private=Path(private);output.mkdir(parents=True,exist_ok=True);private.mkdir(parents=True,exist_ok=True)
    if any((output/n).exists() for n in ('DISK_01.dd','DISK_02.vhd','DISK_03.img')):raise ValueError('目标镜像已存在，不覆盖用户可能已使用的检材')
    records=[]
    for i in range(3):
        fs=FAT16(str(i))
        for path,data,when,deleted in content(i):fs.add(path,data,when,deleted)
        if i==0:path=output/'DISK_01.dd';path.write_bytes(mbr(fs));volumes=[dict(offset=2048,files=fs.files)]
        elif i==1:
            raw=private/'volume02.raw';raw.write_bytes(mbr(fs));path=output/'DISK_02.vhd'
            subprocess.run([str(BASE/'vendor/qemu-img/qemu-img.exe'),'convert','-f','raw','-O','vpc','-o','subformat=fixed',str(raw),str(path)],check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0));volumes=[dict(offset=2048,files=fs.files)]
        else:
            second=FAT16('archive')
            second.add('十月/称重记录.csv','单号,车牌尾号,净重公斤,时间\nWH-1014-12,K730,864,2026-10-14 21:42\nWH-1014-13,K730,120,2026-10-14 21:44\n',datetime(2026,10,14,21,45))
            second.add('十月/邮件摘录.txt','发件人：dispatch@example.net\n21:46 货物已装车，请按临时出库数量回填。\n',datetime(2026,10,14,21,46))
            path=output/'DISK_03.img';path.write_bytes(gpt(fs,second));volumes=[dict(offset=2048,files=fs.files),dict(offset=69632,files=second.files)]
        records.append(dict(path=str(path.resolve()),bytes=path.stat().st_size,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),volumes=volumes))
    (private/'preparation.json').write_text(json.dumps(dict(origin='人为制作的虚构练习数据；不冒充真实案件检材',images=records),ensure_ascii=False,indent=2),encoding='utf8')
    return [r['path'] for r in records]

if __name__=='__main__':
    import argparse,os
    os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
    from PySide6.QtGui import QGuiApplication
    app=QGuiApplication([]);p=argparse.ArgumentParser();p.add_argument('output');p.add_argument('private');a=p.parse_args()
    print(json.dumps(build(a.output,a.private),ensure_ascii=False))
