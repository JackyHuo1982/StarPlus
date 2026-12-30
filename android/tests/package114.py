import io,os,zipfile,hashlib,struct,json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from build_paths import ANDROID, connect_readonly
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
def readzip(n):
 src=io.BytesIO((ANDROID/'build'/('mobile'+n+'.spx')).read_bytes())
 h=src.read(24);sz=int.from_bytes(h[-4:],'big')
 box=AESGCM(hashlib.pbkdf2_hmac('sha256',(Path(os.environ['LOCALAPPDATA'])/'StarPlusAndroidPrivate/家庭导入密码.txt').read_bytes(),h[4:20],210000,32))
 return zipfile.ZipFile(io.BytesIO(b''.join(box.decrypt(struct.pack('>QI',0,i),src.read(min(sz-i,262144)+16),h) for i in range(0,sz,262144))))
old=readzip('111')
c=connect_readonly()
def q(s):return c.execute(s).fetchall()
import math
apk=zipfile.ZipFile(ANDROID/'release/StarPlus-Family-1.1.4.apk')
assert not apk.testzip()
assert (ANDROID/'build/dex/classes.dex').read_bytes()==apk.read('classes.dex')
assert all((ANDROID/'app'/k).read_bytes()==apk.read(k) for k in apk.namelist() if k.startswith('assets/') and not k.endswith('/'))
with apk.open('family.bin') as stream:
 key=stream.read(32);h=stream.read(24);sz=int.from_bytes(h[-4:],'big')
 box=AESGCM(key)
 z=zipfile.ZipFile(io.BytesIO(b''.join(box.decrypt(struct.pack('>QI',0,i),stream.read(min(sz-i,262144)+16),h) for i in range(0,sz,262144))))
assert not z.testzip()
assert z.read('config')==old.read('config')
print('config identical; app assets and dex exact')
extra=json.loads(z.read('extra'))
assert not extra['pendingVectors'] and extra['version']==112
def readvec(z,key):
 b=z.read(key);assert len(b)%3108==0
 out={b[i:i+36].decode():b[i+36:i+3108] for i in range(0,len(b),3108)}
 assert len(out)==len(b)//3108
 return out
for k,table,src in [('qv','haystack_questions_vec','bank'),('pv','haystack_exam_points_vec','points')]:
 d=readvec(z,k);before=readvec(old,k)
 assert set(d)=={r[0] for r in json.loads(z.read(src))}
 assert all(d.get(i)==v for i,v in before.items())
 for id,version,vec in q('select id::text,content_version,embedding::text from '+table):
  if k=='qv':assert extra['versions'][id]==version
  assert d[id]==struct.pack('<768f',*json.loads(vec))
 print(k,len(d),'old stable',len(before),'new',len(set(d)-set(before)))
 if k=='qv':
  sample=sorted(set(d)-set(before))
  for id in (sample[0],sample[len(sample)//2],sample[-1]):
   assert q("select id::text from haystack_questions_vec order by embedding <=> (select embedding from haystack_questions_vec where id='"+id+"') limit 1")[0][0]==id
  print('new question self-recall 3/3')
baseline=readzip('112');assert set(baseline.namelist())==set(z.namelist()) and all(z.read(k)==baseline.read(k) for k in z.namelist());print('All family data identical to 1.1.2/3')
print('runs',len(extra['runs']),'mistakes',len(extra['mistakes']),'images',sum(x.endswith('.img') for x in z.namelist()))

