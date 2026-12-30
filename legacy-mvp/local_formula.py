"""Translate a closed K12 formula grammar into small fixed-operator trees."""
from fractions import Fraction
import re

_NUMBER=r"[0-9]{1,9}(?:\.[0-9]{1,6})?"
_TOKEN=re.compile(_NUMBER+r"|sqrt|[x()+*/^-]")
_MAP=str.maketrans("−–×÷·＝（）＋－，；","--*/*=()+-,;")


def require(condition):
    if not condition:
        raise ValueError()


def clean(text):
    require(isinstance(text,str) and 0<len(text)<=420)
    text=text.strip().translate(_MAP)
    require(not re.search(r"\d[\s$]+\d",text))
    text=re.sub(r"\s+","",text).rstrip("。？?")
    for a,b in ((r"\(",""),(r"\)",""),(r"\[",""),(r"\]",""),("$",""),
                (r"\left",""),(r"\right",""),(r"\times","*"),(r"\cdot","*"),(r"\div","/"),
                (r"\pm","±"),(r"\leq","≤"),(r"\geq","≥"),(r"\le","≤"),(r"\ge","≥"),
                ("<=","≤"),(">=","≥"),(r"\infty","∞"),(r"\sqrt","sqrt"),("√","sqrt"),
                ("²","^2"),("³","^3")):
        text=text.replace(a,b)
    # Reject mixed numbers instead of treating juxtaposition as multiplication.
    require(not re.search(r"\d\\[dt]?frac",text))
    for _ in range(4):
        text=re.sub(r"\^\{([2-5])\}",r"^\1",text)
        text=re.sub(r"sqrt\{([^{}]+)\}",r"sqrt(\1)",text)
        text=re.sub(r"\\[dt]?frac\{([^{}]+)\}\{([^{}]+)\}",r"((\1)/(\2))",text)
        text=re.sub(r"\\boxed\{([^{}]+)\}",r"\1",text)
    return text


class Formula:
    def __init__(self,s):
        self.t=_TOKEN.findall(s)
        require(0<len(self.t)<=48 and "".join(self.t)==s and self.t.count("^")<=4
                and self.t.count("sqrt")<=3 and not re.search(r"\d{10}|\.\d{7}",s))
        self.i=0

    def peek(self):
        return self.t[self.i] if self.i<len(self.t) else None

    def take(self):
        token=self.peek()
        require(token is not None)
        self.i+=1
        return token

    def factor(self):
        op=self.take()
        if op in ("-","+"):
            term=self.factor()
            return ["neg",term] if op=="-" else term
        if op=="x":
            atom=["x"]
        elif op in ("(","sqrt"):
            if op=="sqrt":
                require(self.take()=="(")
            atom=self.sum()
            require(self.take()==")")
            if op=="sqrt":
                atom=["sqrt",atom]
        else:
            require(op[0].isdigit())
            value=Fraction(op)
            atom=["n",value.numerator,value.denominator]
        if self.peek()=="^":
            self.take()
            degree=self.take()
            require(degree in ("2","3","4","5"))
            atom=["pow",atom,int(degree)]
        return atom

    def product(self):
        tree=self.factor()
        while self.peek() in ("*","/","x","(","sqrt"):
            op=self.take() if self.peek() in ("*","/") else "*"
            value=self.factor()
            if op=="/":
                require(self.peek() not in ("x","(","sqrt"))
            tree=[op,tree,value]
        return tree

    def sum(self):
        tree=self.product()
        while self.peek() in ("+","-"):
            tree=[self.take(),tree,self.product()]
        return tree


def expr(s,variable=False):
    require(variable or "x" not in s)
    parser=Formula(s)
    tree=parser.sum()
    require(parser.peek() is None)
    return tree


def roots(s):
    if s in ("无解","无实根","无实数解","无实数根","∅",r"\varnothing",r"\emptyset"):
        return []
    s=re.sub(r"x(?:_?[12₁₂]|_\{[12]\})=","x=",s)
    if s.startswith(r"\{") and s.endswith(r"\}"):
        s=s[2:-2]
    require(s.count("±")<=1)
    if "±" in s:
        s=s.replace("±","+")+","+s.replace("±","-")
    values=re.split(r"[,;、或]",s)
    require(1<=len(values)<=6)
    return [expr(v.removeprefix("x=")) for v in values]


def interval(s):
    if s in ("无解","∅",r"\varnothing",r"\emptyset"):
        return []
    if s in ("R","ℝ",r"\mathbb{R}",r"x\in\mathbb{R}"):
        return [[None,None,False,False]]
    pieces=re.split(r"或|\\cup|∪",s)
    require(1<=len(pieces)<=3)
    result=[]
    for v in pieces:
        if m:=re.fullmatch(r"x([<>≤≥])(.+)",v):
            op,num=m.groups()
            lo,hi=("",num) if op in "<≤" else (num,"")
            left,right=op=="≥",op=="≤"
        elif m:=re.fullmatch(r"([^<>≤≥]+)([<≤])x([<≤])([^<>≤≥]+)",v):
            lo,a,b,hi=m.groups()
            left,right=a=="≤",b=="≤"
        else:
            v=v.removeprefix(r"x\in").removeprefix("x∈")
            require(len(v)>4 and v[0] in "([" and v[-1] in ")]")
            lo,hi=v[1:-1].split(",")
            require(lo and hi)
            left,right=v[0]=="[",v[-1]=="]"
        lo="" if lo=="-∞" else lo
        hi="" if hi in ("+∞","∞") else hi
        require((lo or not left) and (hi or not right))
        result.append([expr(lo) if lo else None,expr(hi) if hi else None,left,right])
    return result


def compile_task(stem):
    s=clean(stem)
    options=None
    if m:=re.fullmatch(r"(.+?)\(\)A[.、](.+?)B[.、](.+?)C[.、](.+?)D[.、](.+)",s):
        s,*options=m.groups()
    def visible(answer):
        text=clean(answer).removesuffix(".")
        if options:
            require(re.fullmatch(r"(?:故选|选|答案为)?[A-D]",text))
            text=options[ord(text[-1])-65]
        return text

    if m:=re.fullmatch(r"(?:求)?(?:数据)?([0-9.,、+-]+)的(平均数|方差|标准差)",s):
        values=[expr(v) for v in re.split("[,、]",m[1])]
        require(2<=len(values)<=24)
        scope={"平均数":"mean","方差":"variance","标准差":"stdev"}[m[2]]
        return scope,lambda answer:[values,expr(visible(answer))]
    if m:=re.fullmatch(r"(?:已知)?(?:函数)?f\(x\)=([^,;]+)[,;]求f\(([^,;]+)\)(?:的值)?",s):
        formula=expr(m[1],True)
        point=expr(m[2])
        return "function_value",lambda answer:[formula,point,expr(visible(answer).removeprefix("f("+m[2]+")="))]
    if m:=re.fullmatch(r"求(?:函数)?(?:f\(x\)|y)=([^,;]+)的导数",s):
        formula=expr(m[1],True)
        return "derivative",lambda answer:[formula,expr(re.sub(r"^(?:f'\(x\)|y')=","",visible(answer)),True)]
    if m:=re.fullmatch(r"求(?:函数)?(?:f\(x\)|y)=([^,;]+)的定义域",s):
        formula=expr(m[1],True)
        return "domain",lambda answer:[formula,interval(visible(answer))]
    if m:=re.fullmatch(r"化简[:：]?(.+)",s):
        formula=expr(m[1],True)
        return "simplify",lambda answer:[formula,expr(visible(answer),True)]
    s=re.sub(r"^(?:解(?:下列)?(?:分式方程|方程|不等式)|计算|求值)[:：]?","",s)
    if "x" not in s:
        task=expr(s.removesuffix("="))
        require(task[0]!="n")
        return "arithmetic",lambda answer:[task,expr(visible(answer))]
    a,op,b=re.split("([=<>≤≥])",s)
    lhs,rhs=expr(a,True),expr(b,True)
    if op=="=":
        scope="radical" if "sqrt" in s else "rational" if "/" in s else "polynomial"
        return scope,lambda answer:[lhs,rhs,roots(visible(answer))]
    return "inequality",lambda answer:[lhs,op,rhs,interval(visible(answer))]
