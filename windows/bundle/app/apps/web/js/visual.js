import {renderIntoElement} from './render.js?v=20261221i';
const ns='http://www.w3.org/2000/svg';
function shape(name,attrs){
 const n=document.createElementNS(ns,name);
 for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);
 return n
}
function coords(text){
 const points=new Map();
 for(const m of text.replace(/\\(?:left|right)|[$\s]/g,'').matchAll(/([A-Z])[（(](-?\d+(?:\.\d+)?)[,，](-?\d+(?:\.\d+)?)[)）]/g)){
 if(points.has(m[1])&&String(points.get(m[1]))!==String([+m[2],+m[3]]))return new Map();
 points.set(m[1],[+m[2],+m[3]]);
 }
 return points
}
function plot(pts){
 const xs=[...pts.values()].map(p=>p[0]),ys=[...pts.values()].map(p=>p[1]);
 const mid=a=>(Math.min(...a)+Math.max(...a))/2;
 const scale=Math.min(410/(Math.max(...xs)-Math.min(...xs)),226/(Math.max(...ys)-Math.min(...ys)),100);
 return new Map([...pts].map(([k,[x,y]])=>[k,[240+scale*(x-mid(xs)),140-scale*(y-mid(ys))]]))
}
export function mount(dialog,body,copy){
 const block=document.createElement('div');block.className='sp-visual';
 block.innerHTML='<button type="button" class="btn btn-sm">图解这一步</button>';
 copy.after(block);
 block.firstChild.onclick=()=>{
 block.innerHTML='<div class="sp-canvas"><svg viewBox="0 0 480 280" aria-label="动态辅助线示意图"></svg></div><div class="sp-caption"></div><div class="sp-tools"><button>上一步</button><button>播放</button><button>下一步</button><button>撤销标注</button><button>GeoGebra 交互</button><button>收起</button></div><small></small>';
 const svg=block.querySelector('svg'),note=block.querySelector('small'),caption=block.querySelector('.sp-caption');
 const [prev,play,next,undo,ggb,close]=block.querySelectorAll('button');
 const src=document.querySelector('#diagramsGrid:not(.hidden) img[src]');
 const raw=coords(body), pts=src?new Map():plot(raw);
 const lines=[],clauses=String(body).split(/(?<=[。；！？\n])/).filter(s=>s.trim());
 const manual=[];
 if(src){
 const img=src.cloneNode(false);img.removeAttribute('id');block.querySelector('.sp-canvas').prepend(img);
 note.textContent='保留原题图。依次点选两点画辅助线，点选三角形三个顶点可依次连接。标注仅供演示。';
 }else if(raw.size>=2){
 for(const m of body.matchAll(/(?:[A-Z]{2,3})(?![A-Z])/g)){
 const a=m[0].split('');
 if(a.every(k=>pts.has(k)))for(let i=0;i<(a.length===3?3:1);i++)lines.push([a[i],a[(i+1)%a.length]]);
 }
 note.textContent='仅绘制本步明确给出的坐标。点选任意两处可添加示意线。';
 }else{
 note.textContent='按顺序查看本步推导。点选画布任意两处，可绘制辅助线。';
 }
 let current=0,timer;
 const count=()=>Math.max(1,clauses.length,lines.length,pts.size);
 function stop(){clearInterval(timer);timer=null;play.textContent='播放'}
 function draw(i,sentence){
 current=Math.min(count()-1,Math.max(0,i));
 svg.replaceChildren();
 const line=(x1,y1,x2,y2,color,dash)=>svg.append(shape('line',{x1,y1,x2,y2,stroke:color,'stroke-width':3,'stroke-dasharray':dash||'none'}));
 const label=(x,y,text)=>{const t=shape('text',{x,y,fill:'#244bc6','font-size':17,'font-weight':600});t.textContent=text;svg.append(t)};
 if(!src&&raw.size<2&&!pts.size){
 svg.setAttribute('viewBox','0 0 480 60');
 for(let j=0;j<Math.min(count(),12);j++){
 const x=28+j*420/Math.max(1,Math.min(12,count())-1);
 if(j)line(x-420/Math.max(1,Math.min(12,count())-1),30,x,30,j<=current?'#3574ed':'#dce5fa');
 svg.append(shape('circle',{cx:x,cy:30,r:15,fill:j===current?'#b2eeeb':'#e3ebff'}));label(x-6,36,j+1)
 }
 }else svg.setAttribute('viewBox','0 0 480 280');
 lines.forEach(([a,b],j)=>{if(j<=current)line(...pts.get(a),...pts.get(b),j===current?'#e76814':'#3262ed','7 3')});
 const focus=sentence||clauses[current]||body;
 for(const match of focus.matchAll(/(?:∠|\\angle)\s*([A-Z])([A-Z])([A-Z])/g)){
   const [a,b,c]=match.slice(1).map(k=>pts.get(k));if(!a||!b||!c)continue;
   const theta=p=>Math.atan2(p[1]-b[1],p[0]-b[0]),arc=t=>[b[0]+18*Math.cos(t),b[1]+18*Math.sin(t)].join(' ');
   svg.append(shape('path',{d:'M '+arc(theta(a))+' A18 18 0 0 '+(Math.sin(theta(c)-theta(a))>0?1:0)+' '+arc(theta(c)),stroke:'#e77820','stroke-width':3,fill:'none'}));
 }
 let j=0;for(const [key,[x,y]] of pts){
 svg.append(shape('circle',{cx:x,cy:y,r:j===current?6:4,fill:j++===current?'#e76814':'#3262ed'}));label(x+6,y-6,key);
 }
 renderIntoElement(caption,sentence||clauses[Math.min(current,clauses.length-1)]||body);
 prev.disabled=!current;next.disabled=current===count()-1;undo.disabled=!manual.length;ggb.disabled=!pts.size;
 }
 function shift(n){return ()=>{stop();draw(current+n)}}
 prev.onclick=shift(-1);next.onclick=shift(1);
 play.onclick=()=>{if(timer)return stop();draw(0);play.textContent='暂停';timer=setInterval(()=>{if(current+1>=count()||!dialog.open)return stop();draw(current+1)},1750)};
 svg.onclick=e=>{
 stop();if(pts.size>=26)return;
 const key=[...'ABCDEFGHIJKLMNOPQRSTUVWXYZ'].find(k=>!pts.has(k)),rect=svg.getBoundingClientRect();
 const p=svg.createSVGPoint();p.x=e.clientX;p.y=e.clientY;
 const v=p.matrixTransform(svg.getScreenCTM().inverse());
 const point=!src&&raw.size<2&&!pts.size?[v.x,280*(e.clientY-rect.top)/rect.height]:[v.x,v.y];
 if(!src&&raw.size>=2&&!manual.length){raw.clear();}pts.set(key,point);manual.push(key);
 if(manual.length>1)lines.push([manual.at(-2),key]);
 draw(count()-1);
 };
 undo.onclick=()=>{if(manual.length>1)lines.pop();pts.delete(manual.pop());draw(current)};
 const sync=e=>{stop();const {index,text}=e.detail;const j=lines.findIndex(([a,b])=>text.includes(a+b)||text.includes(b+a));draw(j>=0?j:index,text)};
 dialog.addEventListener('sp-sentence',sync);
 function clear(){stop();dialog.removeEventListener('sp-sentence',sync);block.querySelector('iframe')?.remove()}
 dialog.addEventListener('close',clear,{once:true});
 close.onclick=()=>{clear();block.remove();mount(dialog,body,copy)};
 ggb.onclick=()=>{
 if(!confirm('打开 GeoGebra 官网，发送当前图形的坐标和线段，不传原图和题干。继续吗？'))return;
 const commands=[...pts].map(([k,[x,y]])=>{
 const [a,b]=raw.has(k)&&!src?raw.get(k):[(x-240)/45,(140-y)/45];
 return k+'=('+Number(a.toFixed(6))+','+Number(b.toFixed(6))+')';
 }).concat(lines.map(([a,b])=>'Segment('+a+','+b+')'));
 const url='https://www.geogebra.org/calculator?command='+encodeURIComponent(commands.join(';'));
 window.open(url,'_blank','noopener,noreferrer');
 };
 draw(0);
 };
}
