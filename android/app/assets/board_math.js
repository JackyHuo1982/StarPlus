(function(){// Standalone, deterministic sentence frames. No camera pixel coordinates are inferred.
const ink='#203764', blue='#425bce', green='#008778', orange='#d85c17', muted='#617590';
const cap=t=>Math.max(0,Math.min(1,t));
const lerp=(a,b,p)=>[a[0]+(b[0]-a[0])*p,a[1]+(b[1]-a[1])*p];
const pt=v=>v.map(x=>+x.toFixed(2)).join(',');
const fmt=n=>String(+n.toFixed(3)).replace('-','−');
function pens(svg,t){
  function node(name,attrs){
    const e=document.createElementNS('http://www.w3.org/2000/svg',name);
    for(const [k,v] of Object.entries(attrs)) e.setAttribute(k,String(v));
    svg.append(e);
    return e;
  }
  function label(x,y,s,c=ink,size=18,anchor='middle'){
    const e=node('text',{x,y,fill:c,'font-size':size,'font-weight':600,'text-anchor':anchor});
    e.textContent=s;
    if(anchor==='middle'&&x===497&&String(s).length>8){
      e.setAttribute('textLength','143');e.setAttribute('lengthAdjust','spacingAndGlyphs');
    }
  }
  function path(d,c=blue,w=3,dash='',opacity=1){
    node('path',{d,fill:'none',stroke:c,'stroke-width':w,'stroke-linecap':'round',
      'stroke-linejoin':'round','stroke-dasharray':dash||'none',opacity});
  }
  function edge(a,b,c=blue,p=1,dash='',w=3){
    if(p>0)path('M'+pt(a)+'L'+pt(lerp(a,b,p)),c,w,dash);
  }
  function point([x,y],name='',dx=0,dy=-11,c=ink){
    node('circle',{cx:x,cy:y,r:4.4,fill:c,stroke:'#fff','stroke-width':1.5});
    if(name)label(x+dx,y+dy,name,c,18);
  }
  function tri(a,b,c,color=blue,opacity=.06){
    node('polygon',{points:[a,b,c].map(pt).join(' '),fill:color,'fill-opacity':opacity,stroke:color,
      'stroke-width':3,'stroke-linejoin':'round'});
  }
  function angle(v,a,b,r,c,p=1){
    const dir=z=>Math.atan2(z[1]-v[1],z[0]-v[0]);
    const u=dir(a),d=Math.atan2(Math.sin(dir(b)-u),Math.cos(dir(b)-u));
    const at=q=>pt([v[0]+r*Math.cos(q),v[1]+r*Math.sin(q)]);
    if(p>0)path('M'+at(u)+'A'+r+','+r+' 0 0 '+(d>0?1:0)+' '+at(u+d*p),c,3);
  }
  function tick(a,b,c=green){
    const [x,y]=lerp(a,b,.5),q=7/Math.hypot(b[0]-a[0],b[1]-a[1]);
    const dx=q*(b[1]-a[1]),dy=q*(a[0]-b[0]);
    edge([x-dx,y-dy],[x+dx,y+dy],c);
  }
  function notes(topic,items){
    node('rect',{x:409,y:23,width:176,height:274,rx:16,fill:'#f1f5ff'});
    label(497,57,topic,ink,19);
    for(const [i,[title,desc,c]] of items.entries()){
      const y=92+i*69;
      edge([425,y-18],[569,y-18],'#d8e3fb',1,'',1);
      label(497,y+4,title,muted,15);
      label(497,y+29,desc,c,18);
    }
  }
  return {node,label,path,edge,point,tri,angle,tick,notes,t};
}

const normalize=s=>String(s||'').slice(0,5000)
  .replace(/\\(?:left|right|mathrm|displaystyle|,|;|!|quad)|[\s$]/g,'')
  .replace(/\\(?:triangle|bigtriangleup|Delta)|△|Δ/g,'三角形')
  .replace(/\\angle/g,'∠').replace(/\\perp/g,'⊥').replace(/\\parallel/g,'∥')
  .replace(/\\(?:sim|backsim)/g,'∽').replace(/\\cong/g,'≌')
  .replace(/（/g,'(').replace(/）/g,')').replace(/[−﹣]/g,'-').replace(/＝/g,'=')
  .replace(/²/g,'^2').replace(/³/g,'^3').replace(/\^\{([23])\}/g,'^$1')
  .replace(/\\(?:d|t)?frac\{(-?\d+)\}\{(\d+)\}/g,'$1/$2').replace(/\\(?:times|cdot)|×/g,'*');

// Only accept complete numeric polynomials. Reject an unrecognised suffix instead
// of accidentally drawing the first two terms of a different function.
const number='(?:\\d+(?:\\.\\d+)?(?:/\\d+(?:\\.\\d+)?)?)';
function asNum(x){
  const [n,d=1]=x.split('/');
  return Number(n)/Number(d);
}
function polynomial(expr){
  if(!expr||expr.length>72||!expr.includes('x'))return;
  const vertex=expr.match(new RegExp('^([+-]?)('+number+')?\\*?\\(x([+-]'+number+')\\)\\^2([+-]'+number+')?$'));
  const coef=[0,0,0,0];
  if(vertex){
    const a=(vertex[1]==='-'?-1:1)*asNum(vertex[2]||'1'), b=asNum(vertex[3]);
    coef.splice(0,3,a*b*b+asNum(vertex[4]||'0'),2*a*b,a);
  }else{
    const pieces=expr.match(/[+-]?[^+-]+/g);
    if(!pieces||pieces.join('')!==expr)return;
    for(const p of pieces){
      const m=p.match(new RegExp('^([+-]?)('+number+')?(\\*?x(?:\\^([23]))?)?$'));
      if(!m||(!m[2]&&!m[3])||(!m[2]&&m[3]?.startsWith('*')))return;
      coef[m[3]?Number(m[4]||1):0]+=(m[1]==='-'?-1:1)*asNum(m[2]||'1');
    }
  }
  if(!coef.every(n=>Number.isFinite(n)&&Math.abs(n)<1000))return;
  const [d,c,b,a]=coef;
  if(!(a||b||c))return;
  return {name:expr.replace(/\*/g,'').replace(/\^2/g,'²').replace(/\^3/g,'³'),
    center:a?0:b?-c/(2*b):0,value:x=>((a*x+b)*x+c)*x+d,slope:x=>(3*a*x+2*b)*x+c};
}
function curve(p,step,stem){
  const tangent=/切线|切点|求导|导数|斜率/.test(step);
  const shifting=/平移|[向往][上下左右]移/.test(step);
  const all=stem+'；'+step;
  if(!/函数|抛物线|图象|图像|曲线|直线|平移|切线|斜率|求导|f\(x\)|y=/.test(all))return '';
  const matches=[...all.matchAll(/(?:f\(x\)|y)=([^，。；、：,;:？！\u4e00-\u9fff]+)/g)];
  const first=matches.find(m=>m[0].startsWith('f('))||matches[0];
  if(!first)return '';
  const f=polynomial(first[1].replace(/\.$/,''));
  if(!f)return '';
  let dx=0,dy=0,x0;
  if(shifting){
    const pattern=new RegExp('[向往]?([左右上下])(?:平移|移动|移)('+number+')(?:个)?(?:单位|格)?','g');
    const moves=[...step.matchAll(pattern)];
    if(!moves.length)return '';
    for(const [,dir,n] of moves){
      const dist=asNum(n);
      if(!Number.isFinite(dist)||dist>12)return '';
      if(dir==='左'||dir==='右')dx+=(dir==='右'?1:-1)*dist;
      else dy+=(dir==='上'?1:-1)*dist;
    }
    if(!(dx||dy))return '';
  }else if(tangent){
    const at=new RegExp('(?:x(?:_?0)?=|[点过在][A-Z]?\\(|[A-Z]\\(|[fF][′\\x27]\\()([+-]?'+number+')(?=[,，)处时的上。；或求]|$)');
    const hit=step.match(at)||stem.match(at);
    if(hit)x0=asNum(hit[1]);
    if(x0!==undefined&&(!Number.isFinite(x0)||Math.abs(x0)>15))return '';
  }
  const left=Math.min(-3,f.center-2,(x0??0)-2,f.center+dx-2);
  const right=Math.max(3,f.center+2,(x0??0)+2,f.center+dx+2);
  if(right-left>32)return '';
  const xs=Array.from({length:121},(_,i)=>left+(right-left)*i/120);
  const values=xs.flatMap(x=>[f.value(x),f.value(x-dx)+dy]);
  const low=Math.min(-1,...values),high=Math.max(1,...values);
  const pad=(high-low)*.08, min=low-pad,max=high+pad;
  const pos=(x,y)=>[36+336*(x-left)/(right-left),273-226*(y-min)/(max-min)];
  const {path,edge,point,notes,label,t}=p;
  const [ox,oy]=pos(0,0);
  const gridStep=span=>10**Math.floor(Math.log10(span/4))*(span/10**Math.floor(Math.log10(span/4))>10?5:2);
  const sx=gridStep(right-left),sy=gridStep(max-min);
  for(let x=sx*Math.ceil(left/sx);x<=right;x+=sx)edge(pos(x,min),pos(x,max),'#dce6f9',1,'',1);
  for(let y=sy*Math.ceil(min/sy);y<=max;y+=sy)edge(pos(left,y),pos(right,y),'#dce6f9',1,'',1);
  path('M26,'+oy+'H386m-7,-4l7,4l-7,4M'+ox+',282V32m-4,7l4,-7l4,7',muted,1.7);
  label(394,oy+5,'x',muted,16);label(ox,22,'y',muted,16);label(ox-9,oy+17,'O',muted,14);
  if(sx<right)label(pos(sx,0)[0],oy+17,fmt(sx),muted,13);
  if(sy<max)label(ox-5,pos(0,sy)[1]+4,fmt(sy),muted,13,'end');
  const graph=(h,k,r,c)=>path('M'+xs.slice(0,Math.max(2,Math.ceil(121*r))).map(x=>pt(pos(x,f.value(x-h)+k))).join('L'),c,3.4);
  graph(0,0,shifting||tangent?1:t,blue);
  const title=f.name.length<=13?'y='+f.name:'原函数图像';
  if(shifting){
    graph(dx*t,dy*t,1,green);
    const x=f.center,y=f.value(x),a=pos(x,y),b=pos(x+dx*t,y+dy*t);
    edge(a,b,orange,1,'5 5');point(a,'',0,0,blue);point(b,'',0,0,orange);
    notes('图像平移',[['蓝色曲线',title,blue],['水平移动',dx?(dx>0?'右移 ':'左移 ')+fmt(Math.abs(dx)):'保持不变',green],['竖直移动',dy?(dy>0?'上移 ':'下移 ')+fmt(Math.abs(dy)):'保持不变',green]]);
    return '平移示意 · 橙色线段连接原来的点与移动后的对应点。';
  }
  if(tangent){
    const x=x0===undefined?left*.6+(right-left)*.6*t:x0, y=f.value(x),k=f.slope(x);
    const bounds=k?[(min-y)/k+x,(max-y)/k+x].sort((a,b)=>a-b):[left,right];
    const r=x0===undefined?1:t;
    const a=x+(Math.max(left,bounds[0])-x)*r,b=x+(Math.min(right,bounds[1])-x)*r;
    edge(pos(x,0),pos(x,y),green,1,'5 5',2);
    edge(pos(a,y+k*(a-x)),pos(b,y+k*(b-x)),orange);
    point(pos(x,y),'',0,0,orange);
    notes('切线示意',[['蓝色曲线',title,blue],['当前横坐标',fmt(x),green],['切线斜率','≈ '+fmt(k),orange]]);
    return '切线示意 · 橙色切线的斜率等于函数在切点处的导数。';
  }
  const x=left+(right-left)*t,y=f.value(x);
  edge(pos(x,0),pos(x,y),green,1,'5 5',2);point(pos(x,y),'',0,0,orange);
  notes('函数图像',[['表达式',title,blue],['横坐标 x','≈ '+fmt(x),green],['纵坐标 y','≈ '+fmt(y),orange]]);
  return '函数示意 · 沿曲线观察横坐标与函数值的对应关系。';
}

function geometry(p,step,stem){
  const {edge,angle,point,node,tick,tri,notes,t}=p;
  const all=step+'；'+stem;
  if(/棱锥|棱柱|二面角|空间向量|直线与平面/.test(all)&&!(/正方形/.test(step)&&/对角线/.test(step)))return '';
  if(/正方形/.test(all)&&/对角线|交点|中心|中点|勾股|\\sqrt|√|[A-Z]{2}/.test(step)){
    const letters=all.match(/正方形([A-Z]{4})(?![A-Z])|(?:^|[^A-Z])([A-Z]{4})(?:是|为)正方形/);
    const vertices=letters?.[1]||letters?.[2]||'ABCD';
    if(new Set(vertices).size!==4)return '';
    const [a,b,c,d]=vertices;
    const explicit=all.match(/(?:交于|交点为|中心为|对角线的交点是)(?:点)?([A-Z])(?![A-Z])/);
    const o=explicit?.[1]||[...'OMNPQ'].find(k=>!vertices.includes(k));
    if(vertices.includes(o))return '';
    const A=[93,55],B=[301,55],C=[301,263],D=[93,263],O=lerp(A,C,.5);
    tri(A,B,C);tri(C,D,A);
    edge(A,C,orange,cap(t*1.8),'',4);
    edge(B,D,green,cap((t-.35)/.65),'7 5');
    point(A,a,-11,-9);point(B,b,11,-9);point(C,c,13,20);point(D,d,-11,20);
    if(t>.68){
      point(O,o,0,-15,ink);
      tick(A,O,orange);tick(O,C,orange);
    }
    notes('正方形对角线',[['勾股定理',a+c+' = √2 × '+a+d,orange],
      ['两条对角线','相等且互相平分',green],['交点到顶点',o+a+' = '+a+c+' / 2',blue]]);
    return '正方形示意 · 记对角线交点为 '+o+'。对角线长是边长的 √2 倍，交点平分对角线。';
  }
  if(/圆|⊙/.test(all)&&/切线|弦|垂径/.test(step)){
    const tangent=/切线/.test(step);
    const o=[200,153],u=[200,tangent?266:220],d=[200,266];
    const h=Math.sqrt(113**2-(u[1]-153)**2),a=[tangent?40:200-h,u[1]],b=[tangent?360:200+h,u[1]];
    node('circle',{cx:200,cy:153,r:113,fill:'#f1f7ff',stroke:blue,'stroke-width':3});
    edge(a,b,green);
    edge(o,d,orange,t);point(o,'圆心',0,-10,blue);
    if(t>.65){
      point(u,tangent?'切点':'弦中点',0,tangent?26:46,orange);
      p.path('M200,'+(u[1]-15)+'h15v15',orange,2);
      if(!tangent){tick(a,u);tick(u,b)}
    }
    notes(tangent?'圆的切线':'垂径定理',[['已知图形',tangent?'圆与切线':'圆与弦',blue],['辅助线',tangent?'连接圆心和切点':'过圆心作垂线',orange],['观察关系',tangent?'半径垂直切线':'垂线平分弦',green]]);
    return tangent?'示意 · 经过切点的半径垂直于切线。':'示意 · 垂直于弦的直径平分这条弦。';
  }
  if(/三角形|∽|≌|全等|相似/.test(all)&&/全等|相似|∽|≌/.test(step)){
    const equal=/全等|≌/.test(step),scale=equal?1:.72;
    const a=[34,235],b=[185,235],c=[90,89];
    const u=[220,235],v=[220+scale*151,235],w=[220+scale*56,235-scale*146];
    tri(a,b,c);tri(u,v,w,green);angle(a,b,c,26,orange,t);angle(u,v,w,26,orange,t);
    edge(a,b,orange,t,'',5);edge(u,v,orange,t,'',5);
    if(equal&&t>.5){tick(a,b,orange);tick(u,v,orange)}
    notes(equal?'全等三角形':'相似三角形',[['第一步','找对应顶点',blue],['橙色角弧','对应角相等',orange],['对应边',equal?'长度相等':'长度成比例',green]]);
    return '性质示意 · 先确定对应顺序，再比较标出的边和角。';
  }
  if(/中位线/.test(step)){
    const a=[166,53],b=[50,256],c=[362,256],d=lerp(a,b,.5),e=lerp(a,c,.5);
    tri(a,b,c);edge(d,e,orange,t,'',4);edge(b,c,green);point(d,'中点',-18,-10,orange);point(e,'中点',21,-10,orange);
    notes('三角形中位线',[['起点与终点','两边的中点',blue],['橙色线段','平行于第三边',orange],['长度关系','第三边的一半',green]]);
    return '中位线示意 · 连接两条边的中点，比较中位线与第三边。';
  }
  const kind=/角平分线|平分∠/.test(step)?'angle':/中线|中点/.test(step)?'median':/作高|高线|作垂线|垂足|⊥|垂直于/.test(step)?'height':'';
  if(kind&&/三角形|垂足|作高|角平分线|平分∠|中线|过.作|作[A-Z]{2}⊥/.test(all)){
    const a=[140,50],b=[41,250],c=[362,250];
    const ratio=Math.hypot(a[0]-b[0],200)/(Math.hypot(a[0]-b[0],200)+Math.hypot(a[0]-c[0],200));
    const d=kind==='height'?[a[0],250]:lerp(b,c,kind==='angle'?ratio:.5);
    tri(a,b,c);edge(a,d,orange,t,'',3.5);point(a);
    if(t>.55){
      if(kind==='height')p.path('M140,234h16v16',green,2.6);
      if(kind==='median'){tick(b,d);tick(d,c)}
      if(kind==='angle'){angle(a,b,d,50,green);angle(a,d,c,50,green)}
      point(d,'',0,0,orange);
    }
    const [title,tag,rule]=kind==='height'?['三角形的高','垂足','垂直于底边']:kind==='median'?['三角形的中线','中点','平分对边']:['角平分线','交点','平分顶角'];
    if(t>.55)p.label(d[0],278,tag,green);
    notes(title,[['从哪里出发','三角形顶点',blue],['作辅助线',title,orange],['几何关系',rule,green]]);
    return '作图示意 · 观察橙色线段怎样'+rule+'。';
  }
  if(/勾股|直角三角形/.test(step)){
    const a=[65,245],b=[336,245],c=[65,64];
    tri(a,b,c);p.path('M65,226h19v19',green,2.5);
    edge(c,b,orange,t,'',5);p.label(45,159,'a',blue);p.label(196,274,'b',blue);p.label(219,141,'c',orange);
    notes('勾股定理',[['两条直角边','a、b',blue],['直角的对边','斜边 c',orange],['平方关系','a² + b² = c²',green]]);
    return '直角三角形示意 · 这里用 c 表示斜边，两直角边的平方和等于斜边的平方。';
  }
  return '';
}

function draw(svg,{body,text,stem,progress=0}){
  const p=pens(svg,cap(Number(progress)||0));
  const sentence=normalize(text),step=normalize(body),question=normalize(stem);
  for(const current of [sentence,step]){
    if(!current)continue;
    const result=geometry(p,current,question+'；'+step)||curve(p,current,question+'；'+step);
    if(result)return result;
  }
  return '';
}

window.board_math=draw})();