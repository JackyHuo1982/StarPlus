"""Query-only textbook terminology and independent evidence from published tags."""
import re
import unicodedata
from collections import Counter


_IONS = {"Fe2+": "亚铁离子", "Fe3+": "铁离子", "Cu2+": "铜离子",
         "OH-": "氢氧根离子", "H+": "氢离子", "SO42-": "硫酸根离子",
         "CO32-": "碳酸根离子", "NH4+": "铵根离子"}
_COMMANDS = {"angle": "角", "triangle": "三角形", "perp": "垂直", "parallel": "平行",
             "sqrt": "根号", "sin": "正弦", "cos": "余弦", "tan": "正切",
             "cong": "全等", "sim": "相似", "Delta": "Δ"}
_LATEX = re.compile(r"\\([A-Za-z]+)")
_SYMBOLS = str.maketrans({"△":"三角形","∠":"角","⊥":"垂直","∥":"平行","≌":"全等","²":"平方"})


def math_terms(stem: str) -> set[str]:
    """Map notation in the question (excluding answer choices) to catalog terms."""
    text = unicodedata.normalize("NFKC", stem.replace("²", "^2")).replace("−", "-")
    text = re.split(r"(?:^|\s)A[.、]", text, maxsplit=1)[0]
    text = re.sub(r"\\(?:left|right|quad|qquad)\b|\\[,;! ]|[\s$]", "", text)
    text = re.sub(r"\\(?:d|t)?frac\{([^{}]+)\}\{([^{}]+)\}", r"\1/\2", text)
    text = text.replace("^{2}", "^2").replace(r"\sin", "sin").replace(r"\cos", "cos")
    terms = set()
    for name, pattern in (("交集", r"交集|∩|\\(?:big)?cap(?![a-z])"),
                          ("并集", r"并集|∪|\\(?:big)?cup(?![a-z])"),
                          ("补集", r"补集|∁|\\complement(?![a-z])")):
        if re.search(pattern, text):
            terms.update((name, "集合的基本运算"))
    if "分段函数" in text or re.search(r"(?:[fgh]\(x\)|y)=(?:(?:\\\{)?\\begin\{cases\}|\\?\{[^}]{1,100}(?:x[<>≤≥]|x\\[gl]e))", text):
        terms.add("分段函数")
    for kind, sign in (("奇函数", "-"), ("偶函数", r"\+?")):
        if kind in text or re.search(r"([fgh])\(-x\)=" + sign + r"\1\(x\)(?![+\-*/^])", text):
            terms.update((kind, "函数的奇偶性"))
    if "奇偶性" in text and ("函数" in text or "(x)" in text):
        terms.add("函数的奇偶性")
    if ("判别式" in text or re.search(r"b\^?2-4ac", text)
            or (re.search(r"一元二次方程|x\^2[^。]{0,60}=0", text)
                and re.search(r"实数根|实根|重根|根的情况|根的个数", text))):
        terms.update(("判别式", "根的判别式"))

    # Triangle context and multiple related quantities distinguish laws from trig values.
    triangle = re.search(r"(?:三角形|△|Δ|\\triangle)ABC|解三角形", text)
    sine = "正弦定理" in text or re.search(r"[abc]/sin[ABC]=[abc]/sin[ABC]|sin[ABC]/[abc]=sin[ABC]/[abc]", text)
    cosine = "余弦定理" in text or re.search(r"[abc]\^?2\+[abc]\^?2-2[abc]{2}cos[ABC]", text)
    if triangle:
        sides = set(re.findall(r"(?<![A-Za-z])([abc])=(?=[0-9\\√])", text))
        angles = set(re.findall(r"(?<![A-Za-z])(?:sin|cos)?([ABC])=(?=[0-9\\√])", text))
        if len(sides) == 3 or (len(sides) == 2 and angles - {s.upper() for s in sides}):
            cosine = True
        if sides and (len(angles) >= 2 or (len(sides) == 2 and angles & {s.upper() for s in sides})):
            sine = True
    if sine:
        terms.update(("正弦定理", "解三角形"))
    if cosine:
        terms.update(("余弦定理", "解三角形"))
    return terms


def normalize(text, subject):
    """Never change a persisted document, the displayed stem, or its exact-match key."""
    if subject not in ("数学","物理","化学"):
        return text
    if subject=="化学":
        text=re.sub(r"\\ce\s*\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}",
                    lambda m:_IONS.get(re.sub(r"[\s^_{}]", "", m[1]), m[1]), text)
    text=text.translate(_SYMBOLS)
    text=_LATEX.sub(lambda m:_COMMANDS.get(m[1], " "),text)
    text=re.sub(r"\^\s*(?:\{2\}|2(?!\d))","平方",text)
    text=re.sub(r"[$\\{}_\s]","",text)
    return re.sub(r"角[A-Z]{1,3}的?平分线","角平分线",text)


def keywords(text, subject):
    """Remove formatting and answer options from the topical comparison only."""
    lead=re.split(r"(?:^|\s)A[．.、]",text,maxsplit=1)[0]
    normalized=normalize(lead,subject)
    normalized=re.sub(r"三角形[A-Z]{3}", "三角形", normalized)
    return re.sub(r"(三角形)(?:和?三角形)+",r"\1","".join(re.findall(r"[\u4e00-\u9fff]+",normalized)))


def shared_terms(text):
    return {text[i:i+4] for i in range(len(text)-3) if '三角形' not in text[i:i+4]}


def enrich(text,subject):
    """Append only new symbol glosses, not another copy of the stem."""
    if subject not in ("数学","物理","化学"):
        return text
    normalized=normalize(text,subject)
    additions=[term for term in dict.fromkeys([*_COMMANDS.values(),*_IONS.values(),"平方","角平分线"])
               if len(term)>1 and term in normalized and term not in text]
    return text+"\n符号释义："+"、".join(additions) if additions else text


def support(questions, published, subject, stage, exact, excluded, semantic, min_score):
    """Only corroborate with several distinct, strongly matching published questions."""
    from catalog import plain
    counts=Counter()
    if not stage:
        return counts
    seen=set()
    for q in questions[:3]:
        if q.get("subject")!=subject or q.get("school_stage")!=stage or q.get("id")==excluded:
            continue
        if not (q.get("lexical_score",0)>=.25 or (semantic and q.get("vector_score",0)>=min_score)):
            continue
        stem=plain(q["stem"])
        key=re.sub(r"^\s*\d+[.、．]\s*", "", unicodedata.normalize("NFKC",stem))
        if stem==exact or key in seen:
            continue
        seen.add(key)
        counts.update(set(q.get("codes",())) & published.keys())
    return Counter({code:n for code,n in counts.items() if n>=2})
