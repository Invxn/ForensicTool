"""TSK在本机Windows构建使用ANSI输出；禁止用UTF-8替换字符静默损坏文件名。"""
import os
def encoding():
    override=os.environ.get('FORENSIC_TSK_ENCODING')
    if override:return override
    if os.name=='nt':
        import ctypes
        page=ctypes.windll.kernel32.GetACP()
        return 'utf-8' if page==65001 else ('gb18030' if page==936 else 'cp'+str(page))
    return 'utf-8'
def decode(data):
    return data.decode(encoding(),errors='backslashreplace')
