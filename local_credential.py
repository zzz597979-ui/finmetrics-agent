"""Optional per-user DeepSeek credential. No plaintext file or browser storage."""
import ctypes as ct
import os
from ctypes import wintypes as wt

TARGET = 'FinMetrics/V4/DeepSeek'
GENERIC = 1
LOCAL_MACHINE = 2
NOT_FOUND = 1168


class Credential(ct.Structure):
    _fields_ = [
        ('Flags', wt.DWORD), ('Type', wt.DWORD), ('TargetName', wt.LPWSTR),
        ('Comment', wt.LPWSTR), ('LastWritten', wt.FILETIME),
        ('CredentialBlobSize', wt.DWORD), ('CredentialBlob', ct.c_void_p),
        ('Persist', wt.DWORD), ('AttributeCount', wt.DWORD), ('Attributes', ct.c_void_p),
        ('TargetAlias', wt.LPWSTR), ('UserName', wt.LPWSTR),
    ]


def _api():
    if os.name != 'nt':
        raise ValueError('本机凭据管理器仅支持 Windows')
    api = ct.WinDLL('advapi32', use_last_error=True)
    api.CredReadW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ct.POINTER(ct.POINTER(Credential))]
    api.CredWriteW.argtypes = [ct.POINTER(Credential), wt.DWORD]
    api.CredDeleteW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD]
    api.CredFree.argtypes = [ct.c_void_p]
    api.CredFree.restype = None
    return api


def read():
    api = _api()
    pointer = ct.POINTER(Credential)()
    if not api.CredReadW(TARGET, GENERIC, 0, ct.byref(pointer)):
        if ct.get_last_error() == NOT_FOUND:
            return ''
        raise ValueError('无法读取 Windows 凭据管理器')
    try:
        item = pointer.contents
        return ct.string_at(item.CredentialBlob, item.CredentialBlobSize).decode('utf8')
    finally:
        api.CredFree(pointer)


def remember(key):
    api = _api()
    raw = key.encode('utf8')
    data = ct.create_string_buffer(raw)
    item = Credential(Type=GENERIC, TargetName=TARGET, Persist=LOCAL_MACHINE,
                      CredentialBlobSize=len(raw), CredentialBlob=ct.addressof(data),
                      UserName='DeepSeek')
    if not api.CredWriteW(ct.byref(item), 0):
        raise ValueError('无法保存至 Windows 凭据管理器')


def forget():
    api = _api()
    if not api.CredDeleteW(TARGET, GENERIC, 0) and ct.get_last_error() != NOT_FOUND:
        raise ValueError('无法删除本机保存的密钥')
