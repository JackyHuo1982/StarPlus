"""Private, expiring question images. Keys are generated exclusively by the server."""
import base64,hashlib,io,json,os,re,secrets,time
from contextlib import nullcontext
import cancellation
from functools import lru_cache
from PIL import Image, ImageOps
from fastapi import Depends,HTTPException,Response
from pydantic import BaseModel, Field
from identity import student_id,throttle
from store import DATA,db,setting,model
from models import ask,GUARDS,VisionPrompt
from perception_contract import FEATURES, QUESTION_TYPES, SUBJECTS, key_for, perception_boxes, stage_for, is_choice
import question_parts
from solution import repair_math,read_json

bucket=os.getenv("STARPLUS_S3_BUCKET")
folder=DATA/"images"


@lru_cache
def s3():
    import boto3
    return boto3.client("s3",endpoint_url=os.getenv("STARPLUS_S3_ENDPOINT") or None)


def remove(key):
    if bucket:
        s3().delete_object(Bucket=bucket,Key="starplus/"+key)
    else:
        (folder/key).unlink(missing_ok=True)


def expire():
    with db() as c:
        rows=c.execute("SELECT id FROM sp_media WHERE expires<=? LIMIT 100",(int(time.time()),)).fetchall()
    for row in rows:
        remove(row["id"])
        with db(True) as c:
            c.execute("DELETE FROM sp_media WHERE id=?",(row["id"],))
    with db() as c:
        orphaned=c.execute("""SELECT i.id FROM sp_illustrations i WHERE i.created<?
             AND NOT EXISTS (SELECT 1 FROM questions q WHERE q.draft LIKE '%' || i.id || '%'
                             OR q.live LIKE '%' || i.id || '%')
             AND NOT EXISTS (SELECT 1 FROM catalog_history h WHERE h.kind='question'
                             AND h.body LIKE '%' || i.id || '%') LIMIT 25""",(int(time.time())-86400,)).fetchall()
    for item in orphaned:
        with db(True) as c:
            key=item["id"]
            match="%"+key+"%"
            if (not c.execute("SELECT 1 FROM questions WHERE draft LIKE ? OR live LIKE ?",(match,match)).fetchone()
                    and not c.execute("SELECT 1 FROM catalog_history WHERE body LIKE ?",(match,)).fetchone()):
                remove(key)
                c.execute("DELETE FROM sp_photo_index WHERE illustration=?",(key,))
                c.execute("DELETE FROM sp_illustrations WHERE id=?",(key,))


def save(uid,raw,diagram=False,illustration=False,fingerprint=None,*,key=None,conn=None):
    key=key or secrets.token_hex(20)
    if not re.fullmatch("[0-9a-f]{40}",key):
        raise ValueError("无效的图片编号。")
    if bucket:
        s3().put_object(Bucket=bucket,Key="starplus/"+key,Body=raw,ContentType=content_type(raw))
    else:
        folder.mkdir(exist_ok=True,parents=True)
        (folder/key).write_bytes(raw)
    try:
        with (nullcontext(conn) if conn is not None else db(True)) as c:
            if illustration:
                c.execute("INSERT INTO sp_illustrations VALUES (?,?)",(key,int(time.time())))
                if fingerprint:
                    c.execute("INSERT INTO sp_photo_index VALUES (?,?)",(key,fingerprint))
            else:
                c.execute("INSERT INTO sp_media VALUES (?,?,?,?)",(key,uid,int(time.time())+86400,int(diagram)))
    except Exception:
        remove(key)
        raise
    return key


def get(uid,key):
    with db() as c:
        row=c.execute("SELECT id,diagram FROM sp_media WHERE id=? AND uid=? AND expires>?",(key,uid,int(time.time()))).fetchone()
    if not row:
        raise HTTPException(404,"图片已过期或不能访问，请重新选图。")
    key=row["id"]
    data=s3().get_object(Bucket=bucket,Key="starplus/"+key)["Body"].read() if bucket else (folder/key).read_bytes()
    return data,bool(row["diagram"])


def content_type(raw):
    return "image/png" if raw.startswith(b"\x89PNG\r\n\x1a\n") else "image/jpeg"


def data_uri(raw):
    return "data:"+content_type(raw)+";base64,"+base64.b64encode(raw).decode()


def jpeg(img):
    dst=io.BytesIO()
    img.save(dst,format="JPEG",quality=94)
    return dst.getvalue()


def decode(uri):
    try:
        head,b64=uri.split(",",1)
        if head not in ("data:image/jpeg;base64","data:image/png;base64","data:image/webp;base64"):
            raise ValueError()
        with Image.open(io.BytesIO(base64.b64decode(b64,validate=True)),formats=("JPEG","PNG","WEBP")) as im:
            if im.width*im.height>12000000:
                raise ValueError()
            im=ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((2300,2300))
            im.info.clear()
            return im
    except (OSError,ValueError,Image.DecompressionBombError):
        raise ValueError("请使用有效的 JPG、PNG 或 WebP 图片，最多 1200 万像素。") from None




def clean(image,box):
    import numpy as np
    import cv2
    boxes=perception_boxes([box])
    if not boxes:
        return
    a,b,x,y=boxes[0]
    w,h=image.size
    dx,dy=max(12,w//24),max(12,h//20)
    crop=np.asarray(image.crop((max(0,int(a*w)-dx),max(0,int(b*h)-dy),min(w,int(x*w)+dx),min(h,int(y*h)+dy))))
    background=cv2.medianBlur(cv2.dilate(crop,np.ones((7,7),np.uint8)),21)
    corrected=cv2.divide(crop,np.maximum(background,1),scale=255)
    highlights=corrected>232
    corrected[highlights]=np.minimum(255,232+(corrected[highlights].astype(np.float32)-232)*1.5)
    dst=io.BytesIO()
    # If illumination correction erased thin dark lines, keep the unmodified crop.
    dark=np.max(crop,axis=2)<140
    lost=dark & (np.min(corrected,axis=2)>220)
    Image.fromarray(crop if lost.sum()>.12*dark.sum() else corrected).save(dst,format="PNG")
    return dst.getvalue()


class Photo(BaseModel):
    image:str=Field(max_length=5_800_000)
    subject:str|None=Field(default=None,max_length=20)
    grade:int|None=Field(default=None,ge=1,le=12)
    model_id:int|None=None


_DIAGRAM=re.compile(r"如图|见图|读图|下图|上图|右图|左图|图中|图示|图所示|图[甲乙丙丁\d]|下表|如表|表中|电路图|受力图")
_REACTION_REFERENCE=re.compile(r"(?:反应式|(?:化学|反应)方程式)(?:如(?:下)?图|见图)(?:所示)?")
_REACTION_ARROW=re.compile(r"(?:\\(?:x?rightarrow|longrightarrow|rightleftharpoons|to)\b|→|⇌|->)"
                           r"(?:\{(?:[^{}]|\{[^{}]*\})*\})?")


def complete_reaction(stem):
    """A fully transcribed reaction may be called a figure in the original caption."""
    if not _REACTION_REFERENCE.search(stem):
        return False
    remaining=_REACTION_REFERENCE.sub("",stem,count=1)
    if _DIAGRAM.search(remaining) or re.search(r"示意图|结构图|折线图|装置图|曲线图|键线式",remaining):
        return False
    body=re.split(r"(?:^|\n)\s*A\s*[.．、:：]",remaining,maxsplit=1)[0]
    for line in body.splitlines():
        arrow=_REACTION_ARROW.search(line)
        if not arrow or re.search(r"[?？]|缺失|待填|_{3,}",line):
            continue
        sides=(line[:arrow.start()],line[arrow.end():])
        if all(re.search(r"\\ce\{|[A-Z][a-z]?[0-9_]|[\u4e00-\u9fff]{2,}",s) for s in sides):
            return True
    return False


def references_diagram(stem):
    return bool(_DIAGRAM.search(stem) and not complete_reaction(stem))


def content_concerns(values):
    """Image crop metadata is optional. Do not discard concerns about diagram labels."""
    result=[]
    for item in values:
        note=str(item).strip()
        if not note:
            continue
        # Distractors may deliberately contradict the question. The vision
        # route flags unreadable text, never the scientific truth of an option.
        if (re.search(r"选项",note) and re.search(r"概念冲突|逻辑矛盾|知识性错误|表述错误|与题干矛盾|说法不符|表述不一致|与题干.{0,12}不一致",note)
                and not re.search(r"看不清|不清晰|读不|模糊|缺字|缺失|截断|遮挡|辨认|识别|字迹|无法确定",note)):
            continue
        # The OCR should not grade intentional errors or correct source prose.
        # Ignore editorial comments only if the model explicitly transcribed
        # what it could read and did not signal a recognition problem.
        if ((re.search(r"按(?:照)?(?:图中|可见|原图|原文|所见).{0,6}转录|原文如此转录",note) or "印刷错误" in note)
                and re.search("推断应为|印刷错误|文字错误|疑似应为|语病|表述错误|错别字",note)
                and not re.search("不清|模糊|缺|漏|截断|遮挡|辨认|识别|字迹|无法|不确定|看不|疑似为",note)):
            continue
        metadata=re.search(r"归一化|图框坐标|像素尺寸|原图尺寸|bbox|bounding box",note,re.I)
        content=re.search(r"题干|选项|条件|缺字|标注|示数|数值|坐标轴|刻度|角度|方位|题目|字迹|单位|上标|下标|小问|缺失|模糊|截断",note)
        if not metadata or content:
            result.append(note[:150])
    return result


def reading_concerns(stem,notes,with_original):
    """Ignore only typography or a suggested prose edit outside a poetry blank."""
    kept=[]
    for note in notes:
        # The model may speculate about the date of a clearly transcribed
        # passage. Keep the printed year and retain any actual OCR doubt.
        year=re.search(r"(?<!\d)\d{4}年",note)
        if (year and year[0] in stem and re.search("当前时间|当前年份|现在时间|当前日期|现实时间",note)
                and re.search("不符|不一致|预测|未来|冲突",note)
                and not re.search("模糊|不清|缺|漏|不完整|截断|无法|辨认|识别|遮挡|其他|不确定|选项",note)):
            continue
        if (stem.count("<u>")==stem.count("</u>")==1 and "画波浪线" in stem
                and len(note)<96 and "波浪线" in note and re.search("下划线|直线|横线|下画线",note)
                and re.search("显示|样式|格式|统一使用|实际[“‘]|实际为|实际是|实为|实际上是|实际为直线|标示|标注为|在图中为|实际画的是",note)
                and not re.search("缺|漏|未|不能|无法|不清|疑|模糊|截断|字迹|遮挡|位置|范围|辨认|识别|不确定|选项|不全",note)):
            continue
        normalized=note.replace("'",'"').replace("“",'"').replace("”",'"')
        quote=re.fullmatch(r"第[（(]?\d{1,2}[)）]?(?:小题|问)中\"([\u4e00-\u9fff]{3,18})\"疑似漏字[，,]应为\"([\u4e00-\u9fff]{4,19})\"[。]?",normalized)
        if (quote and with_original and "补写" in stem and "空缺" in stem
                and quote[1] in stem and len(quote[2])==len(quote[1])+1
                and any(quote[2][:i]+quote[2][i+1:]==quote[1] for i in range(len(quote[2])))
                and re.search(re.escape(quote[1])+r"“\s*(?:_{2,}|<u>\s*</u>)[^”]*”\s*[（(][^）)]{1,16}《[^》]+》",stem)):
            continue
        kept.append(note)
    return kept


def _only_last_option(note,n,letter):
    """Only a single, explicitly scoped missing option may be deferred."""
    text=re.sub(r"""['“‘"][^'“”‘’"\n，,。；;]{1,60}['”’"]""","",note)
    text=re.sub(r"\s+","",text)
    if len(text)>120 or not re.search("缺|不完整|不全|截断|中断|未完",text):
        return False
    m=re.match(rf"(?:第?[（(]?{n}[)）]?[小题问]*的?)?(?:末尾|最后一[项问])?(?:选项\s*{letter}|{letter}选项)",text)
    if not m:return False
    detail=text[m.end():].strip("，,。 ")
    return bool(detail and re.fullmatch(
        r"(?:内容|文字|句子|表述|部分|末尾|后半部分|后|仅显示|在图中|可能|被|有|已|不完整|残缺|缺失|不全|截断|缺少|宾语|未显示完整|未完整显示|或|后续|描述|无法辨认完整内容|无法辨认|无法确认|具体|指代对象|之后|于|在|中断|[，,。\s])+",detail))


def separate_fragment(stem,notes):
    """Drop only a reported preceding fragment before one independent numbered group."""
    if len(notes)!=1 or not isinstance(notes[0],str):return stem,notes
    note=notes[0]
    previous=re.search(r"上一题|前一题|题干上方|顶部|开头|前序材料",note)
    heads=list(re.finditer(r"(?m)^\s*\d{1,3}[.、．](?!\d)",stem))
    if len(heads)!=1:return stem,notes
    head=heads[0].start()
    prefix,main=stem[:head].strip(),stem[head:].strip()
    if prefix and not re.fullmatch(r"[（(]\d{1,2}[)）][^\n]+",prefix):return stem,notes
    if not prefix and not re.search("未予转录|已忽略|已排除|未转录",note):return stem,notes
    if re.search("选项|图示|另有|还有|此外|下方|底部|；|;|同时|正文|后文",note):return stem,notes
    nums=re.findall(r"(?m)^\s*[（(](\d{1,2})[)）]",main)
    if len(nums)<2 or list(map(int,nums))!=list(range(1,len(nums)+1)):return stem,notes
    refs=re.findall(r"第\s*[（(]?(\d{1,2})[)）]?\s*[题问]",note)
    if any(x in nums for x in refs):return stem,notes
    # Resolve scope by a unique item number and verbatim citations confined
    # to the isolated line. Never discard a doubt shared with the main body.
    item=re.match(r"[（(](\d{1,2})[)）]",prefix)
    citations=re.findall(r"[“「]([^”」\n]{1,48})[”」]",note)
    scoped=(item and refs==[item[1]] and citations
            and all(c in prefix and c not in main for c in citations)
            and not re.search(r"[。！？]\s*\S|(?:第|[（(])\s*[一二三四五六七八九]|[（(]\d+[)）].*[（(]\d+[)）]",note))
    if not scoped and (not previous or re.search("缺字|模糊|不清",note)):return stem,notes
    return main,[]


def incomplete_tail(stem, concerns):
    """Identify a missing list of alternatives in the last, independent subquestion."""
    parts=list(re.finditer(r"[（(]\s*([1-9])\s*[)）]",stem))
    if len(parts)<2 or [int(p[1]) for p in parts]!=list(range(1,len(parts)+1)):
        return ""
    tail=stem[parts[-1].end():]
    # A truncated option belongs only to the last question. Never waive a
    # separate doubt about an earlier condition, the body or the figure.
    options=re.findall(r"(?:^|\n)\s*([A-H])[.．、]",tail)
    if (len(options)>=2 and options==list("ABCDEFGH"[:len(options)])
            and re.search(r"(?:含有|属于|生成|表示|包括|是|为|等于|具有|存在|可用|可以用|截断|省略号|\.{3}|…)\s*[）)]?$",tail.strip())
            and all(_only_last_option(note,len(parts),options[-1]) for note in concerns)
            and (concerns or not tail.strip().endswith(("…","...")))):
        return f"第（{len(parts)}）问选项 {options[-1]} 内容不完整，请补拍末尾，暂不判断本问。"
    if not re.search(r"从.{0,50}条件.{0,50}选择?一",tail,re.S):
        return ""
    markers=re.findall(r"[①-⑨]",tail)
    if len(set(markers))<2 or len(set(markers))!=len(markers) or tail.count("条件")<2:
        return ""
    if any(not re.search(r"条件|①|②|③",x) or not re.search(r"缺|截断|未|没有|不全|不完整",x)
           or re.search(r"第一问|第[（(]?1|模糊|标注|学科|年级",x) for x in concerns):
        return ""
    if not concerns and not re.search(r"从条件\s*①.{0,10}条件\s*②",tail):
        return ""
    return f"第（{len(parts)}）问缺少备选条件的具体内容，无法唯一确定答案。请补拍包含备选条件的部分。"


def vision_prompt(instruction):
    return VisionPrompt(instruction+"\n"+(
        "仅依赖图表、结构或图形选项时 has_diagram=true。完整转录共用材料和选项，保留标记、上下标和条件，"
        "用<u>…</u>完整包住画线范围，勿将注释序号误当画线句。有且仅有一道完整题组时排除前后其他题的残片。按原图逐字转录，不校阅内容。只有影响求解且反复看图仍无法辨认的字符或缺失条件才写入 uncertain，写清位置和缺损类型。已读清的文字、标点样式、划线样式及对原文正误的推测均不报疑点。JSON 内反斜线双写。"
        +"\n"+GUARDS["vision"]))


def perceive(body,uid,*,defer_crops=False,defer_original=False):
    import solve_trace
    throttle("vision:"+uid,30)
    with db() as c:
        row=setting(c,"vision")
        if not body.model_id or body.model_id!=row["model_id"]:
            raise ValueError("请确认图片模型配置并刷新页面。")
        cfg=model(c,body.model_id)
    with solve_trace.span("image_preprocess") as prep:
        im=decode(body.image)
        raw=jpeg(im)
        prep.update(width=im.width,height=im.height,jpeg_bytes=len(raw))
    prompt=vision_prompt(row["body"])
    reply=ask(cfg,prompt,[{"type":"image_url","image_url":{"url":data_uri(raw)}},
              {"type":"text","text":"仅依据题图分类与转录，返回 JSON。"}])
    try:
        p=read_json(reply.strip().strip(chr(96)).removeprefix("json").strip())
        stem=repair_math((p.get("stem_md") or p.get("stem") or "").strip())
        # Older providers omit the flag. Explicit null is never a positive result.
        present=p.get("is_question",True if stem else None)
        if present is not True or not stem:
            present=False if present is False else None
            draft="" if present is False else stem.replace("\x00","")[:4000]
            doubts=p.get("uncertain") or []
            notes=[] if present is False else content_concerns(doubts if isinstance(doubts,list) else [])
            if present is None and not notes:
                notes=["未能辨认完整试题，请重新拍照、裁剪或补充题干。"]
            meta=dict(is_question=present,grade=None,subject=None,question_type=None,
                      stem_md=draft,has_diagram=False,boxes=[],features=[],uncertain=notes[:12])
            return dict(meta,subject="",question_type="综合题",perception_v2=meta,
                        school_stage=None,stem=draft,asset_id=None,cropped_diagrams=[])
        def question_count(s):
            # A passage may have a heading number, then (1), (2) subquestions.
            # Count each numbering style separately so a heading never fills a missing part.
            numbered=re.findall(r"(?:^|\s)([0-9]{1,3})[.．、](?!\d)",s)
            parts=re.findall(r"(?:^|\s)[（(]\s*([1-9]\d?)\s*[)）](?=\s*\S)",s)
            return max(len(set(numbered)),len(set(parts)))
        def options_complete(s):
            return all(re.search(r"(?:^|\s)"+k+r"\s*[.．、:：]",s) for k in "ABCD")
        lost_options=("is_question" not in p and is_choice(p.get("question_type"))
                      and not options_complete(stem))
        lost_sibling=re.search(r"完成.{0,8}小题|完成.{0,8}各题",stem) and question_count(stem)<2
        if lost_sibling or lost_options:
            # Recover omitted sibling questions with the same image, never an answer key.
            try:
                extra=ask(cfg,prompt,[{"type":"image_url","image_url":{"url":data_uri(raw)}},
                         {"type":"text","text":"请从底部向上检查有几组 A 至 D 选项，检查图的下方和右侧。"
                         "把材料、题号和全部选项一次按原顺序抄在同一个 stem_md 字段，选项以 A. B. C. D. 标注。"}])
                second=read_json(extra.strip().strip(chr(96)).removeprefix("json").strip())
                full=repair_math((second.get("stem_md") or second.get("stem") or "").strip())
                if (second.get("is_question",True) is True and len(stem)<len(full)<=4000 and (not lost_sibling or question_count(full)>=2)
                        and (not lost_options or options_complete(full))):
                    stem=full
                    if second.get("sub_questions"):
                        p["sub_questions"]=second["sub_questions"]
                    p["uncertain"]=second.get("uncertain") or p.get("uncertain",[])
                    p["has_diagram"]=bool(p.get("has_diagram") or second.get("has_diagram"))
            except (ValueError,AttributeError,TypeError,OSError):
                pass
            if (lost_sibling and question_count(stem)<2) or (lost_options and not options_complete(stem)):
                if not p.get("has_diagram"):
                    p["uncertain"]=["小问或选项可能不完整，请补充题面。"]
        if not 0<len(stem)<=4000 or "\x00" in stem:
            raise ValueError()
    except (TypeError,KeyError,AttributeError,ValueError):
        raise ValueError("题面不清或有多道题，请重新框选或手动输入。") from None
    uncertain=p.get("uncertain") or p.get("uncertain_spans") or []
    if not isinstance(uncertain,list):
        uncertain=[str(uncertain)]
    subject=key_for(p.get("subject"),SUBJECTS)
    stage=stage_for(p.get("grade"))
    year=p.get("grade") if type(p.get("grade")) is int and stage else None
    uncertain=[note for note in content_concerns(uncertain)
               if not re.fullmatch(r"(?:学段|年级)(?:不确定|未知|不详|无法判断|无法确定)[。]?",note)]
    if subject=="chinese":
        stem,uncertain=separate_fragment(stem,uncertain)
        uncertain=reading_concerns(stem,uncertain,p.get("has_diagram") is True)
    boxes=perception_boxes(p.get("boxes") or p.get("bbox"))
    features=p.get("features")
    features=[f for f in FEATURES if isinstance(features,list) and f in features]
    if type(p.get("has_diagram",False))!=bool or p.get("diagram_required")=="unknown":
        uncertain.append("请确认题目是否需要配图。")
    underline=(subject=="chinese" and re.search("画线句|划线句|画波浪线|画横线|加点字",stem)
               and not re.search(r"【画线】|【划线】",stem)
               and not any(len(re.findall(r"[\u4e00-\u9fffA-Za-z]",span)) >=
                           (2 if re.search("画线句|划线句",stem) else 1)
                           for span in re.findall(r"<u>(.*?)</u>",stem,re.S)))
    diagram=bool(underline or p.get("has_diagram") is True or (boxes and "is_question" not in p)
                 or references_diagram(stem) or p.get("diagram_required") in ("yes","unknown"))
    if (not boxes and not uncertain and features and all(f.endswith("_symbol") for f in features)
            and not p.get("diagram_required") and complete_reaction(stem)):
        diagram=False
    cancellation.check()
    key=secrets.token_hex(20) if defer_original else save(uid,raw,diagram)
    def make_crops():
        crops=[]
        for box in boxes:
            cancellation.check()
            data=clean(im,box)
            cancellation.check()
            if data:
                crops.append("/api/assets/"+save(uid,data,True))
        return crops
    tree=question_parts.split(stem,p.get("sub_questions"),boxes)
    kind=question_parts.classify_task(p.get("question_type"),
                                      tree.get("common_stem",stem),tree.get("sub_questions"))
    meta=dict(is_question=True,grade=stage,subject=subject,question_type=kind,stem_md=stem,
              has_diagram=diagram,boxes=boxes,features=features,uncertain=uncertain[:12])
    result=dict(meta,perception_v2=meta,stem=stem,school_stage=stage,grade=year,
                subject=SUBJECTS.get(subject,""),question_type=QUESTION_TYPES[kind],
                asset_id=key,cropped_diagrams=[])
    result.update(tree)
    if defer_original:
        result["_original"]=raw
    if boxes and diagram:
        if defer_crops:
            result["_pending_crops"]=make_crops
        else:
            result["cropped_diagrams"]=make_crops()
    return result


def photo_digest(raw):
    return "jpeg:"+hashlib.sha256(raw).hexdigest()


def published_original(raw,subject,stage=None):
    """Match only one approved full photo, never a crop or a private attachment."""
    from retrieval import school_stage
    with db() as c:
        keys=[r[0] for r in c.execute("SELECT illustration FROM sp_photo_index WHERE fingerprint=?",
                                     (photo_digest(raw),))]
        if not keys:
            return None
        found={}
        for key in keys:
            url="/api/illustrations/"+key
            for row in c.execute("""SELECT q.id,q.live FROM questions q JOIN sp_contributions s
                              ON q.id=s.question_id WHERE s.status='published' AND q.subject=?
                              AND q.live IS NOT NULL AND q.live LIKE ?""",(subject,"%"+key+"%")):
                item=json.loads(row["live"])
                if (item.get("media_urls")==[url] and (stage is None or school_stage(item["grade"])==stage)):
                    found[row["id"]]=item
    if len(found)==1:
        return next(iter(found.values()))
    return None


def illustration(key,admin=False):
    with db() as c:
        if not c.execute("SELECT 1 FROM sp_illustrations WHERE id=?",(key,)).fetchone():
            raise HTTPException(404,"配图不存在。")
        url="/api/illustrations/"+key
        if not admin and not any(url in json.loads(r[0]).get("media_urls",[]) for r in
                c.execute("SELECT live FROM questions WHERE live LIKE ?",("%"+key+"%",))):
            raise HTTPException(404,"配图尚未发布。")
    return s3().get_object(Bucket=bucket,Key="starplus/"+key)["Body"].read() if bucket else (folder/key).read_bytes()


class Illustration(Photo):
    fingerprint: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")


def install(app,admin_only):
    with db(True) as c:
        c.execute("CREATE TABLE IF NOT EXISTS sp_media(id TEXT PRIMARY KEY,uid TEXT,expires INTEGER,diagram INTEGER)")
        c.execute("CREATE TABLE IF NOT EXISTS sp_illustrations(id TEXT PRIMARY KEY,created INTEGER)")
        c.execute("CREATE TABLE IF NOT EXISTS sp_photo_index(illustration TEXT PRIMARY KEY,fingerprint TEXT NOT NULL)")
        c.execute("CREATE INDEX IF NOT EXISTS sp_photo_fingerprint ON sp_photo_index(fingerprint)")

    @app.get("/api/photo-index")
    def photo_index(uid:str=Depends(student_id)):
        # Match in the browser. Never send student photos or their hashes to this endpoint.
        hits={}
        with db() as c:
            keys={"/api/illustrations/"+r[0]:r[1] for r in c.execute("SELECT illustration,fingerprint FROM sp_photo_index WHERE fingerprint NOT LIKE 'jpeg:%'")}
            if keys:
                for row in c.execute("SELECT id,live FROM questions WHERE live IS NOT NULL"):
                    for url in json.loads(row[1]).get("media_urls",[]):
                        if url in keys:
                            hits.setdefault(keys[url],set()).add(row[0])
        return {fp:next(iter(ids)) for fp,ids in hits.items() if len(ids)==1}

    @app.post("/api/admin/illustrations",dependencies=[Depends(admin_only)])
    def save_illustration(body:Illustration):
        key=save(None,jpeg(decode(body.image)),illustration=True,fingerprint=body.fingerprint)
        return {"url":"/api/illustrations/"+key}

    @app.get("/api/admin/illustrations/{key}",dependencies=[Depends(admin_only)])
    def admin_image(key:str):
        return Response(illustration(key,True),media_type="image/jpeg")

    @app.get("/api/illustrations/{key}",dependencies=[Depends(student_id)])
    def public_image(key:str):
        return Response(illustration(key),media_type="image/jpeg")
    @app.post("/api/read")
    def read(body:Photo,uid:str=Depends(student_id)):
        return perceive(body,uid)

    @app.post("/api/v2/assets")
    def upload(body:Photo,uid:str=Depends(student_id)):
        throttle("upload:"+uid,30)
        return {"asset_id":save(uid,jpeg(decode(body.image)),True),"expires_in":86400}

    @app.get("/api/assets/{key}")
    def asset(key:str,uid:str=Depends(student_id)):
        raw=get(uid,key)[0]
        return Response(raw,media_type=content_type(raw),headers={"Cache-Control":"private,no-store"})
