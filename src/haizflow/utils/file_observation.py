"""File identity with the platform's metadata change clock, not last access."""

import hashlib
import json
import os
from functools import lru_cache


@lru_cache(maxsize=1)
def _windows_change_time_reader():
    import ctypes
    import msvcrt
    from ctypes import wintypes

    class BasicInfo(ctypes.Structure):
        _fields_ = [
            ("creation", ctypes.c_int64), ("access", ctypes.c_int64), ("write", ctypes.c_int64),
            ("change", ctypes.c_int64), ("attributes", wintypes.DWORD),
        ]

    read_info = ctypes.WinDLL("kernel32", use_last_error=True).GetFileInformationByHandleEx
    read_info.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    read_info.restype = wintypes.BOOL

    def read(descriptor: int) -> int:
        info = BasicInfo()
        if not read_info(msvcrt.get_osfhandle(descriptor), 0, ctypes.byref(info), ctypes.sizeof(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        return info.change

    return read


def change_identity(path) -> tuple[int, ...] | None:
    """Return None when a reliable reusable observation is unavailable."""
    try:
        if os.name == "nt":
            if str(path).startswith("\\\\"):
                return None
            with open(path, "rb") as stream:
                info = os.fstat(stream.fileno())
                change = _windows_change_time_reader()(stream.fileno())
        else:
            info = os.stat(path)
            change = info.st_ctime_ns
        if not info.st_ino or not change:
            return None
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, change
    except (AttributeError, OSError, TypeError, ValueError):
        return None


def source_observation(path) -> str:
    """Persist a portable checkpoint token without exposing local file IDs."""
    identity = change_identity(path)
    if identity is None:
        return ""
    return hashlib.sha256(json.dumps(("processed-source-v1", identity)).encode("utf-8")).hexdigest()
