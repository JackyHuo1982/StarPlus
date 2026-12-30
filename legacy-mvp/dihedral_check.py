"""Verify explicit vector arithmetic without interpreting the problem statement."""
from fractions import Fraction
import re

_FRAC=r"\\(?:d|t)?frac"
_DIGITS=r"\d{1,7}"


def _clean(s):
    if not isinstance(s,str) or len(s)>4096 or re.search(r"\d\s+\d",s):
        raise ValueError()
    s=re.sub(r"\s+","",s.translate(str.maketrans("−–—，（）＝","---,()=")))
    for term in ("$",r"\left",r"\right",r"\(",r"\)",r"\[",r"\]"):
        s=s.replace(term,"")
    s=re.sub(r"\\sqrt(\d)(?!\d)",r"\\sqrt{\1}",s)
    return re.sub(r"\\(?:d|t)?frac(\d)(\d)(?!\d)",r"\\frac{\1}{\2}",s)


def _q(text):
    if re.fullmatch(r"[+-]?\d{1,7}(?:\.\d{1,6}|/\d{1,7})?",text):
        return Fraction(text)
    if m:=re.fullmatch(rf"([+-]?){_FRAC}\{{([+-]?{_DIGITS})\}}\{{({_DIGITS})\}}",text):
        return Fraction(int(m[2]),int(m[3]))*(-1 if m[1]=="-" else 1)
    raise ValueError()


def _dot(a,b):
    return sum(u*v for u,v in zip(a,b))


_VECTOR=r"(\\(?:overrightarrow|vec)\{[A-Z]{2}\}|\\(?:boldsymbol|mathbf|vec)(?:[a-z]|\{[a-z]\})(?:_(?:\d|\{\d{1,2}\}))?)"
_VECTOR_DEF=re.compile(_VECTOR+r"=\(([^,()]{1,36}),([^,()]{1,36}),([^,()]{1,36})\)")
_PRODUCT=re.compile(_VECTOR+r"\\cdot"+_VECTOR+r"=(-?\d{1,6})(?=$|[。，,；;且和])")


def _dot_error(steps):
    vectors={}
    products=[]
    for raw in steps:
        s=_clean(raw)
        if re.search("斜坐标|非正交|仿射坐标|另建|重建|更换坐标",s):
            return None
        if re.search("假设|假如|若|如果|反设|错误|并非|不是|不成立",s):
            continue
        for m in _VECTOR_DEF.finditer(s):
            if m.start() and s[m.start()-1] not in "：:。；;,=，" and not ("\u4e00"<=s[m.start()-1]<="\u9fff"):
                continue
            if m.start() and s[m.start()-1]=="=" and "\\times" in s[:m.start()]:
                continue
            try:
                value=tuple(_q(t) for t in m.groups()[1:])
            except (ValueError,ArithmeticError):
                value=None
            vectors.setdefault(m[1],set()).add(value)
        for m in _PRODUCT.finditer(s):
            if m.start() and not ("\u4e00"<=s[m.start()-1]<="\u9fff" or s[m.start()-1] in "：:。；;,，"):
                continue
            products.append(m.groups())
    for a,b,num in products:
        if len(vectors.get(a,()))==len(vectors.get(b,()))==1:
            if None in vectors[a] or None in vectors[b]:continue
            product=_dot(next(iter(vectors[a])),next(iter(vectors[b])))
            if product!=int(num):
                a,b=(re.sub(r"\\[a-z]+\{([A-Z]{2})\}|\\(?:boldsymbol|mathbf|vec)",r"\1",label) for label in (a,b))
                return dict(scope="vector_arithmetic",result="failed",
                    reason=f"根据所列分量，向量{a}和{b}的点积应为{product}而非{num}。请核对分量与点积。")


_TRIPLE=r"\(([^,()]{1,32}),([^,()]{1,32}),([^,()]{1,32})\)"
_COMBINE=re.compile(_TRIPLE+r"([+-])((?:\\frac\{\d{1,6}\}\{\d{1,6}\}|\d{1,6}(?:/\d{1,6})?)?)(?:\\cdot|\*)?"+_TRIPLE+"="+_TRIPLE+r"(?=$|[，,；;。])")


def affine_issue(steps):
    """Check explicit equality of rational triples. No inferred coordinates."""
    for i,raw in enumerate(steps,1):
        try:
            s=_clean(raw)
            if re.search("假设|假如|若|如果|反设|错误|并非|不是|不成立",s):
                continue
            for m in _COMBINE.finditer(s):
                if m.start() and s[m.start()-1] not in "=，,：:。；;":
                    continue
                vals=m.groups()
                ratio=_q(vals[4] or "1")*(1 if vals[3]=="+" else -1)
                for j in range(3):
                    expected=_q(vals[j])+ratio*_q(vals[5+j])
                    if _q(vals[8+j])!=expected:
                        return dict(scope="vector_arithmetic",result="failed",
                            reason=f"第{i}步向量相加的第{j+1}个分量按所列算式应为{expected}。请重新逐坐标乘加。")
        except (ValueError,ArithmeticError):
            continue


def dot_issue(steps):
    """Compare only unambiguous dot products with stated component values."""
    if not isinstance(steps,(list,tuple)) or len(steps)>64:
        return None
    try:
        return _dot_error(steps)
    except (ValueError,ArithmeticError):
        return None
