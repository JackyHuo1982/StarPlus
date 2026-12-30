"""Locate subquestions in the transcription without repeating OCR text."""
import re
from difflib import SequenceMatcher
from unicodedata import normalize

from perception_contract import QUESTION_TYPES, type_key
from question_taxonomy import classify

MARK=re.compile(r"(?P<letter>[（(](?:[ⅰ-ⅹ]|i{1,3}|iv|vi{0,3}|ix|x|[a-h])[)）])|(?P<bracket>[（(]\s*(?:[1-9]\d?|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]|I{1,3}|IV|VI{0,3})\s*[)）])|(?P<decimal>(?<!\S)[1-9]\d?[.、．](?!\d))|(?P<circle>[①-⑳])|(?P<cn>第[一二三四五六七八九十\d]+问)")
ROMAN="ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ"
def ordinal(label):
    x=label.strip("第问（()） .、．")
    if x.isdecimal() and len(x)<=3:return int(x)
    for seq in ('abcdefgh',('i','ii','iii','iv','v','vi','vii','viii','ix','x'),ROMAN.lower(),ROMAN,'一二三四五六七八九十','①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳',('I','II','III','IV','V','VI','VII','VIII')):
        if x and x in seq:return seq.index(x)+1
    return -1

def classify_task(kind,stem,children=()):
    """Use only this node's text; a proof in a child must not retag the material."""
    if children and len({node["type"] for node in children})>1:
        kind="mixed"
    return classify(kind,stem)


def _number(value):
    # NFKC equates full-width brackets and Roman numerals, but would also
    # collapse ① into 1. Keep circled numbers distinct from their parents.
    compact=re.sub(r"\s+","",str(value))
    # Providers may return a complete source path, e.g. a parent number
    # followed by a circled or Roman numeral. Match in source order.
    labels=list(MARK.finditer(compact))
    if len(labels)>1 and "".join(m[0] for m in labels)==compact:
        compact=labels[-1][0]
    if re.fullmatch("[①-⑳]",compact):
        return compact
    label=normalize("NFKC",compact).rstrip(".、")
    return f"({label})" if label.isdecimal() else label


def _flat(items):
    for item in items or ():
        if isinstance(item,dict):
            yield item
            if isinstance(item.get("children"),list):
                yield from _flat(item["children"])


def normalize_tree(tree,*,hints=None,boxes=()):
    """Label the server-built tree in source order. Never import hint text or ids."""
    items=list(_flat(tree))
    pool=[h for h in _flat(hints) if isinstance(h.get("number"),(str,int))] if isinstance(hints,list) else []
    matcher=SequenceMatcher(None,[_number(x["number"]) for x in items],
                           [_number(h["number"]) for h in pool],autojunk=False)
    matched={i+k:pool[j+k] for i,j,n in matcher.get_matching_blocks() for k in range(n)}
    # Bottom-up so that a parent sees the final types of all children.
    for i in reversed(range(len(items))):
        item=items[i]
        # Older saved turns may contain fields outside the current contract.
        for field in item.keys() - {"id","number","type","content","images","children"}:
            del item[field]
        hint=matched.get(i,{})
        images=hint.get("images")
        if isinstance(images,list):
            item["images"]=[n for n in images if type(n)==int and 0<=n<len(boxes)]
        raw=hint.get("type") or hint.get("question_type") or item.get("type")
        kind=type_key(raw)
        if not kind:
            kind=type_key(item.get("type")) or "answer"
        if kind in ("answer","mixed") and not item.get("children"):
            kind=type_key(item.get("type")) or kind
        key=classify_task(kind,item.get("content",""),item.get("children"))
        item["type"]=QUESTION_TYPES[key]
    return tree


def split(stem,hints=None,boxes=()):
    tree=_split(stem,hints,boxes)
    if not tree:return {}
    normalize_tree(tree["sub_questions"],hints=hints,boxes=boxes)
    return tree

def _split(stem,hints,boxes,*,prefix="q",used=()):
    hints=[h for h in hints if isinstance(h,dict) and isinstance(h.get("number"),str)] if isinstance(hints,list) else []
    chains={}
    best=[]
    for m in MARK.finditer(stem):
        no=ordinal(m[0])
        if no<1 or not stem[m.end():].strip():continue
        group=m.lastgroup
        if group=='bracket' and not re.search(r'\d',m[0]):group='roman'
        if group=='letter' and re.search('[ivxⅰ-ⅹ]',m[0]):group='lower_roman'
        if group in used:continue
        tail=stem[m.end():].lstrip()
        if group in ('bracket','roman','letter','lower_roman') and m.start() and re.match(r"[A-Za-z_]",stem[m.start()-1]):continue
        if group in ('bracket','roman','letter','lower_roman') and stem[:m.start()].count("$")%2:continue
        if group=='bracket' and (tail[0] in "，。；、,.;=+-*/$" and not re.match(r'^\$[^$]+\$[，, ]*(?:求|证明|若|已知|设)',tail)):
            if not (len(hints)>1 and any(ordinal(h['number'])==no for h in hints)):continue
        if group in ('bracket','roman','letter','lower_roman') and m.start() and stem[m.start()-1] in '第问由据用':continue
        if group=='circle' and (re.search('下列结论|条件①|给出下列|正确的序号|填序号',stem)):continue
        chain=chains.setdefault(group,[])
        if chain and ordinal(chain[-1][0])+1!=no:
            if no==ordinal(chain[-1][0]):continue
            chain.clear()
        chain.append(m)
        if len(chain)<2:continue
        if group=='decimal' and not re.search('阅读|完成|回答|小题|据此|下图|下列各题',stem[:chain[0].start()]) and len(hints)<2:continue
        if group=='circle':
            spans=[stem[a.end():b.start() if b else None] for a,b in zip(chain,chain[1:]+[None])]
            if not all(re.search(r'求|证[明：:]|试|请|判断|说明|写出|计算|分析|解释|比较|画出|回答|单选题|多选题|选择题|选出|[？?]',part) for part in spans):continue
        if not best or chain[0].start()<best[0].start() or (chain[0].start()==best[0].start() and len(chain)>len(best)):
            best=chain.copy()
    if len(best)<2 or re.search(r"(?:作文|写一篇文章)[\s\S]{0,500}要求[：:]\s*$",stem[:best[0].start()]):return {}
    parts=[]
    for j,m in enumerate(best):
        content=stem[m.end():best[j+1].start() if j+1<len(best) else None].strip()
        if not content:return {}
        key=f'{prefix}{j+1}'
        style='roman' if m.lastgroup=='bracket' and not re.search(r'\d',m[0]) else m.lastgroup
        if style=='letter' and re.search('[ivxⅰ-ⅹ]',m[0]):style='lower_roman'
        branch=_split(content,hints,boxes,prefix=key+'_',used=used+(style,))
        kind='证明题' if re.search('证明|求证|证[：:]',content) else '选择题' if re.search(r'A[.．、].*?B[.．、]',content,re.S) else '计算题' if re.search(r'求|计算',content) else '解答题'
        parts.append(dict(id=key,number=m[0],content=branch.get('common_stem',content),type='综合题' if branch else kind,
                          **({'children':branch['sub_questions']} if branch else {}),
                          images=[]))
    return dict(common_stem=stem[:best[0].start()].strip(),sub_questions=parts)


def nodes(tree,ancestors=()):
    result=[]
    for item in tree:
        result.append(dict(item,ancestors=list(ancestors)) if ancestors else item)
        if item.get("children"):
            parent={k:item.get(k,"") for k in ("id","number","content","type")}
            result.extend(nodes(item["children"],(*ancestors,parent)))
    return result

def leaves(tree):
    return [x for x in nodes(tree) if not x.get("children")]

def focus(meta,key):
    q=next((p for p in nodes(meta.get('sub_questions',[])) if p['id']==key),None)
    if not q:return None
    return "\n".join([meta.get("common_stem","")]+[x["number"]+" "+x["content"] for x in [*q.get("ancestors",[]),q]]).strip()
