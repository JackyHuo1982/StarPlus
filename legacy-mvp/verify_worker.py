"""One request per process. Only bounded integers and fixed operator tags are accepted."""
import json
import os
import sys

if os.name=="posix":
    import resource
    for kind,limit in ((resource.RLIMIT_CPU,5),(resource.RLIMIT_AS,512*1024*1024)):
        _,hard=resource.getrlimit(kind)
        value=limit if hard==resource.RLIM_INFINITY else min(limit,hard)
        resource.setrlimit(kind,(value,value))

from sympy import Rational, sqrt, expand

ZERO=Rational(0)


def number(pair):
    n,d=pair
    if type(n)!=int or type(d)!=int or d<=0 or max(abs(n),d).bit_length()>160:
        raise ValueError()
    return Rational(n,d)


def root(parts):
    base,coefficient,d=parts
    if type(d)!=int or not 0<=d<=9999999:
        raise ValueError()
    return number(base)+number(coefficient)*sqrt(d)


def times(left,right):
    a,b,c=left
    d,e,f=right
    if a*d or a*e+b*d:
        raise ValueError()
    return a*f+b*e+c*d,b*f+c*e,c*f


def evaluate(ops):
    if not 1<=len(ops)<=130:
        raise ValueError()
    # Coefficients in descending powers of x, including for constant arithmetic.
    stack=[]
    for op in ops:
        if isinstance(op,list):
            new=(ZERO,ZERO,number(op))
        elif op=="x":
            new=(ZERO,Rational(1),ZERO)
        elif op=="neg":
            new=tuple(-x for x in stack.pop())
        elif op=="square":
            value=stack.pop()
            new=times(value,value)
        else:
            right,left=stack.pop(),stack.pop()
            if op=="+":
                new=tuple(x+y for x,y in zip(left,right))
            elif op=="-":
                new=tuple(x-y for x,y in zip(left,right))
            elif op=="*":
                new=times(left,right)
            elif op=="/" and not any(right[:2]) and right[2]:
                new=tuple(x/right[2] for x in left)
            else:
                raise ValueError()
        if any(max(abs(int(x.p)),int(x.q)).bit_length()>512 for x in new):
            raise ValueError()
        stack.append(new)
    if len(stack)!=1:
        raise ValueError()
    return stack[0]


def check(scope,ops,values):
    if len(values)>2:
        raise ValueError()
    a,b,c=evaluate(ops)
    answers=[root(r) for r in values]
    if scope=="arithmetic" and not a and not b:
        return answers==[c]
    if scope=="linear" and not a and b:
        return answers==[-c/b]
    if scope!="quadratic" or not a:
        raise ValueError()
    disc=b*b-4*a*c
    if disc<0:
        return not answers
    if not answers or any(expand(a*x*x+b*x+c)!=0 for x in answers):
        return False
    # A single correct root does not certify the other root.
    return disc==0 or (len(answers)==2 and expand(answers[0]-answers[1])!=0)


def exact(scope,task):
    import sympy as sp
    x=sp.Symbol("x", real=True)
    restrictions=[]

    def require(ok):
        if not ok:
            raise ValueError()

    def build(tree):
        op,*args=tree
        if op=="n":
            return number(args),0
        if op=="x":
            return x,1
        a,d=build(args[0])
        if op=="neg":
            return -a,d
        if op=="sqrt":
            if d:
                restrictions.append(a>=0)
            else:
                require(a.is_nonnegative is True)
            return sqrt(a),d
        if op=="pow":
            k=args[1]
            require(type(k)==int and 2<=k<=5 and d*k<=5)
            if a.is_Rational:
                require(max(abs(int(a.p)),int(a.q)).bit_length()*k<=512)
            return a**k,d*k
        b,e=build(args[1])
        require(d+e<=8)
        if op=="+":
            return a+b,d+e
        if op=="-":
            return a-b,d+e
        if op=="*":
            return a*b,d+e
        if op=="/":
            require(b.is_zero is not True)
            if e:
                restrictions.append(sp.Ne(b,0))
            else:
                require(b.is_zero is False)
            return a/b,d+e
        raise ValueError()

    def constant(tree):
        v,d=build(tree)
        require(not d and v.is_real is True and v.is_finite is True)
        return v

    def same(a,b):
        zero=sp.simplify(a-b).is_zero
        require(zero is not None)
        return zero

    def domain():
        result=sp.S.Reals
        for constraint in restrictions:
            result=result.intersect(constraint.as_set())
        require(result.is_empty is False)
        return result

    if scope=="arithmetic":
        return same(constant(task[0]),constant(task[1]))
    if scope in ("mean","variance","stdev"):
        numbers=[constant(val) for val in task[0]]
        mean=sum(numbers)/len(numbers)
        variance=sum((v-mean)**2 for v in numbers)/len(numbers)
        return same({"mean":mean,"variance":variance,"stdev":sqrt(variance)}[scope],constant(task[1]))
    if scope=="function_value":
        f=build(task[0])[0]
        point=constant(task[1])
        require(domain().contains(point) is sp.true)
        return same(f.subs(x,point),constant(task[2]))
    if scope in ("derivative","simplify"):
        a,b=[build(t)[0] for t in task]
        require(not restrictions and a.is_polynomial(x) and b.is_polynomial(x))
        polynomial=sp.Poly((a.diff(x) if scope=="derivative" else a)-b,x)
        return all(same(c,ZERO) for c in polynomial.all_coeffs())
    if scope in ("inequality","domain"):
        if scope=="domain":
            formula,parts=task
            build(formula)
            expected=domain()
        else:
            lhs,op,rhs,parts=task
            a,b=build(lhs)[0],build(rhs)[0]
            cond={"<":sp.Lt,">":sp.Gt,"≤":sp.Le,"≥":sp.Ge}[op](a,b)
            expected=domain().intersect(cond.as_set())
        got=sp.S.EmptySet
        for lo,hi,left,right in parts:
            lower=constant(lo) if lo else -sp.oo
            upper=constant(hi) if hi else sp.oo
            require(lower<upper)
            got=got.union(sp.Interval(lower,upper,not left,not right))
    elif scope in ("radical","rational","polynomial"):
        lhs,rhs,values=task
        a,b=build(lhs)[0],build(rhs)[0]
        expected=sp.solveset(a-b,x,domain=domain())
        require(isinstance(expected,sp.FiniteSet) or expected is sp.S.EmptySet)
        got=sp.FiniteSet(*(constant(v) for v in values))
    else:
        raise ValueError()
    equal=expected.symmetric_difference(got).is_empty
    require(equal is not None)
    return equal


if __name__=="__main__":
    try:
        request=json.loads(sys.stdin.buffer.read(8193))
        ok=exact(*request[1:]) if request[0]=="exact" else check(*request)
        print("yes" if ok else "no")
    except Exception:
        print("error")
