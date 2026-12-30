"""Deterministic local checks. No application storage, network, or model requests."""
from pathlib import Path
import json, subprocess

source=(Path(__file__).resolve().parents[1]/'app/assets/verify.js').read_text('utf8')
cases=[]
def test(q,a,status,subject='math',qt='calculation'):
    cases.append([dict(stem_md=q,subject=subject,question_type=qt),a,status])
for i in range(-7,8):
    for n in (2,3,4,5):
        roots=[i+j for j in range(n)]
        q='解方程 '+''.join('(x'+f'{k*-1:+}'+')' for k in roots)+'=0'
        test(q,','.join('x='+str(k) for k in roots),'passed')
        test(q,','.join('x='+str(k) for k in roots[1:]),'conflict')
for i in range(-9,10):
    for n in (2,3,4,5):
        q=f'已知f(x)=x^{n}+4*x，在x={i}处的切线斜率'
        k=n*i**(n-1)+4
        test(q,str(k),'passed')
        test(q,str(k+1),'conflict')
        test(q.replace('斜率','方程'),f'y={k}*x{i**n+4*i-k*i:+}','passed')
for stem,ans in [
    ('求f(x)=abs(x)在x=0处的斜率','0'),
    ('求f(x)=1/(x-2)在x=2处的斜率','0'),
    ('求f(x)=sin(x)在x=0处的切线方程','y=y'),
    ('求f(x)=1/x在x=1处的切线方程','(y+x-2)^2=0'),
    ('计算 S(2)','0'), ('解方程 x^5+x-1=0','x=0.75'),
    ('计算 tan(π/2)','0'),('计算 ln(-3)','2'),('计算 1/0','1'),
    ('计算 sin(0.0000000000001)','0'),('解方程 1/x=0','无解'),
    ('计算 (1+2)^100000','1'), ('计算 2^(-999999)','0'),
    ('证明 1+1','2'), ('求方程 (1) x=0 (2) 求 x+2','2'),
    ('计算 sqrt(-1)','1'),('计算 constructor(2)','1'),
    ('计算 sin(x)','0'),('计算 sin(1/0)','0'),
]:
    test(stem,ans,'unsupported')
test('解方程 x+1=2','x=1','unsupported','chinese')
test('解方程 x+1=2','x=1','unsupported',qt='choice')
test('解方程 x+1=2','x=1','unsupported',qt='proof')
for expression,answer,status in [
    ('0.1+0.2','0.3','passed'), ('0.3-0.2-0.1','0','passed'),
    ('0.1+0.2','0.30000000000000004','unsupported'),
    ('10^9+1','1000000001.000001','conflict'),
    ('(1000000000+0.00000001)-1000000000','0','conflict'),
    ('(1000000000+0.00000001)-1000000000','0.00000001','passed'),
    ('1/3','0.3333','unsupported'),('2/3+1/3','1','passed'),
    ('10^-10','0','conflict'), ('10^-10','0.0000000001','passed'),
    ('-2^2','-4','passed'),('(-2)^2','4','passed'),
    ('1/2(3)','1.5','unsupported'), ('1/(0.1+0.2-0.3)','10','unsupported'),
    ('0^0','1','unsupported'),('(((10^10)^10)^10)^10','0','unsupported'),
    ('2(1+3)','8','passed'), ('0.05*0.2','0.01','passed'),
    (r'\frac{1}{4}+0.25','0.5','passed'),
]:
    test('计算 '+expression,answer,status)
script=source+"""
const data=JSON.parse(require('fs').readFileSync(0,'utf8'));
console.log(JSON.stringify(data.map(([m,a])=>localCheck(m,a).status)))
"""
got=json.loads(subprocess.check_output(['node','-e',script],input=json.dumps(cases).encode()))
failed=[(row,value) for row,value in zip(cases,got,strict=True) if row[-1]!=value]
assert not failed,failed[:5]
print('Android deterministic assertions passed',len(cases))

