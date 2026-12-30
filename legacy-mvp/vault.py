"""Current-user DPAPI on Windows, authenticated encryption with a local file key on Linux."""
import ctypes as ct
from ctypes import wintypes as wt
import os
from pathlib import Path
import tempfile


def create_secret(path, factory):
    """Publish a fully written, private file exactly once, even with several workers."""
    if path.exists():
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(factory())
    try:
        if os.name == "nt":
            # Windows rename is exclusive and also works on volumes without hard links.
            os.rename(f.name, path)
        else:
            os.link(f.name, path)
    except FileExistsError:
        pass
    finally:
        Path(f.name).unlink(missing_ok=True)


def file_transform(data, encrypt, path):
    from cryptography.fernet import Fernet, InvalidToken
    try:
        if encrypt:
            create_secret(path, Fernet.generate_key)
        cipher = Fernet(path.read_bytes())
        return cipher.encrypt(data) if encrypt else cipher.decrypt(data)
    except (InvalidToken, ValueError, OSError) as exc:
        raise ValueError("模型密钥不可用，请恢复原 vault.key 文件或在后台重新配置。") from exc


class Blob(ct.Structure):
    _fields_ = [("cbData", wt.DWORD), ("pbData", ct.c_void_p)]


def transform(data, encrypt):
    if not data:
        return b""
    if os.name != "nt":
        from store import DATA
        return file_transform(data, encrypt, DATA / "vault.key")
    crypt = ct.WinDLL("crypt32", use_last_error=True)
    fn = crypt.CryptProtectData if encrypt else crypt.CryptUnprotectData
    fn.argtypes = [ct.POINTER(Blob), ct.c_void_p, ct.c_void_p, ct.c_void_p, ct.c_void_p,
                   wt.DWORD, ct.POINTER(Blob)]
    fn.restype = wt.BOOL
    release = ct.WinDLL("kernel32").LocalFree
    release.argtypes, release.restype = [ct.c_void_p], ct.c_void_p
    buf = ct.create_string_buffer(data)
    source, target = Blob(len(data), ct.addressof(buf)), Blob()
    if not fn(ct.byref(source), None, None, None, None, 1, ct.byref(target)):
        raise ValueError("Windows 密钥保护失败，请在原 Windows 账号中运行，或重新填写密钥。")
    try:
        return ct.string_at(target.pbData, target.cbData)
    finally:
        release(target.pbData)
