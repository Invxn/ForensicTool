"""兼容入口：默认启动原生桌面，--no-browser仅检查本机取证引擎。"""
import sys
if __name__ == '__main__':
    if '--no-browser' in sys.argv:
        from desktop import engine_ready
        engine_ready()
    else:
        from desktop import main
        sys.exit(main())
