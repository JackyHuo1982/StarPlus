from pathlib import Path
import sys,os,shutil,secrets,hashlib,json,subprocess,psycopg
from psycopg import sql
root=Path('C:/Program Files/StarPlus')
local=Path(os.environ['LOCALAPPDATA'])
orig=local/'StarPlus'
work=local/'StarPlusFamilyBuild-20261224'
bundle=work/'bundle'
data=work/'profile'
output=Path('D:/StarPlus 1.0/output/星奕辅导家庭安装包')
pwd=Path('D:/StarPlus 1.0/output/星奕辅导安装密码.txt')
def digest(path):
 return hashlib.sha256(path.read_bytes()).hexdigest()
def tables(c):
 return {n:c.execute(sql.SQL('select count(*) from {}').format(sql.Identifier(n))).fetchone()[0] for n, in c.execute("select tablename from pg_tables where schemaname='public'")}

import io,zipfile,struct,re
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
sys.path.insert(0,str(root/'app/apps/api'))
from app.core.security import SecretCipher
from dotenv import dotenv_values
cipher=SecretCipher(dotenv_values(orig/'.env')['STARPLUS_SECRET_KEY'])
assets=Path('app/assets')
assets.mkdir(parents=True,exist_ok=True)
j=lambda v:json.dumps(v,ensure_ascii=False,default=str,separators=(',',':'))
prompts={}
for f in (root/'app/apps/api/app/prompts').rglob('*.md'):
 prompts[f.stem]=re.sub(r'^---.*?---\s*','',f.read_text('utf-8-sig'),count=1,flags=re.S)
(assets/'prompts.json').write_text(j(prompts),'utf8')
web=root/'app/apps/web'
for f in (web/'js').glob('board_*.js'):
 (assets/f.name).write_text('(function(){'+f.read_text('utf8').replace('export function draw','function draw')+'\nwindow.'+f.stem+'=draw})();','utf8')
shutil.copyfile(web/'assets/starplus-logo.svg',assets/'logo.svg')
for name in ['katex/dist/katex.min.js','katex/dist/contrib/mhchem.min.js','marked/marked.min.js']:
 f=Path('tools/node_modules')/name
 shutil.copyfile(f,assets/f.name)
k=Path('tools/node_modules/katex/dist')
shutil.copyfile(k/'katex.min.css',assets/'katex.min.css')
(assets/'fonts').mkdir(exist_ok=True)
for f in (k/'fonts').glob('*.woff2'):shutil.copyfile(f,assets/'fonts'/f.name)
for n in ['katex','marked']:
 shutil.copyfile(next((Path('tools/node_modules')/n).glob('LICENSE*')),assets/(n+'.LICENSE'))
with psycopg.connect('dbname=starplus user=starplus host=127.0.0.1 port=55436',options='-c default_transaction_read_only=on') as c:
 c.execute('set transaction isolation level repeatable read read only')
 buf=io.BytesIO()
 with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED,compresslevel=7) as z:
  def add(k,v):z.writestr(k,j(v))
  roles={}
  for role,model,url,enc,temp in c.execute('select role_key,model_name,base_url,api_key_encrypted,temperature from model_configs where enabled'):
   assert url=='https://cn-beijing.maas.qianwenaiapi.com/compatible-mode/v1'
   roles[role]=dict(model=model,key=cipher.decrypt(enc),temperature=float(temp))
  assert len(roles)==4
  enabled,voice,rate,autoplay,cache,key=c.execute('select enabled,voice,rate,autoplay,cache_enabled,api_key_encrypted from speech_config').fetchone()
  roles['speech']=dict(enabled=enabled,voice=voice,rate=float(rate),autoplay=autoplay,cache=cache,key=cipher.decrypt(key) if key else roles['vision']['key'])
  roles['limits']=c.execute('select text_sec,diagram_sec,idle_sec from solve_limits').fetchone()
  add('config',roles)
  for name,query in {
   'bank':"select id,subject,grade_level,stem_md,answer_md,solution_md,question_type from questions where publish_status='published' order by id",
   'points':"select id,subject,grade_level,name,definition_md,common_pitfalls,general_tips from exam_points order by id",
   'nodes':'select id,name,subject,grade_level from knowledge_nodes',
   'edges':'select source_id,target_id,relation_type from knowledge_edges',
   'map':'select exam_point_id,knowledge_id from exam_point_knowledge_map',
   'links':'select question_id,exam_point_id from question_exam_points',
   'mistakes':'select id,private_stem_md,published_qid,mastery_level,error_type from user_mistakes order by created_at desc'
  }.items():
   rows=c.execute(query).fetchall();add(name,rows);print(name,len(rows))
  hist=[]
  for sid,p,idea,steps,ans,pits,pts,at,obj in c.execute('select s.solve_id,s.perception_json,s.idea_md,s.steps_json,s.answer_md,s.pitfalls_json,s.exam_points_json,s.updated_at,a.object_key from solve_snapshots s join solve_runs r using(solve_id) left join media_assets a on a.id=r.asset_id and a.deleted_at is null order by s.updated_at desc'):
   if not p or not steps:continue
   item=dict(id=str(sid),meta=p,idea=idea,steps=[x['text'] for x in steps],answer=ans,pitfalls=pits,points=[x['name'] for x in pts or []],date=str(at)[:10])
   if obj:
    f=(orig/'media'/obj).resolve();assert f.is_relative_to(orig/'media')
    if f.is_file():z.write(f,str(sid)+'.img');item['img']=str(sid)+'.img'
   hist.append(item)
  print('history',len(hist));add('history',hist)
  for t,name in [('haystack_exam_points_vec','pv'),('haystack_questions_vec','qv')]:
   with z.open(name,'w') as o:
    for id,vec in c.execute('select id,embedding::text from '+t+' where embedding is not null order by id'):
     o.write(str(id).encode('ascii'));o.write(struct.pack('<768f',*json.loads(vec)))
 vault=local/'StarPlusAndroidPrivate'
 vault.mkdir(exist_ok=True)
 passfile=vault/'家庭导入密码.txt'
 if not passfile.exists():passfile.write_text(secrets.token_hex(10),'ascii')
 salt,nonce=os.urandom(16),os.urandom(12)
 key=hashlib.pbkdf2_hmac('sha256',passfile.read_bytes(),salt,210000,32)
 payload=buf.getvalue()
 size=256*1024
 header=b'SPX2'+salt+struct.pack('>I',len(payload))
 box=AESGCM(key)
 content=header+b''.join(box.encrypt(struct.pack('>QI',0,i),payload[i:i+size],header) for i in range(0,len(payload),size))
 Path('release/StarPlus-Family.spx').write_bytes(content)
 print('spx',len(content))

