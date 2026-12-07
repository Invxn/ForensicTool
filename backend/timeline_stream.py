"""数据库排序、流式写出全部时间记录，界面只返回有界预览。"""
import json,sqlite3
from contextlib import closing
def generate(case,limit):
    path=case.path.parent/'index.sqlite'
    if not path.exists():return None
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='index_publications'").fetchone() or not db.execute('SELECT 1 FROM index_publications WHERE case_id=?',(case.path.name,)).fetchone():return None
        fields=('mtime','atime','ctime','crtime');parts=[]
        for field in fields:
            parts.append(f"SELECT cast(json_extract(body,'$.{field}') AS INTEGER) time,'{field}' field,path,kind,seq,inode FROM index_records WHERE case_id=? AND cast(json_extract(body,'$.{field}') AS INTEGER)>0")
        cursor=db.execute(' UNION ALL '.join(parts)+' ORDER BY time,seq,field',(case.path.name,)*4)
        items=[];count=0;temporary=case.path/'timeline.json.tmp'
        try:
            with temporary.open('w',encoding='utf8') as out:
                out.write('[')
                for time,field,path,kind,seq,inode in cursor:
                    row=dict(time=time,kind=field,path=path,record_type=kind,record_seq=seq,inode=inode)
                    out.write((',' if count else '')+json.dumps(row,ensure_ascii=False,separators=(',',':')));count+=1
                    if limit is None or len(items)<limit:items.append(row)
                out.write(']')
            temporary.replace(case.path/'timeline.json')
        finally:temporary.unlink(missing_ok=True)
    case.last_timeline_info=dict(total=count,shown=len(items),truncated=count>len(items),path=str(case.path/'timeline.json'))
    case.audit('时间线生成','timeline.json',f'完整保存{count}条；返回预览{len(items)}条；文件名属性与目录时间分别标注')
    return items
