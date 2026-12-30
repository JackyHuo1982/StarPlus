"""Small grammar for exact arithmetic and real solutions of polynomials up to degree 2."""
import asyncio
from fractions import Fraction
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from threading import BoundedSemaphore

from algebra import equation

_LIMIT = BoundedSemaphore(4)
_NUMBER = r"(?:[0-9]{1,12}(?:\.[0-9]{1,8})?)"
_RATIONAL = rf"{_NUMBER}(?:/{_NUMBER})?"
_RADICAL = re.compile(rf"(?:(?P<base>[+-]?{_RATIONAL})(?=[+-]))?(?P<sign>[+-]?)(?:(?P<factor>{_RATIONAL})\*)?sqrt\((?P<rad>[0-9]{{1,7}})\)")
_TRANSLATE = str.maketrans("−–×÷·＝（）＋－，；", "--*/*=()+-,;")


def pair(value):
    return [value.numerator, value.denominator]


class Parser:
    """Emit bounded postfix data. No Python or symbolic expression parser is used."""
    def __init__(self, text):
        self.tokens = re.findall(rf"{_NUMBER}|\^2|[x()+*/-]",text)
        if (not text or len(self.tokens)>64 or "".join(self.tokens)!=text or self.tokens.count("^2")>3
                or re.search(r"[0-9]{13}|\.[0-9]{9}",text)):
            raise ValueError()
        self.i=0
        self.ops=[]

    def peek(self):
        return self.tokens[self.i] if self.i<len(self.tokens) else ""

    def take(self):
        token=self.peek()
        self.i+=1
        return token

    def unary(self):
        token=self.take()
        if token in ("+","-"):
            degree=self.unary()
            if token=="-":
                self.ops.append("neg")
            return degree
        if token=="x":
            degree=1
            self.ops.append(token)
        elif token=="(":
            degree=self.expression()
            if self.take()!=")":
                raise ValueError()
        elif token and token[0].isdigit():
            degree=0
            self.ops.append(pair(Fraction(token)))
        else:
            raise ValueError()
        if self.peek()=="^2":
            self.take()
            degree*=2
            self.ops.append("square")
        if degree>2:
            raise ValueError()
        return degree

    def product(self):
        degree=self.unary()
        while self.peek() in ("*","/","x","("):
            op=self.take() if self.peek() in ("*","/") else "*"
            other=self.unary()
            if op=="/" and other:
                raise ValueError()
            degree+=other
            if degree>2:
                raise ValueError()
            self.ops.append(op)
        return degree

    def expression(self):
        degree=self.product()
        while self.peek() in ("+","-"):
            op=self.take()
            degree=max(degree,self.product())
            self.ops.append(op)
        return degree

    def parse(self):
        degree=self.expression()
        if self.peek():
            raise ValueError()
        return degree,self.ops


def problem(stem):
    if not isinstance(stem,str) or not 1<=len(stem)<=180:
        raise ValueError()
    s=stem.strip().translate(_TRANSLATE).replace("²","^2").replace("X","x")
    s=re.sub(r"^(?:解方程|计算|求值)\s*[:：]?\s*","",s)
    if re.search(r"\d\s+\d",s):
        raise ValueError()
    expr=re.sub(r"\s+","",s).rstrip("。?")
    if "x" not in expr:
        degree,ops=Parser(expr.removesuffix("=")).parse()
        if len(ops)<2:
            raise ValueError()
        return "arithmetic",ops
    left,right=expr.split("=")
    ld,ops=Parser(left).parse()
    rd,tail=Parser(right).parse()
    degree=max(ld,rd)
    if not degree:
        raise ValueError()
    return ("linear" if degree==1 else "quadratic"),ops+tail+["-"]


def math_scope(stem):
    try:
        return problem(stem)[0]
    except ValueError:
        return None


def fraction(text):
    a,sep,b=text.partition("/")
    value=Fraction(a)
    if sep:
        if not Fraction(b):
            raise ValueError()
        value/=Fraction(b)
    return pair(value)


def candidate_values(text,scope):
    if not isinstance(text,str) or len(text)>180 or re.search(r"\d\s+\d",text):
        raise ValueError()
    text=re.sub(r"\s+","",text.translate(_TRANSLATE)).lower()
    if scope=="quadratic" and text in ("无实根","无实数根","∅"):
        return []
    values=[]
    for item in re.split("[,;、]",text):
        if scope!="arithmetic":
            item=item.removeprefix("x=")
        if re.fullmatch(rf"[+-]?{_RATIONAL}",item):
            values.append([fraction(item),[0,1],0])
        elif scope=="quadratic" and (match:=_RADICAL.fullmatch(item)):
            base=fraction(match["base"] or "0")
            factor=fraction((match["sign"] or "")+(match["factor"] or "1"))
            values.append([base,factor,int(match["rad"])])
        else:
            raise ValueError()
    if len(values)>(2 if scope=="quadratic" else 1):
        raise ValueError()
    return values


def check_sync(stem,candidate=None):
    """Return True/False, or None when a worker could not verify the problem."""
    try:
        scope,ops=problem(stem)
        if candidate is None:
            # Historical callers recheck algebra.guide's own result independently.
            candidate=str(equation(stem)[1])
        values=candidate_values(candidate,scope)
    except ValueError:
        return False
    data=json.dumps([scope,ops,values],separators=(",",":")).encode()
    if len(data)>8192:
        return None
    return {"passed":True,"failed":False}.get(_invoke(data,7,1))


def _invoke(data, timeout, wait):
    if not _LIMIT.acquire(timeout=wait):
        return "timeout"
    try:
        env={k:v for k,v in os.environ.items() if k.upper() in {"SYSTEMROOT","WINDIR","TEMP","TMP","LANG"}}
        worker=Path(__file__).with_name("verify_worker.py")
        proc=subprocess.run([sys.executable,"-I",str(worker)],input=data,stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL,timeout=timeout,env=env,
                            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if proc.returncode==0:
            return {b"yes":"passed",b"no":"failed"}.get(proc.stdout.strip(),"inconclusive")
    except subprocess.TimeoutExpired:
        return "timeout"
    except OSError:
        pass
    finally:
        _LIMIT.release()
    return "inconclusive"


def local_math(stem,answer):
    """Verify only a complete recognised question and its visible answer."""
    from local_formula import compile_task
    try:
        scope,task=compile_task(stem)
    except (TypeError,ValueError,ArithmeticError):
        return dict(scope="math",result="unsupported",reason="未识别为完整的可验算算式。")
    try:
        data=json.dumps(["exact",scope,task(answer)],separators=(",",":")).encode()
        if len(data)>8192:
            raise ValueError()
    except (TypeError,ValueError,ArithmeticError):
        return dict(scope=scope,result="inconclusive",reason="无法无歧义提取最终答案。")
    result=_invoke(data,4,0.1)
    reason={"passed":"最终答案与按原式独立计算的结果一致。",
            "failed":"最终答案与原式不符，请核对计算、定义域和完整解集。",
            "timeout":"本地验算超时或进程繁忙。","inconclusive":"未能确定数学等价性。"}
    return dict(scope=scope,result=result,reason=reason[result])


async def verify(stem,candidate=None):
    return await asyncio.to_thread(check_sync,stem,candidate) is True
