"""不依赖管理员权限，构造可复现 FAT16 裸镜像及 MBR 镜像。仅用于合成教学数据。"""
import struct,json,hashlib
from pathlib import Path

def make(root, scenario="A"):
    root=Path(root); root.mkdir(parents=True,exist_ok=True)
    sectors=32768; img=bytearray(sectors*512); b=img
    b[:3]=b'\xeb\x3c\x90'; b[3:11]=b'MSDOS5.0'; struct.pack_into('<HBHBHHBHHHII',b,11,512,1,1,2,512,sectors,0xf8,128,32,64,0,0)
    b[36]=0x80;b[38]=0x29;struct.pack_into('<I',b,39,20260101);b[43:54]=b'FTDEMO     ';b[54:62]=b'FAT16   ';b[510:512]=b'\x55\xaa'
    for base in (512,512+128*512):struct.pack_into('<HH',b,base,0xfff8,0xffff)
    root_sector=257;data_sector=289;next_cluster=2;manifest=[]
    def entry(name,ext,attr,cluster,size):
        e=bytearray(32);e[:11]=name.encode().ljust(8)+ext.encode().ljust(3);e[11]=attr
        date=((2026-1980)<<9)|(9<<5)|1;time=(10<<11)|(30<<5)
        struct.pack_into('<HHH',e,14,time,date,date);struct.pack_into('<HHHI',e,22,time,date,cluster,size);return e
    def file_at(directory,index,name,ext,content):
        nonlocal next_cluster
        start=next_cluster;n=(len(content)+511)//512
        for i in range(n):
            cl=start+i
            for fat in (512,512+128*512):struct.pack_into('<H',b,fat+cl*2,0xffff if i==n-1 else cl+1)
            off=(data_sector+cl-2)*512;b[off:off+len(content[i*512:(i+1)*512])]=content[i*512:(i+1)*512]
        next_cluster+=n;off=directory+index*32;b[off:off+32]=entry(name,ext,0x20,start,len(content));manifest.append(dict(name=name+'.'+ext,sha256=hashlib.sha256(content).hexdigest(),size=len(content)))
    directory=root_sector*512
    file_at(directory,0,'README','TXT','本机用户 0000000000000\n合成取证样本，无真实个人数据。\n'.encode())
    file_at(directory,1,'RECORDS','CSV',b'id,event\n1,login\n2,copy\n3,logout\n')
    file_at(directory,2,'LARGE','BIN',bytes(range(256))*600)
    cluster=next_cluster;next_cluster+=1
    for fat in (512,512+128*512):struct.pack_into('<H',b,fat+cluster*2,0xffff)
    b[directory+96:directory+128]=entry('DOCS','',0x10,cluster,0)
    sub=(data_sector+cluster-2)*512;b[sub:sub+32]=entry('.','',0x10,cluster,0);b[sub+32:sub+64]=entry('..','',0x10,0,0)
    file_at(sub,2,'NOTE','TXT',(f'合成教学案 {scenario}，不包含真实个人资料。\n用户怀疑有人通过模仿熟人的声音要求紧急汇款，尚未证实语音经过克隆。\n收款账号: DEMO-AI-2026\n联系邮箱: demo@example.invalid\n待核实：录音来源、账号归属及通话与付款记录。\n').encode('utf-8'))
    # 将删除标记写入合成目录；基础浏览应通过 fls -u 排除它。
    deleted=entry('DELETED','TXT',0x20,0,0);deleted[0]=0xe5;b[directory+128:directory+160]=deleted
    raw=root/'demo_fat16.dd';raw.write_bytes(img)
    mbr=bytearray(2048*512);mbr[446:462]=struct.pack('<B3sB3sII',0,b'\0\x02\0',0x06,b'\xfe\xff\xff',2048,sectors);mbr[510:512]=b'\x55\xaa';struct.pack_into('<I',img,28,2048)
    (root/'demo_mbr.dd').write_bytes(mbr+img)
    (root/'expected.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8');return raw
if __name__=='__main__':print(make(Path(__file__).resolve().parents[1]/'evidence'))
