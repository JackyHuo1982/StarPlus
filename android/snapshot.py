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
with psycopg.connect('dbname=starplus user=starplus host=127.0.0.1 port=55436',options='-c default_transaction_read_only=on') as c:
 c.execute('set transaction isolation level repeatable read read only')
 buf=io.BytesIO()
 with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED,compresslevel=7) as z:
  def add(k,v):z.writestr(k,j(v))
  roles={}
  assert c.execute('select count(distinct owner_id) from solve_runs').fetchone()[0]<=1
  assert c.execute('select count(distinct user_id) from user_mistakes').fetchone()[0]<=1
  assert c.execute('select count(distinct id) from (select owner_id as id from solve_runs union select user_id from user_mistakes) a').fetchone()[0]<=1
  def query(q):return c.execute(q).fetchall()
  extra={'difficulty':{str(k):v for k,v in query("select id,difficulty from questions where publish_status='published'")},
    'points':{str(k):dict(code=code,hint=h) for k,code,h in query("select id,code,distinguish_hint from exam_points")},
    'nodes':{str(k):dict(code=code,type=t,books=[]) for k,code,t in query('select id,code,node_type from knowledge_nodes')},
    'mistakes':{},'papers':[]}
  for k,ed,vol,grade,ch,page in query('select knowledge_id,edition,volume,grade,chapter_title,page_no from knowledge_textbook_refs join textbook_catalog on id=textbook_id'):
   if str(k) in extra['nodes']:extra['nodes'][str(k)]['books'].append(' '.join(str(x) for x in (ed,grade,vol,ch,page) if x))
  for row in query('select id,title,created_at,items,grades from practice_papers'):
   extra['papers'].append(dict(zip(('id','title','created_at','items','grades'),row)))
  def compact(s):return re.sub(r'\s+','',s or '')
  def candidate_text(s):
   # Candidate list only. Never use an approximate match as the original answer.
   s=re.sub(r'^\s*[一二三四五六七八九十]+、[^\n]{1,50}共[^\n]{1,40}\n','',s or '')
   return re.sub(r'_{2,}','__',compact(s))
  solved=query("select solve_id,perception_json->>'stem_md' from solve_snapshots where jsonb_array_length(steps_json)>0")
  for k,sid,n,err,dt,lv,path,created in query('select m.id,l.solve_id,m.private_stem_md,m.error_type,m.next_review_at,m.mastery_level,m.original_media_key,m.created_at from user_mistakes m left join learning_links l on l.mistake_id=m.id'):
   r=extra['mistakes'][str(k)]=dict(solve_id=sid,note='',error_type=err,next_review_at=dt,mastery_level=lv,created_at=created,attempts=[],notes=[])
   if path:
    matches=c.execute("select a.object_key,s.solve_id from media_assets a left join solve_runs s on s.asset_id=a.id and s.owner_id=a.owner_id where '/api/v2/assets/'||a.id::text=%s and a.deleted_at is null order by s.created_at",(path,)).fetchall()
    if matches and not sid:
     for _,candidate in matches:
      if candidate and n and any(candidate==v and compact(n)==compact(stem) for v,stem in solved):
       sid=candidate;r['solve_id']=sid;r['source']='asset_and_stem';break
    f=(orig/'media'/(matches[0][0] if matches else path)).resolve()
    if f.is_relative_to((orig/'media').resolve()) and f.is_file():
     r['img']=str(k)+'.img';z.write(f,r['img'])
   if not sid and n and not path:
    options=query('select distinct solve_id from solve_snapshots where perception_json->>\'stem_md\'='+sql.Literal(n).as_string(c)+' and jsonb_array_length(steps_json)>0')
    if len(options)==1:r['solve_id']=options[0][0];r['source']='exact_stem'
   if not r['solve_id'] and n:
    r['candidates']=[v for v,stem in solved if len(candidate_text(n))>=32 and candidate_text(n)==candidate_text(stem)]
  for k,ans,src,status,ts in query('select id,user_wrong_answer,error_source,status,updated_at from user_mistakes'):
   extra['mistakes'][str(k)].update(wrongAnswer=ans,errorSource=src,status=status,updatedAt=ts)
  for k,path,cause,note in query('select mistake_id,path,cause,note from learning_notes'):
   if str(k) in extra['mistakes']:
    mi=extra['mistakes'][str(k)];mi['notes'].append(dict(path=path,cause=cause,note=note))
    if not path:mi['note']=note
  for k,at,ok,hint,path,d,aid,answer,sec in query('select mistake_id,created_at,is_correct,used_hint,path,difficulty,id,submitted_answer,time_spent_sec from mistake_attempts left join learning_results on id=attempt_id order by created_at'):
   if str(k) in extra['mistakes']:extra['mistakes'][str(k)]['attempts'].append(dict(created_at=at,is_correct=ok,used_hint=hint,path=path,difficulty=d,id=aid,submitted=answer,seconds=sec))
  extra['feedback']=[dict(zip(('solve_id','step_id','level','at','revision'),r)) for r in query('select solve_id,step_id,level,created_at,revision from step_feedback_logs')]
  extra['published']={key:body for key,body in query("select plugin_key,content_md from prompt_plugins where is_active and status='published' order by version")}
  extra['published'].update({key:body for key,body in query('select level,system_prompt_md from step_explain_templates where is_active order by template_version')})
  print('private linked',sum(bool(r['solve_id']) for r in extra['mistakes'].values()),'private images',sum('img' in r for r in extra['mistakes'].values()))
  extra['version']=112
  extra['explanations']=[dict(zip(('solve_id','revision','step_id','level','text','at'),r)) for r in query("select solve_id,revision,step_id,level,content_md,created_at from step_explanations where status='completed' order by created_at desc")]
  extra['indexes']=[dict(zip(('name','model','dimensions','status'),r)) for r in query('select index_name,embedding_model,embedding_dim,status from retrieval_state')]
  vector_sql="select v.id,v.embedding::text from haystack_questions_vec v join questions q on q.id=v.id and q.current_version=v.content_version where q.publish_status='published' and v.embedding is not null"
  extra['pendingVectors']=[k for k, in query("select id from questions where publish_status='published' except select id from ("+vector_sql+") synced")]
  extra['versions']={str(k):v for k,v in query("select id,current_version from questions where publish_status='published'")}
  if extra['pendingVectors']:raise RuntimeError('Published question vectors are incomplete')
  if query("select count(*) from exam_points e left join haystack_exam_points_vec v on e.id=v.id and v.content_version=e.content_version where e.status='published' and v.embedding is null")[0][0]:raise RuntimeError('Exam point vectors are incomplete')
  print('pending vectors',len(extra['pendingVectors']),'optional matches',sum(bool(x.get('candidates')) for x in extra['mistakes'].values()))
  roles['budget']=c.execute('select thinking_budget from solve_limits').fetchone()[0] or 0

  for role,model,url,enc,temp in c.execute('select role_key,model_name,base_url,api_key_encrypted,temperature from model_configs where enabled'):
   assert url=='https://cn-beijing.maas.qianwenaiapi.com/compatible-mode/v1'
   roles[role]=dict(model=model,key=cipher.decrypt(enc),temperature=float(temp))
  assert len(roles)==5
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
  hist=[];seen=set()
  for sid,p,idea,steps,ans,pits,pts,at,obj,rev,parent,action,method,rel in c.execute('select s.solve_id,s.perception_json,s.idea_md,s.steps_json,s.answer_md,s.pitfalls_json,s.exam_points_json,s.updated_at,a.object_key,s.revision,r.parent_solve_id,r.action,r.method_summary,s.related_questions_json from solve_snapshots s join solve_runs r using(solve_id) left join media_assets a on a.id=r.asset_id and a.deleted_at is null order by s.updated_at desc'):
   if not p or not steps or sid in seen:continue
   seen.add(sid)
   item=dict(id=str(sid),meta=p,revision=rev,parent=parent,action=action,method=(method or {}).get("method_name") if isinstance(method,dict) else None,at=str(at),stepMeta=steps,idea=idea,steps=[x['text'] for x in steps],answer=ans,pitfalls=pits,points=[x['name'] for x in pts or []],pointIds=[x.get('id') for x in pts or []],date=str(at)[:10])
   if obj:
    f=(orig/'media'/obj).resolve();assert f.is_relative_to(orig/'media')
    if f.is_file():z.write(f,str(sid)+'.img');item['img']=str(sid)+'.img'
   hist.append(item)
  extra['runs']=[]
  history={x['id']:x for x in hist}
  for sid,ts,rev,status,err,verified,asset,perception,crops,related in c.execute("select r.solve_id,r.created_at,r.revision,r.status,r.error_code,r.verification_status,r.asset_id,s.perception_json,s.cropped_diagrams_json,s.related_questions_json from solve_runs r left join solve_snapshots s using(solve_id) order by r.created_at desc"):
   run=dict(id=sid,at=ts,revision=rev,status=status,error=err,verification=verified,asset=asset)
   if str(sid) not in history:
    run.update(meta=perception,excluded='missing_snapshot' if perception is None else 'no_complete_steps')
    if asset:
     a=c.execute("select object_key from media_assets where id=%s and deleted_at is null",(asset,)).fetchone()
     if a:
      f=(orig/'media'/a[0]).resolve()
      if f.is_relative_to((orig/'media').resolve()) and f.is_file():
       run['img']=str(sid)+'.img';z.write(f,run['img'])
   else:history[str(sid)].update(verification=verified,relatedSnapshot=related)
   run['figures']=[]
   for crop in crops or []:
    if not crop.get('asset_id'):continue
    a=c.execute("select object_key from media_assets where id=%s and deleted_at is null",(crop['asset_id'],)).fetchone()
    if a:
     f=(orig/'media'/a[0]).resolve()
     if f.is_relative_to((orig/'media').resolve()) and f.is_file():
      filename=str(crop['asset_id'])+'.img'
      if filename not in z.namelist():z.write(f,filename)
      run['figures'].append(dict(img=filename,bbox=crop.get('bbox')))
   extra['runs'].append(run)
  print('history',len(hist),'runs',len(extra['runs']));add('history',hist);add('extra',extra)
  for t,name in [('haystack_exam_points_vec','pv'),('haystack_questions_vec','qv')]:
   print(name,c.execute('select count(*) from '+t+' where embedding is not null').fetchone()[0])
   with z.open(name,'w') as o:
    for id,vec in c.execute(vector_sql+' order by v.id' if name=='qv' else 'select id,embedding::text from '+t+' where embedding is not null order by id'):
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
 Path('build/mobile112.spx').write_bytes(content)
 print('spx',len(content))

