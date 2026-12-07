"""应用运行环境不写入编译缓存，避免将本机路径留在可分发程序目录中。"""
import sys
sys.dont_write_bytecode=True
