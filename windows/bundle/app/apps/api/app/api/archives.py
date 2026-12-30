"""Parent-only encrypted, additive, versioned family archives."""
import hashlib, io, json, os, re, threading, zipfile
import psycopg
from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from app.core.config import get_settings
from app.core.security import require_admin, SecretCipher

router=APIRouter(prefix="/api/admin/archives",dependencies=[Depends(require_admin)])
BANK="question_import_batches questions question_versions exam_points question_exam_points knowledge_nodes knowledge_edges exam_point_knowledge_map textbook_catalog knowledge_textbook_refs haystack_questions_vec haystack_exam_points_vec index_outbox"
BOOK="user_mistakes mistake_attempts learning_links learning_notes learning_pairs learning_variants learning_results"
ACT="solve_runs solve_snapshots step_feedback_logs step_explanations whole_feedback_tickets model_calls"
CONFIG="model_configs speech_config"
EXTRA="retrieval_config retrieval_state prompt_plugins step_explain_templates deletion_audit_log solve_limits"
KINDS={"full":f"{BANK} media_assets {ACT} {BOOK} practice_papers {EXTRA} {CONFIG}",
       "study":f"media_assets {ACT} {BOOK} practice_papers","book":f"media_assets {BOOK}","bank":BANK}
MAGIC=b"STARPLUS108\0"
LIMIT=384*1024**2
guard=threading.Lock()

def connect():
    return psycopg.connect(str(get_settings().database_url).replace('+asyncpg','').replace('+psycopg',''),options='-c lock_timeout=3000')

def cipher(password,salt):
    if not 10<=len(password)<=200:
        raise ValueError()
    return AESGCM(hashlib.pbkdf2_hmac('sha256',password.encode(),salt,600000,32))

def media(name):
    root=get_settings().resolved_media_root.resolve()
    dest=(root/name).resolve()
    if not dest.is_relative_to(root) or not re.fullmatch(r'[\w/-]+\.(?:jpg|webp|png|jpeg|gif|avif)',name,re.I):
        raise ValueError()
    return dest

def encode(kind,password):
    buf=io.BytesIO()
    salt,iv=os.urandom(16),os.urandom(12)
    aes=cipher(password,salt)
    with connect() as db,zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED,compresslevel=2) as z:
        db.execute("set transaction isolation level repeatable read, read only")
        z.writestr('kind',kind)
        for table in KINDS[kind].split():
            where=""
            if table=="media_assets" and kind=="book":
                where=" where exists(select 1 from user_mistakes m where strpos(row_to_json(m)::text,t.id::text)>0)"
            if table=='index_outbox':
                where=" where status not in ('done','completed')"
            with z.open(table,'w') as out,db.cursor(name='archive_rows') as cur:
                cur.execute(f"select row_to_json(t)::text from public.{table} t"+where)
                for line, in cur:
                    if table in CONFIG.split():
                        obj=json.loads(line)
                        if obj['api_key_encrypted']:
                            obj['api_key_encrypted']=SecretCipher().decrypt(obj['api_key_encrypted'])
                        line=json.dumps(obj)
                    out.write(line.encode()+b'\n')
        for line in z.read('media_assets').splitlines() if 'media_assets' in z.namelist() else []:
            m=json.loads(line)
            if m['deleted_at']:continue
            raw=media(m['object_key']).read_bytes()
            if hashlib.sha256(raw).hexdigest()!=m['sha256_hash']:raise ValueError()
            if m['sha256_hash'] not in z.namelist():z.writestr(m['sha256_hash'],raw)
        if sum(i.file_size for i in z.infolist())>LIMIT*3:raise ValueError()
    if buf.tell()>LIMIT-128:raise ValueError()
    return MAGIC+salt+iv+aes.encrypt(iv,buf.getvalue(),MAGIC)

def restore(raw,password,apply):
    if len(raw)>LIMIT or not raw.startswith(MAGIC):raise ValueError()
    p=len(MAGIC)
    data=cipher(password,raw[p:p+16]).decrypt(raw[p+16:p+28],raw[p+28:],MAGIC)
    files=[]
    with zipfile.ZipFile(io.BytesIO(data)) as z,connect() as db:
        if len(z.infolist())>50000 or sum(i.file_size for i in z.infolist())>LIMIT*3:raise ValueError()
        kind=z.read('kind').decode()
        counts={}
        for table in KINDS[kind].split():
            if table=="solve_limits" and table not in z.namelist():continue
            total=added=0
            lines=z.read(table).splitlines()
            for i in range(0,len(lines),400):
                part=lines[i:i+400]
                total+=len(part)
                if table in ('media_assets','user_mistakes','solve_runs','index_outbox','model_configs','speech_config'):
                    objects=[json.loads(x) for x in part]
                    for obj in objects:
                        if table=='media_assets' and not obj['deleted_at']:
                            dest=media(obj['object_key'])
                            h=obj['sha256_hash']
                            if hashlib.sha256(z.read(h)).hexdigest()!=h:raise ValueError()
                            if dest.exists():
                                if hashlib.sha256(dest.read_bytes()).hexdigest()!=h:raise ValueError()
                            else:files.append((dest,h))
                        if table in CONFIG.split() and obj['api_key_encrypted']:
                            obj['api_key_encrypted']=SecretCipher().encrypt(obj['api_key_encrypted'])
                        if table in ('user_mistakes','solve_runs') and obj['published_qid'] and not db.execute("select 1 from questions where id=%s",(obj['published_qid'],)).fetchone():
                            raise HTTPException(409,'请先恢复对应的题库，再导入学习记录')
                    payload=json.dumps(objects,ensure_ascii=False)
                else:payload=(b'['+b','.join(part)+b']').decode()
                if table=='index_outbox':
                    cols='entity_id,entity_version,op_type,status,retry_count,last_error,next_retry_at,created_at,entity_type'
                    query=f"insert into index_outbox({cols}) select {cols} from json_populate_recordset(null::index_outbox,%s) t where not exists(select 1 from index_outbox a where (a.entity_type,a.entity_id,a.entity_version,a.op_type)=(t.entity_type,t.entity_id,t.entity_version,t.op_type))"
                    if not apply:continue
                else:
                    query=f"insert into public.{table} select * from json_populate_recordset(null::public.{table},%s)"
                added+=db.execute(query+" on conflict do nothing",(payload,)).rowcount
            counts[table]=[added,total]
        if apply:
            for dest,h in files:
                dest.parent.mkdir(exist_ok=True,parents=True)
                with dest.open('xb') as out:out.write(z.read(h))
        else:db.rollback()
    if apply and "solve_limits" in counts:
        from app.api.solve_limits import invalidate_limits
        invalidate_limits()
    return dict(kind=kind,counts=counts,media=len(files),applied=apply)

def run(fn,*args):
    if not guard.acquire(False):raise HTTPException(409,'已有备份任务，请稍后重试')
    try:return fn(*args)
    except HTTPException:raise
    except Exception:raise HTTPException(400,'请检查备份密码、文件完整性、数据版本或媒体文件，未覆盖已有记录') from None
    finally:guard.release()

@router.post('/export')
def export(kind:str=Form(...),password:str=Form(...)):
    return Response(run(encode,kind,password),media_type='application/octet-stream',headers={'Cache-Control':'no-store'})

@router.post('/restore')
def merge(file:UploadFile=File(...),password:str=Form(...),apply:bool=Form(False)):
    return run(restore,file.file.read(LIMIT+1),password,apply)
