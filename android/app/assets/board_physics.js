(function(){// Local principle diagrams. The drawing never infers a scale, branch value or angle from a photograph.
const navy='#183767', indigo='#395ad1', teal='#00867b', orange='#ce570e', faint='#d9e4f6', gray='#526d91';
const clamp=x=>Math.min(1,Math.max(0,x));
const phase=(p,a,b)=>clamp((p-a)/(b-a));

function tools(svg) {
  function add(tag,attrs) {
    const el=svg.ownerDocument.createElementNS('http://www.w3.org/2000/svg',tag);
    for(const [k,v] of Object.entries(attrs))el.setAttribute(k,v);
    svg.appendChild(el);
    return el;
  }
  const line=(x1,y1,x2,y2,stroke=navy,w=3,dash='none')=>add('line',{x1,y1,x2,y2,stroke,'stroke-width':w,'stroke-linecap':'round','stroke-dasharray':dash});
  const path=(d,stroke=indigo,fill='none',w=3)=>add('path',{d,stroke,fill,'stroke-width':w,'stroke-linecap':'round','stroke-linejoin':'round'});
  const rect=(x,y,width,height,fill,rx=10,stroke='none')=>add('rect',{x,y,width,height,rx,fill,stroke,'stroke-width':2});
  const point=(cx,cy,fill,r=5)=>add('circle',{cx,cy,fill});
  const label=(x,y,value,fill=navy,size=17,anchor='middle')=>{
    const t=add('text',{x,y,fill,'font-size':size,'text-anchor':anchor,'font-weight':600,'font-family':'system-ui, Microsoft YaHei, sans-serif'});
    t.textContent=value;
  };
  function arrow(x,y,u,v,c,k=1,w=3.5){
    const len=Math.hypot(u-x,v-y);
    if(k*len<1)return;
    const a=(u-x)/len,b=(v-y)/len,m=Math.min(11,len*k*.55);
    const X=x+(u-x)*k,Y=y+(v-y)*k;
    line(x,y,X-a*m*.66,Y-b*m*.66,c,w);
    path('M'+X+' '+Y+' l'+(-a*m-b*m*.5)+' '+(-b*m+a*m*.5)+' l'+(b*m)+' '+(-a*m)+' Z',c,c,1);
  }
  function note(title,items,p,sub){
    rect(386,16,202,288,'#f1f6ff',17);
    label(404,53,title,navy,20,'start');
    line(404,71,570,71,faint,2);
    const focus=Math.min(items.length-1,Math.floor(p*items.length));
    items.forEach(([c,first,second],i)=>{
      const y=104+80*i;
      point(410,y-6,c,i===focus?6:4);
      label(424,y,first,c,17,'start');
      label(404,y+29,second,gray,15,'start');
    });
    label(187,296,sub,gray,15);
  }
  return {line,path,rect,point,label,arrow,note};
}

function force(g,q,p,drop) {
  const {point,line,path,rect,arrow,label,note}=g;
  const incline=!drop && /斜面|沿坡/.test(q);
  const flat=!drop && !incline && /水平桌面|水平地面|水平面|水平木板|水平传送带|桌面上|水平支持面/.test(q);
  if(!drop && !incline && !flat && !/重力|竖直向下/.test(q))return '';
  // A single force is safer than an invented free-body diagram when contact is not established.
  const contact=(flat||incline) && !/脱离|离开|支持力为零|无支持力|弹起|天花板|腾空|悬挂|斜面下方|倒置/.test(q);
  const tilt=incline&&contact?-.42:0;
  const a=Math.cos(tilt),b=Math.sin(tilt),X=186,Y=153;
  const P=(s,t)=>[X+a*s-b*t,Y+b*s+a*t];
  if(contact){
    const L=P(-156,29),R=P(156,29);
    path('M'+L.join(' ')+' L'+R.join(' ')+' V263 H'+L[0]+' Z','none','#e8effc',0);
    line(...L,...R,gray,3);
  }
  rect(143,124,86,58,'#d5e3ff',6,indigo).setAttribute('transform','rotate('+(tilt*180/Math.PI)+' 186 153)');
  const down=phase(p,0,.34),normal=phase(p,.22,.68);
  arrow(X,Y,X,253,orange,down);
  label(210,247,'G',orange,19);
  const items=[[orange,'重力 G','方向始终竖直向下']];
  if(contact){
    const N=P(0,-100);
    arrow(X,Y,...N,teal,normal);
    label(N[0]+20,N[1]+6,'N',teal,19);
    items.push([teal,'支持力 N','垂直接触面向外']);
  }
  // Show a tangential force only for a stationary surface and an unambiguous sliding direction.
  let sign=0;
  if(contact && /滑动摩擦|粗糙/.test(q) && !/传送带|光滑|不计摩擦|忽略摩擦|静摩擦|往返|来回|改变方向|静止后/.test(q)){
    const pos=incline?/上滑|沿斜面向上滑|滑上斜面/.test(q):/向右滑|向右做匀速直线运动/.test(q);
    const neg=incline?/下滑|沿斜面向下滑|滑下斜面/.test(q):/向左滑|向左做匀速直线运动/.test(q);
    if(pos!==neg) sign=pos?-1:1;
  }
  if(sign){
    const F=P(119*sign,0);
    arrow(X,Y,...F,indigo,phase(p,.52,1));
    label(F[0],F[1]-13,'f',indigo,20);
    items.push([indigo,'滑动摩擦力 f','与相对滑动方向相反']);
  }else if(drop){
    items.push([teal,'自由落体','忽略空气阻力']);
  }
  point(X,Y,navy);
  note(drop?'自由落体':incline&&contact?'斜面受力':'受力方向',items,p,'只示意所标力的方向，不比较大小');
  return '受力示意 · '+items.filter(r=>r[0]!==teal||contact).map(r=>r[1]).join('、');
}

function motion(g,q,p) {
  const {line,point,arrow,label,note}=g;
  const slower=/匀减速|速度均匀减小/.test(q),faster=/匀加速|速度均匀增大/.test(q);
  if((slower&&faster)||/圆周|反向|往返|先加速后|先匀速后|变向/.test(q))return '';
  if(!slower&&!faster&&!/匀速直线|直线匀速/.test(q))return '';
  const sign=slower?-1:faster?1:0;
  const fromRest=faster&&/由静止|从静止|初速度为零/.test(q);
  const m=fromRest?1:.65;
  const pos=t=>38+285*(t+sign*m*t*(t-1));
  const speed=t=>1+sign*m*(2*t-1);
  const X=pos(p);
  line(28,185,344,185,faint,4);
  for(let i=0;i<=4;i++){
    const x=pos(i/4);
    line(x,177,x,195,gray,2);
    if(i/4<=p)point(x,185,teal,4);
  }
  line(38,185,X,185,teal);
  point(X,155,indigo,15);
  arrow(X-22*speed(p),108,X+22*speed(p),108,orange);
  label(X,90,'v',orange,19);
  label(38,218,'起点',gray,15);
  label(322,218,'终点',gray,15);
  note(sign?(slower?'匀减速直线运动':'匀加速直线运动'):'匀速直线运动',
    [[teal,'相等时间间隔','刻度代表相邻时刻'],[orange,'速度大小',sign?(slower?'均匀减小':'均匀增大'):'保持不变'],[indigo,'相邻位置的距离',sign?(slower?'逐段减小':'逐段增大'):'每一段都相等']],p,'沿运动方向展开的一段轨迹，非实际比例');
  return '直线运动示意 · 等时间比较位移';
}

function mirror(g,p){
  const {line,path,arrow,label,note}=g;
  line(30,224,345,224,navy,4);
  for(let x=36;x<345;x+=14)line(x,228,x-8,237,gray,1.6);
  line(188,35,188,224,gray,2,'6 6');
  label(188,25,'法线',gray,15);
  const k=phase(p,.05,.5),l=phase(p,.5,.95);
  line(53,72,188,224,faint,2);
  line(188,224,323,72,faint,2);
  arrow(53,72,188,224,indigo,k);
  arrow(188,224,323,72,teal,l);
  label(71,52,'入射光',indigo);
  label(304,52,'反射光',teal);
  path('M155 187 A49.6 49.6 0 0 1 188 174.4',orange);
  path('M188 174.4 A49.6 49.6 0 0 1 221 187',orange);
  label(161,160,'i',orange,18);label(215,160,'r',orange,18);
  note('光的反射',[[indigo,'入射角 i','入射光与法线的夹角'],[teal,'反射角 r','反射光与法线的夹角'],[orange,'r = i','两角都从法线量起']],p,'镜面反射示意，角度不按实际比例');
  return '光路示意 · 反射角等于入射角';
}

function lens(g,p){
  const {line,path,point,arrow,label,note}=g;
  line(21,164,360,164,gray,2,'6 5');
  path('M185 42 Q149 164 185 264 Q221 164 185 42 Z',indigo,'#e2ecff',2);
  for(const x of [90,280]){point(x,164,orange);label(x,189,'F',orange,17)}
  point(185,164,navy,4);label(202,186,'O',navy,17);
  for(const y of [92,236]){
    arrow(27,y,185,y,indigo,phase(p,0,.45));
    arrow(185,y,356,164+(164-y)*.8,teal,phase(p,.45,1));
  }
  note('凸透镜会聚',[[indigo,'平行入射','入射光平行于主光轴'],[teal,'折射方向','出射光经过另一侧焦点'],[orange,'焦点 F','主光轴上的会聚点']],p,'薄凸透镜近轴光线示意');
  return '凸透镜示意 · 平行主光轴的光线经过焦点';
}

function circuit(g,parallel,p){
  const {line,point,arrow,label,note,rect}=g;
  const x=52,r=324;
  const wire=(a,b,c,d)=>line(a,b,c,d,navy,3);
  wire(x,75,178,75);wire(198,75,r,75);
  wire(178,54,178,96);wire(198,63,198,87);
  label(157,58,'+',orange,19);label(219,58,'−',navy,19);
  const bottom=parallel?231:204;
  wire(x,75,x,bottom);wire(r,75,r,bottom);wire(x,bottom,r,bottom);
  const resistor=(cx,y,k,c)=>{
    rect(cx-29,y-15,58,30,'#fff',2,c);
    label(cx,y+6,k,c,16);
  };
  arrow(x,86,x,134,orange,phase(p,0,.25));
  if(parallel){
    wire(x,159,r,159);
    point(x,159,navy);point(r,159,navy);
    resistor(188,159,'R₁',indigo);resistor(188,231,'R₂',teal);
    arrow(68,159,145,159,indigo,phase(p,.25,.72));
    arrow(68,231,145,231,teal,phase(p,.25,.72));
  }else{
    resistor(115,bottom,'R₁',indigo);resistor(261,bottom,'R₂',teal);
    arrow(151,bottom,222,bottom,orange,phase(p,.27,.72));
  }
  arrow(r,136,r,86,orange,phase(p,.7,1));
  note(parallel?'并联电路':'串联电路',parallel?
    [[indigo,'支路电压相等','U₁ = U₂'],[teal,'干路电流为总和','I = I₁ + I₂'],[orange,'电流方向','先分流，再汇合']]:
    [[indigo,'各处电流相等','I = I₁ = I₂'],[teal,'总电压为分压之和','U = U₁ + U₂'],[orange,'电流方向','沿同一条通路流动']],p,'两电阻闭合回路原理图，不代替原题电路');
  return '电路示意 · 两电阻'+(parallel?'并联分流':'串联分压');
}

function bulb(g,p){
  const {line,point,path,label,note}=g;
  for(let k=0;k<2;k++){
    const x=k?268:101,y=135;
    const glow=k?phase(p,.32,.9):phase(p,0,.4);
    const radius=k?72:56;
    point(x,y,k?'#ffefb9':'#fff5dc',radius*glow);
    point(x,y,navy,39);
    point(x,y,glow>.15?(k?'#ffd354':'#ffe6a1'):'#f4f7ff',36);
    for(let i=0;i<12;i++){
      const a=(i*30)*Math.PI/180;
      if(Math.sin(a)>.7)continue;
      const ux=Math.cos(a),uy=Math.sin(a),l=46+(k?26:11)*glow;
      if(glow>0)line(x+ux*45,y+uy*45,x+ux*l,y+uy*l,orange,k?4:2);
    }
    path('M'+(x-12)+' 182 v-32 l-5 -16 10 6 7 -6 7 6 10 -6 -5 16 v32',navy,'none',2);
    for(let i=0;i<3;i++)line(x-15,177+i*6,x+15,177+i*6,gray,4);
    label(x,226,k?'实际功率较大':'实际功率较小',k?orange:indigo,16);
    label(x,254,k?'较亮':'较暗',navy,18);
  }
  note('灯泡亮度',[[indigo,'实际功率','P = UI（直流电路）'],[teal,'电能转化','电能转化为光能和内能'],[orange,'同一灯泡比较','实际功率越大，通常越亮']],p,'同一白炽灯在正常工作范围内的两种状态');
  return '灯泡示意 · 比较实际功率，不能只看额定功率';
}

function ohm(g,p){
  const {line,point,arrow,label,note}=g;
  arrow(53,248,350,248,navy);arrow(53,248,53,36,navy);
  label(341,271,'U');label(34,43,'I');label(36,266,'O');
  const x=53+257*p,y=248-168*p;
  line(53,248,310,80,faint,3);line(53,248,x,y,indigo,4);
  line(53,y,x,y,teal,2,'4 5');line(x,248,x,y,orange,2,'4 5');point(x,y,indigo,6);
  note('欧姆定律',[[orange,'横轴表示电压','U 的单位为伏特'],[teal,'纵轴表示电流','I 的单位为安培'],[indigo,'I = U / R','电阻恒定，斜率为 1/R']],p,'定值电阻的电流与电压关系示意');
  return '关系图示意 · 定值电阻的电流与电压成正比';
}

function draw(svg,{body='',text='',stem='',progress=0}={}){
  const p=clamp(Number(progress)||0);
  const q=[text,body,stem].map(v=>String(v||'').slice(0,3500).replace(/\s+/g,'')).join('。');
  const g=tools(svg);
  // Match current narration first. A broad subject word alone never selects a circuit topology.
  for(const section of q.split('。')){
    if(/亮暗|明暗|亮度|灯泡|电功率|实际功率|额定功率|发光/.test(section)&&/灯泡|白炽灯|小灯|电灯/.test(q)&&/亮|暗|功率|发光|电能转化/.test(q)&&!/发光二极管|LED|节能灯/i.test(q))return bulb(g,p);
    if(/反射角|反射定律|镜面反射|平面镜/.test(section)&&!/垂直入射|沿法线入射|全反射|漫反射/.test(q))return mirror(g,p);
    if(/凸透镜/.test(section)&&!/凹透镜|水中|液体中|发散透镜/.test(q))return lens(g,p);
    if(/串联|并联/.test(section)&&!/断路|短路|开关断开|电容|混联/.test(q)&&/电流|电阻|电压|电路|灯泡/.test(q)){
      const series=/串联/.test(q),branches=/并联/.test(q);
      if(series!==branches)return circuit(g,branches,p);
    }
    if(/欧姆定律|定值电阻/.test(section)&&!/非线性|灯丝|热敏|电阻变化/.test(q))return ohm(g,p);
    if(/匀速直线|直线匀速|匀加速|匀减速/.test(section)){
      const title=motion(g,q,p);if(title)return title;
    }
    if(/自由落体/.test(section)&&!/考虑空气阻力|受到空气阻力/.test(q))return force(g,q,p,true);
    if(/重力|支持力|滑动摩擦|受力分析|受力示意|斜面|摩擦力/.test(section)&&!/失重|浮力|天体|万有引力|离心/.test(q))return force(g,q,p,false);
  }
  return '';
}

window.board_physics=draw})();