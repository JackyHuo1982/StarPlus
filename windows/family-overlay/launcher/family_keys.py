
from pathlib import Path
import os,sys,psycopg
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app/apps/api'))
from app.core.security import SecretCipher
cipher=SecretCipher()
with psycopg.connect(host='127.0.0.1',dbname='starplus',user='starplus',port=int(sys.argv[1])) as db:
    for table in ('model_configs','speech_config'):
        for rowid, encrypted in db.execute('select id, api_key_encrypted from '+table+' for update').fetchall():
            if not encrypted:continue
            key=cipher.decrypt(encrypted)
            if encrypted.startswith('fernet:'):
                bound=cipher.encrypt(key)
                if not bound.startswith('dpapi:') or cipher.decrypt(bound)!=key:
                    raise RuntimeError('Windows 凭据绑定失败')
                db.execute('update '+table+' set api_key_encrypted=%s where id=%s',(bound,rowid))
