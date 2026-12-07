"""只读Word正文提取；DOC按微软FIB/CLX/PlcPcd结构读取，不执行Office宏或外部链接。"""
import re,struct,zipfile
from pathlib import Path
from xml.etree import ElementTree

LIMIT=32*1024*1024
def clean_text(text):
    output=[];fields=[]
    for char in text:
        if char=='\x13':fields.append(True);continue
        if char=='\x14':
            if fields:fields[-1]=False
            continue
        if char=='\x15':
            if fields:fields.pop()
            continue
        if any(fields):continue
        if char in ('\r','\x0b','\x0c'):output.append('\n')
        elif char=='\x07':output.append('\t')
        elif ord(char)>=32 or char in ('\n','\t'):output.append(char)
    return ''.join(output).strip()

def extract_doc(path):
    import olefile
    with olefile.OleFileIO(str(path),write_mode=False) as ole:
        if not ole.exists('WordDocument'):raise ValueError('此OLE文件不是受支持的Word正文文档')
        if ole.get_size('WordDocument')>LIMIT:raise ValueError('Word正文流超过预览限制')
        word=ole.openstream('WordDocument').read()
        if len(word)<32 or struct.unpack_from('<H',word)[0]!=0xA5EC:raise ValueError('Word文件头无效')
        flags=struct.unpack_from('<H',word,10)[0]
        if flags&0x0100:raise ValueError('Word文档已加密，需要密码，未尝试破解或显示二进制乱码')
        def uint16(at):return struct.unpack_from('<H',word,at)[0]
        p=32;p+=2+uint16(p)*2
        count=uint16(p);lw=p+2
        if count<4:raise ValueError('不支持此旧版Word正文结构')
        main_chars=struct.unpack_from('<I',word,lw+12)[0]
        if main_chars>2_000_000:raise ValueError('正文超过200万字符预览限制')
        p+=2+count*4
        if uint16(p)<=33:raise ValueError('Word文档缺少正文位置表')
        offset,length=struct.unpack_from('<II',word,p+2+33*8)
        name='1Table' if flags&0x0200 else '0Table'
        if not ole.exists(name) or ole.get_size(name)>LIMIT:raise ValueError('Word文档缺少有效正文索引流')
        table=ole.openstream(name).read()
        if length>LIMIT or offset+length>len(table):raise ValueError('Word正文索引越界，文件可能损坏')
        clx=table[offset:offset+length];p=0
        while p<len(clx) and clx[p]==1:
            if p+3>len(clx):raise ValueError('Word格式记录不完整')
            p+=3+struct.unpack_from('<H',clx,p+1)[0]
        if p+5>len(clx) or clx[p]!=2:raise ValueError('无法定位Word正文分段表')
        size=struct.unpack_from('<I',clx,p+1)[0];plc=clx[p+5:p+5+size]
        if len(plc)!=size or size<4 or (size-4)%12:raise ValueError('Word正文分段表损坏')
        n=(size-4)//12
        if n>100000:raise ValueError('Word正文分段过多')
        cps=struct.unpack_from('<'+'I'*(n+1),plc)
        if any(b<a for a,b in zip(cps,cps[1:])):raise ValueError('Word正文字符位置无序')
        result=[]
        for i in range(n):
            if cps[i]>=main_chars:break
            count=min(cps[i+1],main_chars)-cps[i]
            value=struct.unpack_from('<I',plc,4*(n+1)+8*i+2)[0]
            compressed=bool(value&0x40000000);position=value&0x3fffffff
            if compressed:position//=2
            end=position+count*(1 if compressed else 2)
            if end>len(word):raise ValueError('Word正文内容越界，文件可能损坏')
            result.append(word[position:end].decode('cp1252' if compressed else 'utf-16le'))
        if main_chars and cps[-1]<main_chars:raise ValueError('Word正文字符缺失')
        return clean_text(''.join(result))

def extract_word(path):
    path=Path(path)
    if path.stat().st_size>64*1024*1024:raise ValueError('文档超过64MB预览限制')
    # OLE文档可能嵌入ZIP数据；zipfile.is_zipfile会将这种DOC误判为DOCX。
    # 以容器文件头优先识别，不能只查文件尾ZIP目录。
    with path.open('rb') as stream:header=stream.read(8)
    if header==b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1':return extract_doc(path)
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            item=archive.getinfo('word/document.xml')
            if item.file_size>LIMIT:raise ValueError('Word XML正文过大')
            root=ElementTree.fromstring(archive.read(item))
            ns='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
            paragraphs=[]
            for paragraph in root.iter(ns+'p'):
                text=[]
                for node in paragraph.iter():
                    if node.tag==ns+'t':text.append(node.text or '')
                    elif node.tag==ns+'tab':text.append('\t')
                    elif node.tag in (ns+'br',ns+'cr'):text.append('\n')
                paragraphs.append(''.join(text))
            return '\n'.join(paragraphs).strip()
    return extract_doc(path)
