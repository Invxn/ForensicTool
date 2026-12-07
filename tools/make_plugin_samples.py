"""分别制作浏览器和OCR专项小检材；预期结果和制作说明只写镜像外。"""
import sys,io,json,sqlite3,tempfile,hashlib,struct
from pathlib import Path
from datetime import datetime,timedelta,timezone
BASE=Path(__file__).resolve().parents[1];sys.path[:0]=[str(BASE/'tools')]
from make_blind_images import FAT16,png,docx,mbr

def database(build):
    with tempfile.TemporaryDirectory() as t:
        p=Path(t)/'browser.db'
        with sqlite3.connect(p) as db:build(db)
        db.close();return p.read_bytes()

def chrome(db):
    db.executescript('CREATE TABLE urls(id INTEGER PRIMARY KEY,url TEXT,title TEXT,last_visit_time INTEGER);CREATE TABLE visits(id INTEGER PRIMARY KEY,url INTEGER,visit_time INTEGER);CREATE TABLE downloads(id INTEGER PRIMARY KEY,target_path TEXT,start_time INTEGER);CREATE TABLE downloads_url_chains(id INTEGER,chain_index INTEGER,url TEXT);')
    epoch=datetime(1601,1,1,tzinfo=timezone.utc);start=datetime(2026,12,6,1,0,tzinfo=timezone.utc)
    urls=['https://portal.example.org/orders','https://mail.example.org/inbox','https://secure-account.example/login','https://192.0.2.24/pay/login','https://xn--account-9k2.example/verify','https://docs.example.org/contract','https://cloud.example.org/download/invoice','https://help.example.org/security']
    for i,url in enumerate(urls,1):
        stamp=int(((start+timedelta(minutes=i*7))-epoch).total_seconds()*1e6);db.execute('INSERT INTO urls VALUES(?,?,?,?)',(i,url,'业务资料 '+str(i),stamp));db.execute('INSERT INTO visits VALUES(?,?,?)',(i,i,stamp))
    for i,url in enumerate(['https://cloud.example.org/download/invoice','https://secure-account.example/files/account.pdf','https://docs.example.org/contract.docx'],1):
        stamp=int(((start+timedelta(hours=2,minutes=i))-epoch).total_seconds()*1e6);db.execute('INSERT INTO downloads VALUES(?,?,?)',(i,'C:/Users/lin/Downloads/document'+str(i)+'.pdf',stamp));db.execute('INSERT INTO downloads_url_chains VALUES(?,?,?)',(i,0,'https://portal.example.org/redirect/'+str(i)));db.execute('INSERT INTO downloads_url_chains VALUES(?,?,?)',(i,1,url))

def firefox(db):
    db.execute('CREATE TABLE moz_places(id INTEGER PRIMARY KEY,url TEXT,title TEXT,last_visit_date INTEGER)')
    for i,url in enumerate(['https://support.example.net/home','https://pay-verify.example/account','https://198.51.100.19/secure','https://procurement.example.org/orders/1206'],1):db.execute('INSERT INTO moz_places VALUES(?,?,?,?)',(i,url,'访问资料 '+str(i),int(datetime(2026,12,6,4,i,tzinfo=timezone.utc).timestamp()*1e6)))

def small_fs(seed):
    fs=FAT16(seed);fs.b=fs.b[:32768*512];struct.pack_into('<H',fs.b,19,32768);struct.pack_into('<I',fs.b,32,0);return fs

def write(fs,path):
    data=mbr(fs);struct.pack_into('<I',data,458,32768);path.write_bytes(data);return dict(file=path.name,bytes=len(data),sha256=hashlib.sha256(data).hexdigest(),files=fs.files)

def image_format(data,fmt):
    from PySide6.QtGui import QImage
    from PySide6.QtCore import QBuffer,QIODevice
    im=QImage.fromData(data);out=QBuffer();out.open(QIODevice.OpenModeFlag.WriteOnly);im.save(out,fmt,94);return bytes(out.data())

def build(output,private):
    from PySide6.QtWidgets import QApplication
    app=QApplication.instance() or QApplication([]);output=Path(output);output.mkdir(parents=True,exist_ok=True);private=Path(private);private.mkdir(parents=True,exist_ok=True)
    when=datetime(2026,12,6,16,0);browser=small_fs('browser-review')
    rows={'Users/lin/AppData/Local/Google/Chrome/User Data/Default/History':database(chrome),'Users/lin/AppData/Roaming/Mozilla/Firefox/Profiles/c7.default-release/places.sqlite':database(firefox),'导出/浏览历史.csv':'url,title,time\n'+''.join('https://history.example.org/page/'+str(i)+',业务页面'+str(i)+',2026-12-06T09:0'+str(i)+':00+08:00\n' for i in range(1,6)),'导出/下载记录.json':json.dumps([dict(url='https://downloads.example.org/file/'+str(i),target_path='C:/Users/lin/Downloads/file'+str(i)+'.pdf',kind='download',time='2026-12-06T11:2'+str(i)+':00+08:00') for i in range(1,4)],ensure_ascii=False),'工作/会议安排.txt':'周一十点在会议室核对采购材料。\n','工作/采购记录.docx':docx('采购记录',['采购资料已通过业务系统流转，保留邮件通知和下载文件。']),'缓存/notes.json':json.dumps(dict(message='正常办公缓存，不含网址'),ensure_ascii=False)}
    for path,data in rows.items():browser.add(path,data,when)
    br=write(browser,output/'浏览器插件专项.dd');br['expected_browser_sources']=4;br['expected_browser_findings']=23;br['expected_downloads']=6
    ocr=small_fs('ocr-review');expected=[]
    images=[('资料/付款回执.png','电子付款回执',['流水号：BK120600781','交易金额：人民币48600元','收款账号：7329001048009021','交易状态：成功','完成时间：2026-12-06 10:42:18'],'PNG'),('资料/账户变更.jpg','结算账户变更通知',['供应商：云桥设备','新结算账号：7329001048009021','联系邮箱：accounting@yunqiao.example','合同编号：PO-1206-07','生效日期：2026年12月6日'],'JPEG'),('沟通/会话记录.png','业务沟通记录',['09:21：原账户维护，请使用新账户','09:24：请发正式账户变更函','09:31：先按通知办理，十一点前完成','10:44：已付款，流水BK120600781'],'PNG'),('物流/签收单.bmp','货物签收记录',['采购单：PO-1206-07','货物：工业控制器','数量：12台','签收日期：2026年12月4日','签收部门：设备管理部'],'BMP'),('工作/办公便签.jpeg','每周办公安排',['星期一核对库存','星期二整理采购档案','星期三检查打印设备','星期五提交周报'],'JPEG'),('合同/结算条款.png','采购合同结算条款',['合同编号：PO-1206-07','约定结算账号：7329001048007086','尾款金额：48600元','账户变更须由双方书面确认'],'PNG')]
    for path,title,lines,fmt in images:
        data=png(title,lines);ocr.add(path,data if fmt=='PNG' else image_format(data,fmt),when);expected.append(dict(path='/'+path,title=title,lines=lines))
    ocr.add('工作/采购目录.docx',docx('采购目录',['本月材料按合同、财务、物流分类存放。']),when)
    oc=write(ocr,output/'OCR插件专项.dd');oc['expected_ocr_images']=6;oc['expected_text']=expected
    (private/'expected.json').write_text(json.dumps(dict(origin='自制虚构专项检材；不含本机隐私、密钥或调查说明。',browser=br,ocr=oc),ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps([dict(file=r['file'],MiB=r['bytes']/1048576,files=len(r['files'])) for r in (br,oc)],ensure_ascii=True))
if __name__=='__main__':build(*sys.argv[1:])
