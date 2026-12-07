"""单次业务调用内的完整性边界；只有持有Windows拒写句柄才复用摘要。

不跨请求缓存，不以大小/mtime代替内容校验。非Windows、网络路径、重解析
路径或无法取得拒写句柄时，自动回到原有逐次完整重算。不能由HTTP参数免校验。
"""
import os
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path

_local = threading.local()


class ReadGuard:
    def __init__(self, path):
        if os.name != 'nt' or str(path).startswith('\\\\'):
            raise OSError('当前路径不具备本机Windows拒写保障')
        import ctypes
        from ctypes import wintypes
        self.path = Path(path).resolve()
        self.handles = []
        self.kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        self.kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                          ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        self.kernel.CreateFileW.restype = wintypes.HANDLE
        self.kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self.kernel.CloseHandle.restype = wintypes.BOOL

        def hold(target, access, share, flags):
            handle = self.kernel.CreateFileW(str(target), access, share, None, 3, flags, None)
            if handle == ctypes.c_void_p(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
            self.handles.append(handle)

        try:
            # 父目录也保持不可重命名；不锁写权限，案件输出仍可正常创建。
            # 重解析路径不使用这个优化，避免链接目标变化破坏“同一个文件”假设。
            for parent in reversed(self.path.parents):
                if parent.lstat().st_file_attributes & 0x400:
                    raise OSError('重解析目录不复用校验边界')
                if parent != Path(parent.anchor):
                    hold(parent, 0x80, 3, 0x02000000)  # READ_ATTRIBUTES, share R/W, backup semantics
            if self.path.lstat().st_file_attributes & 0x400:
                raise OSError('重解析文件不复用校验边界')
            # SHARE_READ允许TSK与Python读同一源，拒绝普通文件写入、删除及替换。
            hold(self.path, 0x80000000, 1, 0x08000000)
            self.identity = self.fingerprint()
        except BaseException:
            self.close()
            raise

    def fingerprint(self):
        stat = self.path.stat()
        return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns

    def valid(self):
        return bool(self.handles) and self.fingerprint() == self.identity

    def close(self):
        for handle in reversed(self.handles):
            self.kernel.CloseHandle(handle)
        self.handles.clear()


class VerificationScope:
    def __init__(self):
        self.id = uuid.uuid4().hex
        self.guards = {}
        self.proofs = {}
        self.fallbacks = {}
        self.force = 0
        self.full_checks = 0
        self.reused_checks = 0

    def protect(self, path):
        key = str(Path(path).resolve())
        try:
            if key not in self.guards and key not in self.fallbacks:
                self.guards[key] = ReadGuard(key)
            return key in self.guards and self.guards[key].valid()
        except OSError as error:
            self.fallbacks[key] = str(error)
            return False

    def remember(self, path, digest):
        key = str(Path(path).resolve())
        if key in self.guards and self.guards[key].valid():
            self.proofs[key] = digest

    def inspect(self, path, expected):
        from legacy_core import inspect_digest, check_cancelled
        check_cancelled()
        key = str(Path(path).resolve())
        guarded = self.protect(path)
        if not self.force and guarded and self.proofs.get(key) == expected:
            self.reused_checks += 1
            return dict(valid=True, status='match', expected=expected, current=expected,
                        reason='SHA-256一致（同次操作内复用；系统拒写句柄持续有效）',
                        verification_method='guarded_reuse', verification_scope=self.id)
        self.full_checks += 1
        result = inspect_digest(path, expected)
        if result['valid'] and guarded:
            self.remember(path, result['current'])
        return dict(result, verification_method='full_sha256', verification_scope=self.id)

    def summary(self):
        return dict(full_checks=self.full_checks, reused_checks=self.reused_checks,
                    guarded_files=len(self.guards), fallback_files=len(self.fallbacks),
                    scope='仅本次业务调用；退出即释放拒写句柄与摘要记录')

    def close(self):
        for guard in self.guards.values():
            guard.close()
        self.guards.clear()
        self.proofs.clear()


@contextmanager
def verification_scope(enabled=True):
    previous = getattr(_local, 'scope', None)
    if not enabled or previous is not None:
        yield previous
        return
    scope = VerificationScope()
    _local.scope = scope
    try:
        yield scope
    finally:
        try:
            scope.close()
        finally:
            _local.scope = previous


@contextmanager
def fresh_verification():
    """索引发布前强制逐字节重算，内部复用不能越过这个边界。"""
    scope = getattr(_local, 'scope', None)
    if scope is not None:
        scope.force += 1
    try:
        yield
    finally:
        if scope is not None:
            scope.force -= 1


def protect(path):
    scope = getattr(_local, 'scope', None)
    return scope is not None and scope.protect(path)


def remember(path, digest):
    scope = getattr(_local, 'scope', None)
    if scope is not None:
        scope.remember(path, digest)


def inspect(path, expected):
    scope = getattr(_local, 'scope', None)
    if scope is not None:
        return scope.inspect(path, expected)
    from legacy_core import inspect_digest
    return inspect_digest(path, expected)
