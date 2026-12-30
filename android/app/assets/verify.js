'use strict';
// No executable input. The checker accepts only small numeric expressions and
// explicit results. "passed" describes the named calculation, never an entire proof.
function localCheck(m,answer){
 const skip={status:'unsupported',summary:''};
 if(!m||!answer||!['math','chemistry','physics'].includes(m.subject))return skip;
 const pass=summary=>({status:'passed',summary}),conflict=summary=>({status:'conflict',summary});
 const raw=String(m.stem_md||''),ans=String(answer);
 if(raw.length>1600||ans.length>700||/[②-⑳]|[（(]2[）)]\s*(?:求|试|若)|第[二2]问|求证|证明|近似|保留|精确到|约为|估算|≈|恒成立/.test(raw+ans)||['proof','choice','multiple_choice','judge'].includes(m.question_type))return skip;
 function chemistry(txt){
  let src=txt.replace(/[\s$。]/g,'').replace(/_\{(\d+)\}/g,'$1').replace(/_([0-9])/g,'$1')
   .replace(/[₀-₉]/g,c=>String(c.charCodeAt(0)-0x2080)).replace(/\\(?:ce|mathrm)\{([^{}]+)\}/g,'$1')
   .replace(/↑|↓|\\(?:up|down)arrow/g,'').replace(/\\(?:rightarrow|longrightarrow)/g,'→').split(/→|->|=/);
  if(src.length!==2||src.some(x=>!x))return skip;
  const elements=new Set('H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og'.split(' '));
  function merge(target,key,n){
   const count=(target[key]||0)+n;
   if(!Number.isSafeInteger(count)||count>1e8)throw Error();
   target[key]=count
  }
  function atoms(side){
   const all={};
   for(const term of side.split('+')){
    const c=/^([1-9]\d?)?([A-Z(][A-Za-z()0-9]*)$/.exec(term);
    if(!c)throw Error();
    const stack=[{}];let pos=0;
    for(const v of c[2].matchAll(/([A-Z][a-z]?|[()])([1-9]\d?)?/g)){
     if(v.index!==pos)throw Error();pos+=v[0].length;
     const el=v[1],n=Number(v[2]||1);
     if(el==='('){
      if(v[2]||stack.length>=6)throw Error();
      stack.push({})
     }else if(el===')'){
      const group=stack.pop();
      if(!stack.length||!Object.keys(group).length)throw Error();
      for(const [k,count] of Object.entries(group))merge(stack.at(-1),k,n*count)
     }else{
      if(!elements.has(el))throw Error();
      merge(stack.at(-1),el,n)
     }
    }
    if(stack.length!==1||pos!==c[2].length)throw Error();
    for(const [k,count] of Object.entries(stack[0]))merge(all,k,Number(c[1]||1)*count)
   }
   return all
  }
  const [left,right]=src.map(atoms);
  if(!Object.keys(left).length)return skip;
  for(const e of new Set([...Object.keys(left),...Object.keys(right)])){
   if(left[e]!==right[e])return conflict('方程式中 '+e+' 的原子数不守恒。')
  }
  return pass('已核对化学方程式两侧的原子数。')
 }
 function norm(s){
  s=String(s).trim().replace(/\\begin\{cases\}|\\end\{cases\}|\\left|\\right|\\[!,; ]|\\\{|\\\}|\$|&/g,'').replace(/\\\\|[\n，；;]/g,',')
    .replace(/＝/g,'=').replace(/＋/g,'+').replace(/\\pi(?![a-zA-Z])/g,'π').replace(/(?:\\)?(?:sqrt|sin|cos|tan|ln|exp|abs)(?=\s*\()/g,k=>({sqrt:'R',sin:'S',cos:'C',tan:'T',ln:'L',exp:'E',abs:'A'})[k.replace('\\','')]).replace(/\*\*/g,'^')
    .replace(/\\times|\\cdot|×|·/g,'*').replace(/\\div|÷/g,'/').replace(/−|－/g,'-').replace(/（/g,'(').replace(/）/g,')')
    .replace(/\\geq?|≥/g,'>=').replace(/\\leq?|≤/g,'<=').replace(/[。？?]$/,'');
  for(let i=0;i<5;i++)s=s.replace(/\\[dt]?frac\s*\{([^{}]+)\}\s*\{([^{}]+)\}/g,'(($1)/($2))').replace(/\\sqrt\s*\{([^{}]+)\}/g,'R($1)').replace(/\^\{(-?\d+)\}/g,'^$1');
  if(/\d\s+\d/.test(s))throw Error();
  return s.replace(/\s+/g,'')
 }
 // Fractions keep exact decimals through cancellation and division. Reject
 // unsupported syntax and oversized intermediate values instead of rounding.
 function rational(s){
  if(s.length>220||typeof BigInt!=='function')throw Error();
  const zero=BigInt(0),one=BigInt(1),ten=BigInt(10);
  let i=0,depth=0;
  function pair(n,d){
   if(d===zero||n.toString(2).length>4096||d.toString(2).length>4096)throw Error();
   if(d<zero){n=-n;d=-d}
   let x=n<zero?-n:n,y=d;
   while(y!==zero)[x,y]=[y,x%y];
   return [n/x,d/x]
  }
  function power(){
   if(++depth>36)throw Error();
   const neg=s[i]==='-';if(neg)i++;
   let n,d;
   if(s[i]==='('){
    i++;[n,d]=sum();if(s[i++]!==')')throw Error()
   }else{
    const m=/^(?:\d+(?:\.\d+)?|\.\d+)/.exec(s.slice(i));if(!m)throw Error();
    i+=m[0].length;
    n=BigInt(m[0].replace('.',''));d=ten**BigInt((m[0].split('.')[1]||'').length)
   }
   if(s[i]==='^'){
    const m=/^-?\d+/.exec(s.slice(++i));if(!m||Math.abs(+m[0])>10||(+m[0]<=0&&n===zero))throw Error();
    i+=m[0].length;
    if(+m[0]<0)[n,d]=[d,n];
    const k=BigInt(Math.abs(+m[0]));n=n**k;d=d**k
   }
   depth--;return pair(neg?-n:n,d)
  }
  function product(){
   let [n,d]=power();
   while(i<s.length&&'*/('.includes(s[i])){
    const op=s[i];if(op!=='(')i++;
    let [x,y]=power();
    if(op==='/'){if(s[i]==='(')throw Error();[x,y]=[y,x]}
    ;[n,d]=pair(n*x,d*y)
   }
   return [n,d]
  }
  function sum(){
   let [n,d]=product();
   while(s[i]==='+'||s[i]==='-'){
    const op=s[i++],[x,y]=product();
    [n,d]=pair(n*y+(op==='+'?x:-x)*d,d*y)
   }
   return [n,d]
  }
  const result=sum();if(i!==s.length)throw Error();return result
 }
 function equal(a,b){
  if(a===b)return true;
  if(!Number.isFinite(a)||!Number.isFinite(b))return false;
  const delta=Math.abs(a-b),scale=Math.max(1,Math.abs(a),Math.abs(b));
  if(delta<=16*Number.EPSILON*scale)return true;
  if(delta<1e-9*scale)throw Error();
  return false
 }
 // Bounded coefficient arrays for polynomials, or [value,slope] when evaluating a point.
 // Variable denominators are accepted only for pointwise checks away from poles.
 function expression(s,values={},variable='',at=null){
  // A dual [value, derivative] has zero higher terms. No finite differencing.
  const dual=at!==null;
  if(dual&&!Number.isFinite(at))throw Error();
  if(!s||s.length>220||!/^[\d.a-df-hj-km-np-zRSCTLEAπ+\-*/^()]+$/.test(s))throw Error();
  if(/(?:\d|\.)\.\d*\.|\d{16}|\.\d{14}/.test(s))throw Error();
  let i=0,depth=0;
  const trim=p=>{
   if(dual&&p.length>2)p.length=2;
   if(p.length>14||p.some(x=>!Number.isFinite(x)||Math.abs(x)>1e10))throw Error();
   while(p.length>1&&p[p.length-1]===0)p.pop();
   return p
  };
  const multiply=(a,b)=>{
   const out=Array(a.length+b.length-1).fill(0);
   for(let j=0;j<a.length;j++)for(let k=0;k<b.length;k++)out[j+k]+=a[j]*b[k];
   return trim(out)
  };
  function atom(){
   if(++depth>36)throw Error();
   let p=[];
   if(s[i]==='('){i++;p=sum();if(s[i++]!==')')throw Error()}
   else if('RSCTLEA'.includes(s[i])&&s[i+1]==='('){
    const fn=s[i++],u=atom(),x=u[0],d=u[1]||0;
    if(!dual&&u.length>1)throw Error();
    if(fn==='R'&&(x<0||dual&&x<1e-10)||fn==='L'&&x<=1e-10||
       fn==='A'&&dual&&Math.abs(x)<1e-10||fn==='T'&&Math.abs(Math.cos(x))<1e-8||
       'SCT'.includes(fn)&&Math.abs(x)>1e4||fn==='E'&&Math.abs(x)>20)throw Error();
    const v=({R:Math.sqrt,S:Math.sin,C:Math.cos,T:Math.tan,L:Math.log,E:Math.exp,A:Math.abs})[fn](x);
    p=dual?[v,d*({R:0.5/v,S:Math.cos(x),C:-Math.sin(x),T:1+v*v,L:1/x,E:v,A:Math.sign(x)})[fn]]:[v]
   }
   else if(s[i]==='π'){i++;p=[Math.PI]}
   else if(variable&&s[i]===variable){i++;p=dual?[at,1]:[0,1]}
   else if(Object.hasOwn(values,s[i]))p=[values[s[i++]]];
   else{const n=s.slice(i).match(/^(?:\d+(?:\.\d+)?|\.\d+)/);if(!n)throw Error();i+=n[0].length;p=[Number(n[0])]}
   depth--;return trim(p)
  }
  function power(){
   const sign=s[i]==='-'?(i++,-1):1;
   let a=atom();
   if(s[i]==='^'){
    i++;const n=/^-?\d+/.exec(s.slice(i));if(!n||Math.abs(+n[0])>10)throw Error();
    i+=n[0].length;const b=a;a=[1];
    if(+n[0]<=0&&b[0]===0)throw Error();
    for(let j=0;j<Math.abs(+n[0]);j++)a=multiply(a,b);
    if(+n[0]<0){if(!dual&&a.length!==1||Math.abs(a[0])<1e-10)throw Error();a=dual?trim([1/a[0],-(a[1]||0)/(a[0]*a[0])]):[1/a[0]]}
   }
   return a.map(x=>x*sign)
  }
  function product(){
   let a=power();
   while(i<s.length&&/[*/(a-zRSCTLEAπ]/.test(s[i])){
    const op=s[i];if(op==='*'||op==='/')i++;
    const b=power();
    if(op==='/'){
     if(!dual&&b.length!==1||Math.abs(b[0])<1e-10||/[a-zRSCTLEAπ(]/.test(s[i]||''))throw Error();
     a=trim(dual?[a[0]/b[0],((a[1]||0)*b[0]-a[0]*(b[1]||0))/(b[0]*b[0])]:a.map(x=>x/b[0]))
    }else a=multiply(a,b)
   }
   return a
  }
  function sum(){
   let a=product();
   while(s[i]==='+'||s[i]==='-'){
    const z=s[i++]==='+'?1:-1,b=product();
    a=trim(Array.from({length:Math.max(a.length,b.length)},(_,j)=>(a[j]||0)+z*(b[j]||0)))
   }
   return a
  }
  const out=sum();if(i!==s.length)throw Error();return out
 }
 const number=(x,vals)=>expression(x,vals)[0];
 // bounded real-polynomial checks. Never accept an incomplete solution set.
 function coeff(left,right){
  const p=expression(left,{},'x'),q=expression(right,{},'x');
  if(Math.max(p.length,q.length)>3)throw Error();
  return [0,1,2].map(k=>(p[k]||0)-(q[k]||0))
 }
 function roots([c,b,a]){
  if(!a){if(!b||Math.abs(b)<1e-8)throw Error();return [-c/b]}
  const d=b*b-4*a*c;
  if(Math.abs(a)<1e-8||Math.abs(d)>Number.MAX_SAFE_INTEGER||(d&&Math.abs(d)<1e-8*Math.max(1,b*b,Math.abs(4*a*c))))throw Error();
  if(d<0)return [];
  if(!d)return [-b/(2*a)];
  const q=-.5*(b+(b<0?-1:1)*Math.sqrt(d));
  return [q/a,c/q].sort((x,y)=>x-y)
 }
 const sameSet=(p,q)=>p.length===q.length&&p.every((x,i)=>x===q[i]||equal(x,q[i]));
 // Exact integer deflation. Only claim completeness when the remainder
 // reaches degree two or less, with no domain restrictions on the variable.
 function polynomialRoots(lhs,rhs){
  const p=expression(lhs,{},'x'),q=expression(rhs,{},'x');
  let c=Array.from({length:Math.max(p.length,q.length)},(_,i)=>(p[i]||0)-(q[i]||0));
  const found=[];
  while(c.length>1&&c.at(-1)===0)c.pop();
  if(c.length>3&&(/[.πRSCTLEA/]/.test(lhs+rhs)||c.some(n=>!Number.isSafeInteger(n))))throw Error();
  while(c.length>3){
   let root=null;
   for(let k=0;k<=256;k++){
    if(k&&c[0]%k!==0)continue;
    for(const r of k?[k,-k]:[0]){
     const out=[c.at(-1)];
     for(let i=c.length-2;i>=0;i--){
      const v=out.at(-1)*r+c[i];
      if(!Number.isSafeInteger(v)||Math.abs(v)>1e10)break;
      out.push(v)
     }
     if(out.length===c.length&&out.pop()===0){root=r;c=out.reverse();break}
    }
    if(root!==null)break
   }
   if(root===null)throw Error();
   found.push(root)
  }
  const rest=roots([c[0],c[1]||0,c[2]||0]);
  return [...new Set([...found,...rest])].sort((a,b)=>a-b)
 }
 function solveRoots(stem,a){
  const eq=/^([^=]+)=([^=]+)$/.exec(stem);
  if(!eq||!stem.includes('x')||/[yz]/.test(stem))return skip;
  if(/[SCTLEA]/.test(stem))return skip;
  let given=[];
  if(!/^(?:无实数解|无解|\\varnothing|∅)$/.test(a)){
   for(const piece of a.split(/,|或|、/)){
    const t=piece.replace(/^x(?:_(?:[1-9]|\{[1-9]\}))?=/,'').replace(/\\pm/g,'±');
    if(t.includes('±')){
     if(t.split('±').length!==2)throw Error();
     given.push(number(t.replace(/(^|\()±/,'$10±').replace('±','+')),number(t.replace('±','-')))
    }else given.push(number(t))
   }
  }
  const values=[...new Set(given)].sort((x,y)=>x-y);
  const expected=polynomialRoots(eq[1],eq[2]);
  if([...values,...expected].some(x=>!Number.isFinite(x)||Math.abs(x)>1e8))return skip;
  if(!sameSet(values,expected)&&/\.\d/.test(a))return skip;
  return sameSet(values,expected)?pass('已核对方程的实数解集。'):conflict('答案与方程的完整实数解集不符。')
 }
 function inequality(c,a){
  const poly=coeff(c[1],c[3]),rs=roots(poly);
  const left=(poly[2]||poly[1])>0,less=c[2][0]==='<',closed=c[2].length===2;
  const lo=rs[0],hi=rs.at(-1);
  let expected=rs.length===1?(left===less?[[-Infinity,lo,false,closed]]:[[hi,Infinity,closed,false]]):
    left===less?[[lo,hi,closed,closed]]:[[-Infinity,lo,false,closed],[hi,Infinity,closed,false]];
  const all=[[-Infinity,Infinity,false,false]];
  if(!rs.length)expected=left===less?[]:all;
  if(poly[2]&&rs.length===1){
   expected=left===less?(closed?[[lo,lo,true,true]]:[]):
    closed?all:[[-Infinity,lo,false,false],[lo,Infinity,false,false]]
  }
  const bound=t=>/^[+-]?(\\infty|∞)$/.test(t)?(t.startsWith('-')?-Infinity:Infinity):number(t);
  const text=a.replace(/^x(?:\\in|∈)/,'');
  const actual=/^(?:无解|无实数解|∅|\\varnothing|\\emptyset)$/.test(text)?[]:
    /^(?:全体实数|ℝ|R|\\mathbb\{R\})$/.test(text)?all:text.split(/或|\\cup|∪/).map(s=>{
   if(/^x=/.test(s)){const x=number(s.slice(2));return [x,x,true,true]}
   const interval=/^([(\[])([^,]+),([^,]+)([)\]])$/.exec(s);
   if(interval)return [bound(interval[2]),bound(interval[3]),interval[1]==='[',interval[4]===']'];
   const range=/^([^<>]+)(<=?)x(<=?)([^<>]+)$/.exec(s);
   if(range)return [number(range[1]),number(range[4]),range[2]==='<=',range[3]==='<='];
   const rev=/^([^<>]+)([<>]=?)x$/.exec(s);
   if(rev)s='x'+(rev[2][0]==='>'?'<':'>')+rev[2].slice(1)+rev[1];
   const v=/^x([<>]=?)([^<>]+)$/.exec(s);if(!v)throw Error();
   const k=number(v[2]),e=v[1].length===2;
   return v[1][0]==='<'?[-Infinity,k,false,e]:[k,Infinity,e,false]
  }).sort((x,y)=>x[0]-y[0]);
  const ok=expected.length===actual.length&&actual.every((b,i)=>sameSet(b.slice(0,2),expected[i].slice(0,2))&&b[2]===expected[i][2]&&b[3]===expected[i][3]);
  if(!ok&&(/\.\d/.test(a)||actual.some((v,i)=>i&&v[0]<=actual[i-1][1])))return skip;
  return ok?pass('已核对不等式的区间和边界。'):conflict('不等式的方向或边界不符。')
 }
 function pointDerivative(stem,a){
  const f=/^(?:已知|求|设)?(?:函数|曲线)?(?:f\(x\)|y)=([^,]+?),?(?:求)?(?:在)?(?:x=([^,处的切导斜]+?)|点\(([^,]+),([^,]+)\))(?:处)?的?(切线方程|切线斜率|导数|斜率)$/.exec(stem);
  if(!f)return skip;
  const x=number(f[2]||f[3]),[y,k=0]=expression(f[1],{},'x',x);
  if(f[4]&&f[4]!=='f('+f[3]+')'&&!equal(y,number(f[4])))return skip;
  if(!Number.isFinite(k)||Math.abs(k)>1e9)return skip;
  if(f[5]==='切线方程'){
   const eq=/^([^=]+)=([^=]+)$/.exec(a);
   if(!eq||!a.includes('y')||/[RSCTLEA]/.test(a))return skip;
   // Keep only affine occurrences of y. Reject squared lines and identities.
   const sides=eq.slice(1).map(side=>{
    let cy=0;
    const rest=side.replace(/(^|[+-])([0-9]+(?:[.][0-9]+)?[*]?)?y(?=$|[+-])/g,(_,sign,n)=>{
     cy+=(sign==='-'?-1:1)*Number(n?.replace('*','')||1);return sign+'0'
    });
    const p=expression(rest,{},'x');
    if(p.length>2)throw Error();
    return [p[0],p[1]||0,cy]
   });
   const [c,b,aY]=sides[0].map((v,i)=>v-sides[1][i]);
   if(Math.abs(aY)<1e-8)return skip;
   return equal(-b/aY,k)&&equal(-c/aY,y-k*x)?pass('已核对切线斜率和切点。'):conflict('切线与原函数在指定点的切点或斜率不符。')
  }
  return equal(number(a.replace(/^(?:k|f['′]\([^()]+\))=/,'')),k)?pass('已核对指定点的导数值。'):conflict('指定点的导数值不符。')
 }
 try{
  if(m.subject==='chemistry')return chemistry(ans);
  // Internal unary tokens cannot be supplied as arbitrary user-defined functions.
  if(/[RSCTLEA]\s*[(（]/.test(raw+ans))return skip;
  let stem=norm(raw).replace(/^(?:计算|解方程组?|解不等式|求值|化简)[:：]?/,'').replace(/=[_＿]*$/,'');
  let a=norm(ans).replace(/^(?:答案(?:为|是)?[:：]?|解[:：])/,'').replace(/^\\boxed\{(.+)\}$/,'$1');
  if(!stem||!a)return skip;
  if(/[<>]/.test(stem)&&/[RSCTLEA]\([^)]*x/.test(stem))return skip;
  if(/(?:概率|效率)(?:为|是|等于)?[:：?？_＿]*$/.test(stem)&&!/(?:比较|变化|差|增加|减少)/.test(stem)){
   const p=number(a.replace(/^(?:P|η|\\eta)=/,'').replace(/\\?%$/,''))/(/%$/.test(a)?100:1);
   if(p< -1e-9||p>1+1e-9)return conflict('概率或效率不在 0 到 1 之间。');
   return skip
  }
  if(/(?:面积|体积|周长|边长|距离|半径|直径|质量|电阻)(?:为|是|等于)?[:：_＿]*$/.test(stem)&&!/(?:变化|差|增加|减少|坐标|斜率)/.test(stem)&&number(a.replace(/^(?:[a-zA-Z])=/,'').replace(/(?:\\mathrm\{(?:kg|g|mm|cm|m|km|Ω)\}|kg|g|mm|cm|km|m|Ω|\\Omega|千克|米|欧姆)(?:\^?[23]|²|³)?$/,''))< -1e-9)return conflict('题目所求的非负量出现负数。');
  if(m.subject!=='math'||m.has_diagram||!['calculation','equation','fill','solution','short_answer'].includes(m.question_type))return skip;
  if(!stem.includes(',')&&/[=<>]/.test(stem)&&/^[\d.πR()+*/^=<>yzta-]+$/.test(stem)){
   const vars=new Set(stem.match(/[yzta]/g)||[]);
   if(vars.size===1&&!a.includes('x')){
    const [v]=vars;stem=stem.replaceAll(v,'x');a=a.replace(new RegExp('(^|[,或、<>≥≤])'+v+'(?=[_=<>]|$)','g'),'$1x')
   }
  }
  const der=/^(?:求|已知)?(?:y|f\(x\))=([^，,。]+?)[,]?的?导数$/.exec(stem);
  if(der){
   const p=expression(der[1],{},'x').slice(1).map((x,i)=>x*(i+1));
   const d=expression(a.replace(/^(?:y['′]|f['′]\(x\))=/,''),{},'x');
   if(!p.length)p.push(0);
   return p.length===d.length&&d.every((x,i)=>equal(p[i],x))?pass('本机已核对多项式导数。'):conflict('答案与多项式逐项求导结果不一致。')
  }
  if(/切线|导数|斜率/.test(stem))return pointDerivative(stem,a);
  if(/[<>]/.test(stem)){
   const c=/^([^<>]+)(<=|>=|<|>)([^<>]+)$/.exec(stem);
   return c?inequality(c,a):skip
  }
  if(stem.includes('=')){
   if(!stem.includes(',')&&stem.includes('x')&&!/[yz]/.test(stem))return solveRoots(stem,a);
   const vals={};for(const item of a.split(',')){
    const pair=/^([a-df-hj-km-np-z])=(.+)$/.exec(item);if(!pair||Object.hasOwn(vals,pair[1]))return skip;vals[pair[1]]=number(pair[2])
   }
   const eqs=stem.split(',');if(eqs.length!==Object.keys(vals).length||eqs.length>4)return skip;
   if(Object.keys(vals).some(k=>!stem.includes(k)))return skip;
   const sides=eqs.map(x=>{const p=x.split('=');if(p.length!==2)throw Error();return p.map(y=>number(y,vals))});
   return sides.every(([x,y])=>equal(x,y))?pass('已将给出的解代入各式，两边数值相符。'):conflict('给出的解代回原式后两边数值不相等。')
  }
  if(!/[+\-*/^RSCTLEA]/.test(stem))return skip;
  if(/^[0-9.()+*/^-]+$/.test(stem+a)){
   const [x,d]=rational(stem),[y,e]=rational(a);
   if(x===y&&d===e)return pass('本机精确复算的数值与答案相符。');
   if(/\.\d+/.test(a)&&d!==BigInt(1))return skip;
   return conflict('本机精确复算结果与答案不符。')
  }
  const left=number(stem),right=number(a);
  // Near an elementary function's zero, distinguish an exact symbolic zero
  // (e.g. sin(pi)) from an unverified tiny nonzero approximation.
  if(/[SCTLE]/.test(stem+a)&&left!==right&&Math.min(Math.abs(left),Math.abs(right))<1e-10&&
     Math.abs(left-right)<1e-10&&!/π/.test(stem+a))return skip;
  const same=equal(left,right);
  if(!same&&/\.\d+/.test(a)&&!Number.isInteger(left))return skip;
  return same?pass('本机复算的数值与答案相符。'):conflict('本机复算结果与答案不符。')
 }catch{return skip}
}
function verifyNumeric(m,answer){return localCheck(m,answer).summary}
if(typeof WorkerGlobalScope!=='undefined'&&self instanceof WorkerGlobalScope){
 self.onmessage=e=>self.postMessage(localCheck(e.data.m,e.data.answer))
}
function verifySolution(m,answer){
 return new Promise(resolve=>{
  let worker,finished=false;
  const timer=setTimeout(()=>done({status:'timeout',summary:'本机验算超时，尚未核验。'}),1600);
  function done(value){if(finished)return;finished=true;clearTimeout(timer);worker?.terminate();resolve(value)}
  const input={stem_md:m.stem_md,subject:m.subject,has_diagram:m.has_diagram,question_type:m.question_type};
  try{
   worker=new Worker('verify.js');
   worker.onmessage=e=>done(e.data);
   worker.onerror=e=>{e.preventDefault();done({status:'unsupported',summary:'本机暂不可验算。'})};
   worker.postMessage({m:input,answer})
  }catch{done({status:'unsupported',summary:'本机暂不可验算。'})}
 })
}


