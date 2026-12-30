"""Read-only parity test. Runs using the installed desktop Python interpreter."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from build_paths import install_root
import subprocess, json, shutil
src=Path(__file__).resolve().parents[1]/"app/assets/verify.js"
pairs=[
 ('math','计算：$3*(4+2)$','18','9'),
 ('math','解方程 $2*x+3=7$','x=2','x=1'),
 ('math','解方程 $x^2=4$','x_1=2,x_2=-2','x=2'),
 ('math','解方程组 $x+y=3,y-x=1$','x=1,y=2','x=1,y=5'),
 ('math','解不等式 $3-2*x<1$','x>1','x<1'),
 ('math','解不等式 $x^2<4$','(-2,2)','[-2,2]'),
 ('math','已知$f(x)=x^2$，求在x=2处的切线斜率','4','5'),
 ('math','已知$f(x)=x^2$，求在x=2处的切线方程','y=4*x-4','y=4*x-5'),
 ('chemistry','配平方程','2H2+O2→2H2O','H2+O2→H2O'),
 ('chemistry','配平方程','Ca(OH)2+2HCl→CaCl2+2H2O','Ca(OH)2+HCl→CaCl2+2H2O'),
 ('chemistry','配平方程','Al2(SO4)3+6NaOH→2Al(OH)3+3Na2SO4','Al2(SO4)3+6NaOH→Al(OH)3+3Na2SO4'),
 ('math','解方程 $2*t+3=7$','t=2','t=3'),
 ('math','解不等式 $y+1<5$','y<4','y>4'),
 ('math','计算：$2\\pi+\\pi$','3\\pi','4\\pi'),
 ('math','解不等式 $x^2+1>0$',r'(-\infty,+\infty)','x>0'),
 ('math','解方程 $x^3-x=0$','x_1=-1,x_2=0,x_3=1','x=0'),
 ('math','解方程 $x^4-1=0$','x_1=-1,x_2=1','x=1'),
 ('math','解方程组 $a+b=5,a-b=1$','a=3,b=2','a=2,b=3'),
 ('math','计算：$sin(0)+cos(0)$','1','2'),
 ('math','已知$f(x)=1/x$，求在x=2处的切线斜率','-1/4','1/4'),
 ('math','已知$f(x)=sin(x)$，求在x=0处的切线斜率','1','0'),
 ('math','已知$f(x)=exp(x)$，求在x=0处的切线方程','y=x+1','y=x-1'),
 ('math','已知$f(x)=sqrt(x)$，求在x=4处的切线斜率','1/4','1/2'),
 ('math','已知$f(x)=x^2$，求在x=2处的切线方程','4*x-y=4','4*x-y=3'),
 ('physics','求电阻','-3',None),('math','求概率','2',None),
 ('chinese','作文','游记',None), ('math','解方程 $x^2=4$','x=2或x=-2',None)]
cases=[(s,q,a) for s,q,b,c in pairs for a in (b,c) if a]
script=src.read_text('utf-8-sig')+"""
const fs=require('fs');console.log(JSON.stringify(JSON.parse(fs.readFileSync(0,'utf8')).map(([subject,stem_md,ans])=>localCheck({subject,stem_md,question_type:'calculation'},ans).status)))
"""
mob=json.loads(subprocess.check_output(['node','-e',script],input=json.dumps(cases).encode()))
guards=[
 ('chemistry','配平',r'\ce{Ca(OH)2+2HCl -> CaCl2+2H2O}','passed'),
 ('chemistry','配平','2H₂+O₂→2H₂O','passed'),
 ('chemistry','配平','Qq2+O2→Qq2O2','unsupported'),
 ('chemistry','配平','Ca(OH2+2HCl→CaCl2+2H2O','unsupported'),
 ('chemistry','配平','H0+O2→O2','unsupported'),
 ('math','解不等式 x^2<0','无解','passed'),
 ('math','解不等式 x^2<=0','x=0','passed'),
 ('math','解不等式 x^2>=0',r'x\in\mathbb{R}','passed'),
 ('math','解不等式 x^2>0','x<0或x>0','passed'),
 ('math','解不等式 x^2>0','x>=0','conflict'),
 ('math','解不等式 -x^2<=0','x>1','conflict'),
 ('math','解不等式 2x>4','2<x','passed'),
 ('math','解不等式 2x>4','2>=x','conflict'),
 ('math','解不等式 3x>1','x>0.333','unsupported'),
 ('math','解方程 x^2=2',r'\boxed{x=\pm\sqrt{2}}','passed'),
 ('math','解方程 x^2=2',r'x_{1}=\sqrt{2},x_{2}=-\sqrt{2}','passed'),
 ('math','解方程 x^2=2',r'x=\frac{\pm\sqrt{8}}{2}','passed'),
 ('math','计算：3＋4·2＝','11','passed'),
 ('math','计算：1000000000+1','1000000001.1','conflict'),
 ('physics','求距离',r'-\frac{1}{2}','conflict'),
 ('physics','求距离变化量','-3','unsupported'),
 ('chinese','求概率','-3','unsupported'),
 ('math','(1)计算 (2)求概率','-3','unsupported'),
 ('math','解方程 x^3-1=0','x=1','passed'),
 ('math','解方程 x^4-5x^2+4=0','x_1=-2,x_2=-1,x_3=1,x_4=2','passed'),
 ('math','解方程 x^4-5x^2+4=0','x=-2,x=2','conflict'),
 ('math','解方程 x^3-2=0','x=1','unsupported'),
 ('math','解方程 x^3=0','x=0','passed'),
 ('math','解方程 x^4+1=0','x=0','unsupported'),
 ('math','计算：sin(0)+cos(0)','1','passed'),
 ('math','计算：tan(π/2)','1','unsupported'),
 ('math','计算：ln(0)','1','unsupported'),
 ('math','计算：ln(1)+exp(0)','1','passed'),
 ('math','计算：abs(-4)','4','passed'),
 ('math','计算：sqrt(-1)','-1','unsupported'),
 ('math','求f(x)=sin(x)在x=π处的斜率','-1','passed'),
 ('math','求f(x)=abs(x)在x=0处的斜率','0','unsupported'),
 ('math','求f(x)=√x在x=0处的斜率','0','unsupported'),
 ('math','求f(x)=tan(x)在x=0处的斜率','1','passed'),
 ('math','求f(x)=ln(x)在x=1处的斜率','1','passed'),
 ('math','求f(x)=1/x在x=0处的斜率','0','unsupported'),
 ('math','求f(x)=sin(x^2)在x=0处的斜率','1','conflict'),
 ('math','求f(x)=exp(2x)在x=0处的斜率','2','passed'),
 ('math','求f(x)=x^2在x=2处的切线方程','y-4=4(x-2)','passed'),
 ('math','求f(x)=x^2在x=2处的切线方程','y=y','unsupported'),
 ('math','解方程组 a+b=3;a-b=1','a=2,b=1','passed'),
 ('physics','求电阻','R=-2Ω','conflict'),
 ('physics','求距离变化量','-2m','unsupported'),
 ('physics','求机械效率','η=120%','conflict'),
 ('math','计算：3+eval(1)','2','unsupported')]
actual=json.loads(subprocess.check_output(['node','-e',script],input=json.dumps([row[:3] for row in guards]).encode()))
for row,result in zip(guards,actual,strict=True):
    assert result==row[3],(row,result)
print('Android scoped checks',len(guards),'passed')
if '--android-only' in sys.argv:
    print('Android comparison results', json.dumps(mob))
    sys.exit(0)
sys.path.insert(0,str(install_root()/'app/apps/api'))
from app.haystack_pipes.sandbox_verify import verify_math_solution
correct=0
for (s,q,a),got in zip(cases,mob):
    answer=verify_math_solution(q,a,subject=s,timeout_sec=8)
    ref={'verified_pass':'passed','verified_conflict':'conflict'}.get(answer['verification_status'],answer['verification_status'])
    print(q,a,ref,got,flush=True)
    correct+=ref==got
print(correct,len(cases))
assert correct>=len(cases)-1 and mob[-1]=='passed' and ref in ('passed','conflict')
if ref=='passed':assert correct==len(cases)
