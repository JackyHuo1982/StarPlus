"""Bundle the family snapshot with a fresh transport key. This APK is private."""
import sys, os, hashlib, struct, zipfile
from pathlib import Path
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

vault, snapshot, base = map(Path, sys.argv[1:])
with open(snapshot,'rb') as source, zipfile.ZipFile(base,'a') as apk:
    hdr = source.read(24)
    if len(hdr)!=24 or hdr[:4] != b'SPX2' or not 100 <= int.from_bytes(hdr[20:],'big') <= 200000000:
        raise ValueError("Invalid snapshot")
    old = AESGCM(hashlib.pbkdf2_hmac('sha256',(vault/'家庭导入密码.txt').read_bytes(),hdr[4:20],210000,32))
    key = os.urandom(32)
    new = AESGCM(key)
    header = b'SPX2'+os.urandom(16)+hdr[20:]
    size = int.from_bytes(header[20:],'big')
    with apk.open('family.bin','w') as out:
        out.write(key+header)
        for pos in range(0,size,262144):
            nonce = struct.pack('>QI',0,pos)
            part = old.decrypt(nonce,source.read(min(262144,size-pos)+16),hdr)
            out.write(new.encrypt(nonce,part,header))
        if source.read(1):
            raise ValueError("Unexpected trailing data")

