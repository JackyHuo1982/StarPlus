"""Reject only unambiguous false adjacent affine rearrangements in visible steps."""
from fractions import Fraction
import re

from local_formula import clean, require

_ADJACENT=re.compile(
    r"(?<!\$)(?P<open>\${1,2})(?P<before>[^$\n]{3,180})(?P=open)(?!\$)"
    r"\s*[,，]?\s*(?P<relation>(?:整理|化简|移项|展开|合并同类项|解)(?:后)?(?:可)?(?:得出|得到|得|为|成)|即)\s*[:：]?\s*"
    r"(?P<end>\${1,2})(?P<after>[^$\n]{3,160})(?P=end)(?!\$)"
)
_TOKEN=re.compile(r"\d{1,8}(?:\.\d{1,6})?|[xyztsuvwabcmnpqr()+*/-]")


def _add(a,b,factor=1):
    result=dict(a)
    for key,value in b.items():
        result[key]=result.get(key,0)+factor*value
    return {k:v for k,v in result.items() if v}


def _constant(value):
    require(set(value)<={""})
    return value.get("",Fraction(0))


class _Affine:
    def __init__(self,s):
        self.tokens=_TOKEN.findall(s)
        require(0<len(self.tokens)<=56 and "".join(self.tokens)==s)
        self.i=0

    def peek(self):
        return self.tokens[self.i] if self.i<len(self.tokens) else None

    def take(self):
        t=self.peek()
        require(t is not None)
        self.i+=1
        return t

    def factor(self):
        t=self.take()
        if t=="(":
            v=self.sum()
            require(self.take()==")")
            return v
        if t in ("+","-"):
            return _add({},self.factor(),-1 if t=="-" else 1)
        if t[0].isdigit():
            return {"":Fraction(t)}
        require(t.isalpha())
        return {t:Fraction(1)}

    def product(self):
        v=self.factor()
        while self.peek() not in (None,"+","-",")"):
            op=self.peek()
            if op in ("*","/"):
                self.take()
            else:
                require(op=="(" or op.isalpha())
                _constant(v)
            w=self.factor()
            if op=="/":
                require(self.peek() in (None,"+","-",")","*","/"))
                v=_add({},v,1/_constant(w))
            elif set(v)<={""}:
                v=_add({},w,_constant(v))
            else:
                v=_add({},v,_constant(w))
        return v

    def sum(self):
        v=self.product()
        while self.peek() in ("+","-"):
            sign=1 if self.take()=="+" else -1
            v=_add(v,self.product(),sign)
        return v

    def parse(self):
        v=self.sum()
        require(self.peek() is None)
        return v


def _equation(s,first):
    if first and s.count("=")==2:
        # Allow a vector dot-product label before an explicit scalar equation.
        label,s=s.split("=",1)
        require(re.fullmatch(r"\\(?:overrightarrow|vec)\{[A-Z]{1,3}\}\s*\\cdot\s*\\(?:boldsymbol|vec|mathbf)\s*(?:[a-z]|\{[a-z]\})",label.strip()))
    s=re.sub(r"\\([dt]?frac)(\d)(\d)(?!\d)",r"\\\1{\2}{\3}",s)
    if first and r"\cdot" in s:
        # Purely symbolic expansion of two explicitly printed tuples.
        # Reject nonlinear products, ambiguous labels and mismatched arity.
        a,b=s.split(r"\cdot")
        b,target=b.split("=")
        def components(text):
            raw=clean(text)
            require(raw.startswith("(") and raw.endswith(")"))
            return [_Affine(v).parse() for v in raw[1:-1].split(",")]
        u,v=components(a),components(b)
        require(2<=len(u)==len(v)<=4)
        total={}
        for x,y in zip(u,v):
            if set(x)<={""}: x,y=y,x
            total=_add(total,x,_constant(y))
        return _add(total,_Affine(clean(target)).parse(),-1)
    left,right=clean(s).split("=")
    return _add(_Affine(left).parse(),_Affine(right).parse(),-1)


def check(steps):
    if not isinstance(steps,(list,tuple)):
        return None
    for i,step in enumerate(steps[:80],1):
        if not isinstance(step,str) or len(step)>6000:
            continue
        for pair in _ADJACENT.finditer(step):
            if pair["relation"]=="即" and r"\cdot" not in pair["before"]:continue
            context=re.split(r"[。；;！\n]",step[:pair.start()])[-1]
            # A completed substitution introduces the first equality, not
            # a second constraint between two explicit rearrangement steps.
            if re.fullmatch(r"\s*代入(?:后)?(?:可)?(?:得|得到|有)\s*[:：]?\s*",context):
                context=""
            # A preceding dot product merely names the scalar equality after 即.
            if re.search(r"\\cdot[^$]{1,45}=0\$[，,]即\s*$",context):
                context=""
            if pair["relation"]=="即":
                if re.search(r"已知|代入|结合|联立|又因|若|假设|根据|利用|由此|反例|错误|不成立",context):continue
            elif re.search(r"已知|代入|结合|联立|又因|若|假设|根据|利用|由此",context):
                continue
            elif "=" in context and not re.fullmatch(
                r"[^=$]*\$\\(?:overrightarrow|vec)\{[A-Z]{2}\}=\([^=$()]{1,100},[^=$()]{1,100}\)\$\s*[,，]\s*[^=$]{0,6}",context):
                # A standalone vector definition supplies no extra scalar constraint.
                continue
            try:
                a=_equation(pair["before"],True)
                b=_equation(pair["after"],False)
                variables=set(a)-{""}
                if not variables or variables!=set(b)-{""}:
                    continue
                key=min(variables)
                if _add(a,b,-a[key]/b[key]):
                    return dict(scope="linear_steps",result="failed",
                                reason=f"第{i}步相邻两式移项前后不等价，请逐项核对括号、符号和常数项。")
            except (ValueError,ArithmeticError):
                continue
    return None
