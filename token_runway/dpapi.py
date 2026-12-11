"""Windows DPAPI 加解密：只有当前 Windows 用户在这台电脑上能解开。

不依赖第三方库，直接调 crypt32 的 CryptProtectData / CryptUnprotectData。
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

CRYPTPROTECT_UI_FORBIDDEN = 0x1
DESCRIPTION = "token-runway"


class DpapiError(RuntimeError):
    """DPAPI 加解密失败。"""


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


if sys.platform == "win32":
    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _blob_ptr = ctypes.POINTER(_DataBlob)
    _crypt32.CryptProtectData.restype = wintypes.BOOL
    _crypt32.CryptProtectData.argtypes = [
        _blob_ptr, wintypes.LPCWSTR, _blob_ptr, ctypes.c_void_p,
        ctypes.c_void_p, wintypes.DWORD, _blob_ptr,
    ]
    _crypt32.CryptUnprotectData.restype = wintypes.BOOL
    _crypt32.CryptUnprotectData.argtypes = [
        _blob_ptr, ctypes.POINTER(wintypes.LPWSTR), _blob_ptr, ctypes.c_void_p,
        ctypes.c_void_p, wintypes.DWORD, _blob_ptr,
    ]
    _kernel32.LocalFree.restype = wintypes.HLOCAL
    _kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
else:  # 只在 Windows 上可用，别的系统留空，调用时再报错
    _crypt32 = None
    _kernel32 = None


def _blob_from(data: bytes) -> tuple[_DataBlob, ctypes.Array]:
    """把 bytes 包成 DATA_BLOB。返回的缓冲区要由调用方拿着，blob 里只是指针。"""
    buffer = (ctypes.c_char * max(len(data), 1)).from_buffer_copy(data or b"\0")
    blob = _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    return blob, buffer


def _take_output(out_blob: _DataBlob) -> bytes:
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        _kernel32.LocalFree(ctypes.cast(out_blob.pbData, wintypes.HLOCAL))


def _require_windows() -> None:
    if _crypt32 is None:
        raise DpapiError("DPAPI 只在 Windows 上可用")


def protect(plaintext: bytes) -> bytes:
    """用当前 Windows 用户的密钥加密。"""
    _require_windows()
    in_blob, _keep = _blob_from(plaintext)
    out_blob = _DataBlob()
    ok = _crypt32.CryptProtectData(
        ctypes.byref(in_blob), DESCRIPTION, None, None, None,
        CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob),
    )
    if not ok:
        raise DpapiError(f"加密失败：{ctypes.WinError(ctypes.get_last_error())}")
    return _take_output(out_blob)


def unprotect(ciphertext: bytes) -> bytes:
    """解开 protect 加密的数据。换电脑或换 Windows 用户会失败。"""
    _require_windows()
    in_blob, _keep = _blob_from(ciphertext)
    out_blob = _DataBlob()
    ok = _crypt32.CryptUnprotectData(
        ctypes.byref(in_blob), None, None, None, None,
        CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob),
    )
    if not ok:
        raise DpapiError(f"解密失败：{ctypes.WinError(ctypes.get_last_error())}")
    return _take_output(out_blob)
