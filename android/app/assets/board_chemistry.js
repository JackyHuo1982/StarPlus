(function(){// Chemical inventories are read only from the displayed reaction. No reaction
// completion, coefficient inference, guessed products, or oxidation assumptions.
const elements = new Set(('H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og').split(' '));
const sub = '₀₁₂₃₄₅₆₇₈₉', sup = '⁰¹²³⁴⁵⁶⁷⁸⁹';
const ink = '#192f5a', blue = '#385bd3', teal = '#007d76', orange = '#b94707';
const colors = [blue,teal,'#8b43ac',orange,'#18698a','#6a6b19'];
const digits = (s,table)=>s.replace(/\d/g,d=>table[d]);
const signed = n=>n>0?'+'+n:String(n).replace('-','−');
const clamp = n=>Math.max(0,Math.min(1,n));
const add = (a,b,k=1)=>{for(const [el,n] of b)a.set(el,(a.get(el)||0)+n*k)};

function normalize(raw) {
  return String(raw||'').slice(0,6000)
    .replace(/\\(?:xrightarrow|to|longrightarrow|rightarrow|Rightarrow|longmapsto|xlongequal)(?:\[[^\]\n]*\])?(?:\{[^{}\n]*\})?/g,'→')
    .replace(/\\(?:overset|stackrel)\{[^{}\n]*\}\{[=→]\}/g,'→')
    .replace(/\\(?:rightleftharpoons|leftrightarrow)|<=>|⇄|⇌/g,'↔')
    .replace(/(?:--?>|==?>|⟶|→)(?:\[[^\]\n]*\])?/g,'→')
    .replace(/\\(?:uparrow|downarrow|left|right|quad|qquad)|[↑↓$`]|\\[,;! ]/g,'')
    .replace(/[（]/g,'(').replace(/[）]/g,')').replace(/[−－]/g,'-').replace(/＋/g,'+')
    .replace(/[₀-₉]/g,d=>sub.indexOf(d))
    .replace(/([⁰¹²³⁴⁵⁶⁷⁸⁹]*)([⁺⁻])/g,(_,n,s)=>'^'+[...n].map(d=>sup.indexOf(d)).join('')+(s==='⁺'?'+':'-'))
    .replace(/([_^])\{([0-9]*[+-]?)\}/g,'$1$2').replace(/_(?=\d)/g,'')
    .replace(/\\(?:mathrm|text|ce|chem|rm)\{([^{}]*)\}/g,' $1 ')
    .replace(/\\(?:mathrm|text|ce|chem|rm)\{([^{}]*)\}/g,' $1 ')
    .replace(/\((?:aq|s|l|g)\)/g,'').trim();
}

// Ordinary molecular formulae and parenthesized groups, including e⁻ in
// half equations. Ambiguous free-form ionic shorthand is never balanced by AI.
function species(input) {
  const m=input.match(/^([1-9]\d{0,2})?(.+)$/);
  if(!m || input.length>48)return null;
  const factor=Number(m[1]||1);
  let f=m[2], charge=0;
  if(/^e\^?-$/.test(f))return {label:(m[1]||'')+'e⁻',atoms:new Map(),factor,charge:-1,e:true};
  const ion=f.match(/\^([1-9]\d?)?([+-])$/) || f.match(/([+-])$/);
  if(ion){
    let mult=1;
    f=f.slice(0,-ion[0].length);
    if(ion[0].startsWith('^'))mult=Number(ion[1]||1);
    else if(/^([A-Z][a-z]?)[2-9]$/.test(f)) {
      // O2- might be superoxide or oxide. Require a superscript in this case.
      if(/^(H|N|O|F|Cl|Br|I|P|S|C)\d$/.test(f))return null;
      mult=Number(f.slice(-1));f=f.slice(0,-1);
    }
    charge=mult*(ion[0].endsWith('+')?1:-1);
  }
  if(!f || f.includes('^'))return null;
  const stack=[new Map()];
  let pos=0;
  while(pos<f.length){
    if(f[pos]==='('){if(stack.length>=4)return null;stack.push(new Map());pos++;continue}
    const term=f.slice(pos).match(/^([A-Z][a-z]?|\))([1-9]\d{0,2})?/);
    if(!term)return null;
    const [,key,n]=term,k=Number(n||1);
    if(key===')'){
      if(stack.length===1 || !stack.at(-1).size)return null;
      const group=stack.pop();add(stack.at(-1),group,k);
    }else{
      if(!elements.has(key))return null;
      stack.at(-1).set(key,(stack.at(-1).get(key)||0)+k);
    }
    pos+=term[0].length;
  }
  if(stack.length!==1 || !stack[0].size || [...stack[0].values()].some(n=>n*factor>9999))return null;
  const suffix=charge?(Math.abs(charge)>1?digits(String(Math.abs(charge)),sup):'')+(charge>0?'⁺':'⁻'):'';
  return {label:(m[1]||'')+digits(f,sub)+suffix,atoms:stack[0],charge,factor};
}
function side(s){
  const parts=s.split(/\+(?=\d*(?:[A-Z(]|e))/).map(species);
  if(parts.some(p=>!p)||parts.length>6)return null;
  const atoms=new Map();
  let q=0,e=0;
  for(const part of parts){
    add(atoms,part.atoms,part.factor);
    q+=part.charge*part.factor;
    if(part.e)e+=part.factor;
  }
  return {parts,atoms,q,e,label:parts.map(p=>p.label).join(' + ')};
}
function parse(text){
  const src=normalize(text);
  let ion=null;
  for(const token of src.split(/[\u3400-\u9fff，。、：；！？:;,?!\n\r]/)){
    const line=token.replace(/\s/g,'');
    if(!line || line.length>168)continue;
    const pair=line.split(/[=→↔]/);
    if(pair.length===2){
      const a=side(pair[0]),b=side(pair[1]);
      if(!a || !b || !a.atoms.size || !b.atoms.size || (a.e && b.e))continue;
      const keys=[...new Set([...a.atoms.keys(),...b.atoms.keys()])];
      if(keys.length>6 || keys.some(k=>!a.atoms.has(k)||!b.atoms.has(k)))continue;
      if(Math.max(a.label.length,b.label.length)>25)continue;
      const balanced=keys.every(k=>a.atoms.get(k)===b.atoms.get(k)) && a.q===b.q;
      return {a,b,keys,balanced,arrow:line.includes('↔')?'⇌':'→'};
    }
    if(!ion && pair.length===1 && /[+-]$/.test(line)){
      const a=side(line);
      if(a?.parts.length===1 && a.q && a.atoms.size && a.atoms.size<=6 && a.label.length<=24)
        ion={a,keys:[...a.atoms.keys()]};
    }
  }
  return ion;
}

function inkTools(svg){
  const el=(tag,attrs)=>{
    const item=svg.ownerDocument.createElementNS('http://www.w3.org/2000/svg',tag);
    for(const [k,v] of Object.entries(attrs))item.setAttribute(k,v);
    svg.appendChild(item);return item;
  };
  const label=(x,y,value,size=16,fill=ink,weight=600)=>{
    const t=el('text',{x,y,fill,'text-anchor':'middle','font-family':'system-ui, sans-serif','font-size':size,'font-weight':weight});
    t.textContent=value;return t;
  };
  const box=(x,y,w,h,fill)=>el('rect',{x,y,width:w,height:h,rx:13,fill});
  const ball=(x,y,k,color,r=13,opacity=1)=>{
    el('circle',{cx:x,cy:y,r,fill:color,opacity});
    label(x,y+4,k,r*.84,'white',650).setAttribute('opacity',opacity);
  };
  return {label,box,ball,el};
}
function positions(side,center){
  const list=side.parts.flatMap(p=>p.e?[]:Array.from({length:p.factor},()=>[...p.atoms].flatMap(([k,n])=>Array(n).fill(k))).flat());
  const cols=Math.min(list.length,7),rows=Math.ceil(list.length/cols);
  return list.map((key,i)=>({key,x:center+((i%cols)-(Math.min(cols,list.length-Math.floor(i/cols)*cols)-1)/2)*32,
    y:137+(Math.floor(i/cols)-(rows-1)/2)*32}));
}
function render(svg,scene,t){
  const {a,b,balanced,keys,arrow}=scene;
  const {label,box,ball,el}=inkTools(svg);
  const electron=b && balanced && (a.e || b.e);
  const eq=!!b;
  const title=!eq?'离子组成':!balanced?'配平检查':electron?'电子转移':(a.q||b.q||a.parts.some(x=>x.charge)||b.parts.some(x=>x.charge))?'离子反应':'原子重排';
  label(300,25,title+' · 示意图',17,blue);
  const number=(s,k)=>s.atoms.get(k)||0;
  const diff=eq&&keys.find(k=>number(a,k)!==number(b,k));
  const idx=Math.min(keys.length-1,Math.floor(t*keys.length));
  const selected=diff||keys[idx];
  const small=[a,b].filter(Boolean).every(s=>[...s.atoms.values()].reduce((x,n)=>x+n,0)<=21);
  const panel=(s,x,c,tag)=>{
    box(x-125,39,250,171,c===teal?'#e4f7f4':'#edf2ff');
    label(x,61,tag,14,c);
    label(x,86,s.label,Math.min(22,Math.floor(265/Math.max(1,s.label.length))),ink);
    if(!small){
      label(x,142,selected+' × '+number(s,selected),24,colors[keys.indexOf(selected)]);
    }
    label(x,199,'净电荷数  '+signed(s.q),15,c);
  };
  panel(a,eq?140:300,blue,eq?'反应物':'题中离子');
  if(eq){
    panel(b,460,teal,'生成物');label(300,141,arrow,32,blue);
  }
  if(small){
    const from=positions(a,eq?140:300);
    const to=eq?positions(b,460):[];
    const destinations=new Map(keys.map(k=>[k,to.filter(p=>p.key===k)]));
    const placed=[];
    for(const [j,p] of from.entries()){
      const c=colors[keys.indexOf(p.key)];
      if(balanced){
        const q=destinations.get(p.key).shift(),u=clamp((t-.06-(from.length-1-j)*.32/from.length)/.56);
        ball(p.x,p.y,p.key,c,13,.18);ball(q.x,q.y,q.key,c,13,.18);
        const ratio=u*u*(3-2*u);
        const x=p.x+(q.x-p.x)*ratio;
        const y=p.y+(q.y-p.y)*ratio+(from.length<=7?(j%2?18:-18)*Math.sin(Math.PI*ratio):0);
        const free=(a,b)=>placed.every(v=>Math.hypot(a-v.x,b-v.y)>=27);
        let a=x,b=y;
        if(!free(a,b)){
          const rows=[108,137,166].sort((k,l)=>Math.abs(k-y)-Math.abs(l-y));
          search:for(let dx=0;dx<560;dx+=5)for(const off of [dx,-dx])for(const yy of rows){
            if(x+off>=16&&x+off<=584&&free(x+off,yy)){a=x+off;b=yy;break search}
          }
        }
        placed.push({x:a,y:b});
        ball(a,b,p.key,c);
      }else ball(p.x,p.y,p.key,c,13,p.key===selected?1:.48);
    }
    if(!balanced)for(const q of to)ball(q.x,q.y,q.key,colors[keys.indexOf(q.key)],13,q.key===selected?1:.48);
  }
  const w=Math.min(135,552/keys.length);
  keys.forEach((k,i)=>{
    const x=300+(i-(keys.length-1)/2)*w,okay=!eq||number(a,k)===number(b,k);
    box(x-w/2+2,221,w-4,51,k===selected?(okay?'#eaf1ff':'#ffebd7'):'#f3f6fb');
    label(x,241,k,16,colors[i]);label(x,262,eq?number(a,k)+(okay?' = ':' ≠ ')+number(b,k):'× '+number(a,k),w>100?16:13,okay?ink:orange);
  });
  if(electron){
    const x=365+(a.e?-1:1)*116*(t-.5);
    el('line',{x1:307,y1:295,x2:423,y2:295,stroke:'#c8d6ec','stroke-width':2});
    ball(x,295,'e⁻',orange,14);
    label(189,301,(a.e?'得到 ':'失去 ')+electron+' 个电子',17,orange);
  }else label(300,302,!eq?'各元素计数按化学式及其系数展开':diff?diff+' 原子数不同，请核对系数':!balanced?'两侧净电荷数不同，请核对电荷':'各元素原子数、总电荷分别守恒',17,!eq?ink:balanced?teal:orange);
  return title+'示意 · '+(!eq?'按化学式计数':!balanced?'按当前式子对照，尚未配平':electron?'电子数按半反应计':'只表示数量关系，不表示反应机理');
}

let prior='',scene;
function draw(svg,{body='',text='',progress=0}={}){
  const key=String(body).slice(0,6000)+'\u0000'+String(text).slice(0,6000);
  if(key!==prior){
    prior=key;
    const sentence=parse(text);
    const step=sentence?.b?null:parse(body);
    scene=sentence?.b?sentence:step?.b?step:sentence||step;
  }
  if(!scene)return '';
  return render(svg,scene,Number.isFinite(progress)?clamp(progress):0);
}

window.board_chemistry=draw})();