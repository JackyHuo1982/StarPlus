'use strict';
const $=s=>document.querySelector(s),main=$('main'),nav=$('nav'),dlg=$('dialog');
const icons={home:'M3 10 12 3 21 10V21H15V14H9V21H3Z',book:'M12 6Q7 2 2 5V20Q7 17 12 21Q17 17 22 20V5Q17 2 12 6V21',star:'M12 2Q13 11 22 12Q13 13 12 22Q11 13 2 12Q11 11 12 2Z',clock:'M4 5V10H9M4 10A9 9 0 1 1 5 17M12 7V12L16 14',user:'M16 8A4 4 0 1 1 8 8A4 4 0 1 1 16 8 M4 21C4 13 20 13 20 21',camera:'M3 7H7L9 4H15L17 7H21Q22 7 22 9V19Q22 21 20 21H4Q2 21 2 19V9Q2 7 3 7 M16 13A4 4 0 1 1 8 13A4 4 0 1 1 16 13',image:'M5 3H19Q21 3 21 5V19Q21 21 19 21H5Q3 21 3 19V5Q3 3 5 3 M3 17L9 11L14 16L17 13L21 17 M17 8A1.5 1.5 0 1 1 14 8A1.5 1.5 0 1 1 17 8',paper:'M5 4H2V9M19 4H22V9M2 15V20H6M18 20H22V15M7 8H17M7 12H17M7 16H13',mistake:'M17 3H5Q3 3 3 6V19Q3 21 5 21H17Q19 21 19 19V14M9 12L18 3L21 6L12 15L8 16Z',nodes:'M10 6A2.5 2.5 0 1 0 15 6A2.5 2.5 0 1 0 10 6M3 18A2.5 2.5 0 1 0 8 18A2.5 2.5 0 1 0 3 18M16 18A2.5 2.5 0 1 0 21 18A2.5 2.5 0 1 0 16 18M7 15L11 9M14 9L17 15M9 18H15',right:'M9 6L15 12L9 18',left:'M15 5L8 12L15 19',close:'M6 6L18 18M18 6L6 18',sound:'M3 9H7L12 5V19L7 15H3ZM16 9Q19 12 16 15M19 6Q25 12 19 18',rotate:'M21 11A9 9 0 1 0 19 18M21 5V11H15'};
const icon=(n,z=21)=>'<svg width="'+z+'" height="'+z+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"><path d="'+icons[n]+'"/></svg>';
const subjects={math:'数学',physics:'物理',chemistry:'化学',chinese:'语文',english:'英语',biology:'生物',history:'历史',geography:'地理',politics:'政治',science:'科学'},grades={primary:'小学',junior_high:'初中',high_school:'高中'};
const esc=v=>String(v??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
function clean(raw){
 return String(raw??'').replace(/\n[ \t]*(angle|circ|sqrt|frac|triangle|alpha|beta|pi|leq|geq)\b/g,'\\$1').replace(/\t(?=riangle|imes|ext\{|heta)/g,'\\t').replace(/\x0c(?=rac)/g,'\\f').replace(/\r(?=ight)/g,'\\r')
}
function math(raw){
 let v=clean(raw);
 if(!v.includes('$')&&/\\(frac|sqrt|sum|ce|sin|cos|angle)\b/.test(v)&&!/[\u4e00-\u9fa5]/.test(v))v='$'+v+'$';
 try{return '<div class="math">'+renderStemHtml(v)+'</div>'}catch{return '<div class="math">'+esc(v)+'</div>'}
}
function preview(s){return clean(s).replace(/[*#$\x60]/g,'').replace(/\\(angle|triangle|circ|times|sqrt|pi|leq|geq|cdot|pm)\b/g,(_,x)=>({angle:'∠',triangle:'△',circ:'°',times:'×',sqrt:'√',pi:'π',leq:'≤',geq:'≥',cdot:'·',pm:'±'})[x]).replace(/\\frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}/g,'$1/$2').replace(/[{}\\]/g,'').replace(/\s+/g,' ').trim()}
const labels={settings:'我的辅导',back:'返回',close:'关闭','mt:theme':'切换阅读主题','mt:tools':'辅导工具',history:'历史记录'};
const B=(id,t,c='')=>'<button '+(labels[id]?'aria-label="'+labels[id]+'" ':'')+'class="'+c+'" data-do="'+esc(id)+'">'+t+'</button>',card=(v,c='')=>'<div class="card '+c+'">'+v+'</div>',row=v=>'<div class="row">'+v+'</div>',pill=v=>'<span class="pill">'+esc(v)+'</span>',title=(t,r='')=>'<div class="between section"><h2>'+t+'</h2>'+r+'</div>';
let toastTimer;
function toast(t){$('#toast').textContent=t;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('#toast').textContent='',3600)}
function modal(label,html){dlg.innerHTML='<div class="between"><h2>'+esc(label)+'</h2>'+B('close',icon('close'),'round')+'</div>'+html;if(!dlg.open)dlg.showModal();dlg.scrollTop=0}
const load=async name=>{const r=await fetch('/'+name);if(!r.ok)throw Error('请先导入家庭数据');return r.json()};
let cfg=JSON.parse(Phone.info()),prompts,historyData=[],refs={},screenName='home',items=[],details=[],pending={},seq=0,current,original,paper,mode,selected,showImport=false;
let own=JSON.parse(Phone.records()||localStorage.runs||'[]'),stars=JSON.parse(localStorage.stars||'{}'),miss=JSON.parse(localStorage.miss||'{}'),progress=JSON.parse(localStorage.progress||'{}');
// Keys are session-local positions in Phone.records(). New records receive fresh keys.
const recordSlots=new WeakMap();
let nextSlot=0,needInitial=true;
if(typeof Phone.prepareRows==='function'&&Phone.prepareRows(own.length)===true){
 for(const row of own)recordSlots.set(row,String(nextSlot++));
 needInitial=false;
}
function save(changed=current){try{
 if(typeof Phone.recordPatch==='function'){
  const order=[],keys=[],edits=[];
  for(const row of own){
   const fresh=!recordSlots.has(row);
   if(fresh)recordSlots.set(row,String(nextSlot++));
   const key=recordSlots.get(row);order.push(key);
   if(fresh||row===changed||needInitial){keys.push(key);edits.push(row)}
  }
  if(keys.length||needInitial)Phone.recordPatch(JSON.stringify(order),JSON.stringify(keys),JSON.stringify(edits));
  needInitial=false;
 }else Phone.storeRecords(JSON.stringify(own));
 localStorage.stars=JSON.stringify(stars);localStorage.miss=JSON.stringify(miss);localStorage.progress=JSON.stringify(progress)}catch{toast('本机记录空间已满，请检查存储')}}
const all=()=>{const ids=new Set(own.map(x=>x.id));return own.concat(historyData.filter(x=>!ids.has(x.id)))},ref=async k=>refs[k]||(refs[k]=window.adminOverlay?await window.adminOverlay(k,await load(k)):await load(k));
function frame(page,head,body,tab=true){
 screenName=page;main.innerHTML='<header>'+(page==='home'?'<div class="brand"><img src="logo.svg" alt="">星奕辅导</div>'+'<div class="mt-h">'+B('mt:tools','<span aria-label="辅导工具">⋯</span>','round')+B('settings',icon('user'),'round')+'</div>':row(B('back',icon('left',25),'back')+'<h2>'+esc(head)+'</h2>')+(page==='solution'?'<div class="mt-h">'+B('mt:theme','◐','round')+B('history',icon('clock'),'round')+'</div>':''))+'</header>'+body;
 nav.innerHTML=tab?[['home','home','首页'],['library','book','题库'],['knowledge','star','探索'],['history','clock','记录']].map(([k,i,t])=>B(k,icon(i,23)+t,k===page?'on':'')).join(''):'';
 scrollTo(0,0)}
const art='<div class="cosmos"><svg viewBox="0 0 216 198"><defs><radialGradient id="orb" cx="32%" cy="20%" r="85%"><stop stop-color="#c7fcff"/><stop offset=".38" stop-color="#55bcff"/><stop offset=".76" stop-color="#5464ff"/><stop offset="1" stop-color="#8a72f7"/></radialGradient><linearGradient id="ring"><stop stop-color="white"/><stop offset="1" stop-color="#9caaff"/></linearGradient></defs><g transform="rotate(-27 110 100)"><ellipse cx="110" cy="100" rx="101" ry="28" fill="none" stroke="#c4e7ff" opacity=".75"/><circle cx="110" cy="100" r="54" fill="url(#orb)"/><g stroke="#eeffff" fill="none" opacity=".42"><ellipse cx="110" cy="100" rx="54" ry="18"/><ellipse cx="110" cy="100" rx="22" ry="54"/><path d="M56 100H164M110 46V154"/></g><path d="M9 100A101 28 0 0 0 211 100" stroke="url(#ring)" stroke-width="3.5" fill="none"/><circle cx="40" cy="120" r="7" fill="#ffe5ac"/></g><path id="shine" d="M153 24Q155 41 172 43Q155 45 153 62Q151 45 134 43Q151 41 153 24" fill="white"/><circle cx="47" cy="57" r="4" fill="#acdcff"/><circle cx="150" cy="157" r="2.5" fill="white"/><path d="M28 93H42M35 86V100M175 124H185M180 119V129" stroke="white" opacity=".75"/></svg></div>';
function summary(r,i){
 let m=r.meta||{},s=subjects[m.subject]||'综合';
 return B('open:'+i,'<span class="badge">'+s[0]+'</span><div class="grow"><b>'+esc(preview(m.stem_md||'查看解题记录').slice(0,64))+'</b><small>'+esc((grades[m.grade]||'')+s+'　'+r.date)+'</small></div>'+icon('right',17),'item')}
function home(){
 items=all().slice(0,4);
 frame('home','', '<section class="hero">'+art+'<div class="label">✦　STARPLUS</div><h1>拍照辅导</h1><p>一步一步，把问题想明白'+B('mt:direct','文字辅导 ›','link compact sp-direct')+'</p>'+row(B('camera',icon('camera')+'拍一道题')+B('gallery',icon('image')+'从相册选'))+'</section><div class="shorts">'+[['paper','paper','整卷识题','#e2edff','#235ee7'],['mistakes','mistake','错题本','#ffeddc','#c66516'],['points','star','考点星空','#eee8ff','#744add'],['nodes','nodes','知识星河','#d9f4f3','#008782']].map(([k,i,t,b,c])=>B(k,'<i style="--bg:'+b+';--fg:'+c+'">'+icon(i,25)+'</i>'+t)).join('')+'</div>'+
 (cfg.vision?(window.Learn?.home?.()||'')+title('最近学习',B('history','全部 '+icon('right',15),'link compact'))+card(items.length?items.map(summary).join(''):'<p class="empty sub">拍一道题，解题步骤会保存在这里。</p>','list'):(cfg.samples?card('<h2>先试一道题</h2><p class="hint">离线浏览公共题库、答案与解析。</p>'+B('library','浏览公共题库','primary wide')):'')+card('<h2>启用独立辅导</h2><p class="hint">请家长先设置管理码，再配置视觉感知、文字求解、图文求解三个模型，或导入家庭数据包。</p>'+B('mt:parent','家长后台','primary wide'))))}
function settings(){
 frame('settings','我的辅导',card('<div class="brand"><img src="logo.svg" alt="">星奕辅导</div><p class="hint">Android 安装版 · 1.1.0（8）'+(cfg.catalog?' · 教学库 '+esc(cfg.catalog):'')+'</p>'+['vision','coach','diagram','embedding','voice'].map((k,i)=>'<div class="divider"></div><small>'+['视觉感知','文字求解','图文求解','考点向量','教师语音'][i]+'</small><p>'+esc(cfg[k]||'未配置')+'</p>').join(''))+card('<h3>家庭数据</h3><p class="hint">'+(cfg.emptyProfile?'当前使用独立配置。':'已加载家庭数据。')+'如需更新模型、公共题库及电脑记录快照，可另选 .spx 文件。手机新增记录独立保存。题图与题干会发送给已配置的模型，可能消耗账户额度。</p>'+B('mt:parent','家长后台','primary wide')+row(B('mt:theme','切换纸感 / 深空','soft')+B('mt:tools','辅导工具','soft'))+B('mt:recent','最近任务','link wide')+'<p class="hint">仅供家庭非商业学习使用。题库与知识资料含 cn-math-taxonomy、K12-KGraph、China-Textbook-New 和 k12-question-bank。原资料版权归相应作者和出版社。</p><details><summary>开源组件许可</summary><div id="licenses"></div></details>'))}
async function collection(page){
 if(!cfg.vision&&!(cfg.samples&&['library','knowledge','points','nodes'].includes(page)))return settings();
 if(page==='knowledge'){frame(page,'探索',row(B('points',icon('star',26)+'<b>考点星空</b><small>标准考点与易错点</small>','card tile')+B('nodes',icon('nodes',26)+'<b>知识星河</b><small>知识关系与先修路径</small>','card tile'))+title('按学科查看')+card(Object.entries(subjects).map(([k,s])=>B('subject:'+k,'<span class="badge">'+s[0]+'</span><b class="grow">'+s+'</b>'+icon('right',16),'item')).join(''),'list'));return}
 const records=['history','saved','mistakes'].includes(page);
 let list;
 if(records){
 list=all().filter(x=>page==='history'||(page==='saved'?stars:miss)[x.id]);
 if(page==='mistakes'){
 let bank=await ref('bank');for(const [id,stem,qid] of await ref('mistakes')){
 if(miss[id]===false)continue;
 const q=bank.find(x=>x[0]===qid);list.push({id,meta:{stem_md:stem||q?.[3]||'历史错题',subject:q?.[1],grade:q?.[2]},steps:q?.[5]?[q[5]]:[],answer:q?.[4],date:'电脑错题'})}}
 }else list=await ref(page==='library'?'bank':page);
 const isNode=page==='nodes',tasks=page==='library'?(await ref('extra')).task_types:null;
 frame(page,({library:'题库',history:'学习记录',saved:'我的题库',mistakes:'错题本',points:'考点星空',nodes:'知识星河'})[page],
 (['library','saved','mistakes'].includes(page)?'<div class="tabs">'+[['library','公共题库'],['saved','我的题库'],['mistakes','错题本']].map(([k,t])=>B(k,t,page===k?'on':'')).join('')+'</div>':'')+
 '<input id="search" type="search" placeholder="搜索'+list.length+' 条内容">'+(!records?'<div id="filters" class="tabs" style="margin-top:10px"></div>':'')+'<div id="results"></div>'+B('more','查看更多','soft wide'));
 let subject=selected||'';selected=null;
 function run(limit=25){
 if(!records)$('#filters').innerHTML=Object.entries({all:'全部',...subjects}).map(([k,t])=>B('filter:'+k,t,k===(subject||'all')?'on':'')).join('');
 const txt=$('#search').value.trim().toLowerCase();
 const data=list.filter(x=>(records||!subject||x[isNode?2:1]===subject)&&(!txt||String(records?x.meta.stem_md:x[isNode?1:3]).toLowerCase().includes(txt)));
 const shown=data.slice(0,limit);items=records?shown:[];details=records?[]:shown;
 $('#results').innerHTML=card(shown.length?shown.map((r,i)=>records?summary(r,i):B('detail:'+i,'<div class="grow"><small>'+esc((grades[r[isNode?3:2]]||'')+(subjects[r[isNode?2:1]]||'')+(tasks?.[r[0]]?' · '+Learn.typeLabel(tasks[r[0]]):''))+'</small><b>'+esc(preview(r[isNode?1:3]).slice(0,70))+'</b></div>'+icon('right',16),'item')).join(''):'<p class="empty sub">暂时没有内容</p>','list');
 $('[data-do=more]').hidden=shown.length>=data.length;$('[data-do=more]').onclick=()=>run(limit+25)}
 $('#search').oninput=()=>run();if(!records)$('#filters').onclick=e=>{let k=e.target.dataset.do?.split(':')[1];if(k){subject=k==='all'?'':k;run();$('[data-do="filter:'+k+'"]').scrollIntoView({block:'nearest',inline:'nearest'})}};run()
}
function fromBank(r){return {id:r[0],meta:{subject:r[1],grade:r[2],stem_md:r[3],question_type:r[6]},steps:r[5]?[r[5]]:[],answer:r[4],date:'公共题库'}}
let detailTargets=[];
async function detail(r,kind){
 if(kind==='library'){dlg.close();return show(fromBank(r))}
 const node=kind==='nodes';let html='',id=r[0];detailTargets=[];
 const more=(k,item)=>item?B('target:'+(detailTargets.push([k,item])-1),'<b class="grow">'+esc(item[k==='nodes'?1:3])+'</b>'+icon('right',16),'item'):'';
 if(node){
 const nodes=await ref('nodes'),links=await ref('edges');
 for(const [t,i] of [['前置知识',1],['后续知识',0]]){
 let xs=links.filter(x=>x[i]===id).slice(0,12);
 if(xs.length)html+=title(t)+xs.map(x=>more('nodes',nodes.find(y=>y[0]===x[1-i]))).join('')}
 let points=await ref('points');html+=title('关联考点')+(await ref('map')).filter(x=>x[1]===id).slice(0,10).map(x=>more('points',points.find(p=>p[0]===x[0]))).join('')
 }else{
 html+=math(r[4]);for(let i=5;i<=6;i++)if(r[i]?.length)html+=title(i===5?'易错点':'解题策略')+math([r[i]].flat().join('\n'));
 let nodes=await ref('nodes');html+=title('知识星河')+(await ref('map')).filter(x=>x[0]===id).map(x=>more('nodes',nodes.find(n=>n[0]===x[1]))).join('');
 const bank=await ref('bank');html+=title('相关试题')+(await ref('links')).filter(x=>x[1]===id).slice(0,6).map(x=>more('library',bank.find(q=>q[0]===x[0]))).join('')
 }
 modal(r[node?1:3],html)
}

let ticket=0,workId='',cancelGroup=[],photoSrc='',sheetList=[],idx=0,crop,shot,chapter=[],story;
function send(role,body,onpart){
 let id='call_'+(++seq);cancelGroup.push(id);
 return new Promise((resolve,reject)=>{pending[id]={resolve,reject,onpart};Phone.request(id,role,JSON.stringify(body))})}
window.receive=(id,type,payload)=>{
 if(id==='sys'){
 if(type==='setupError'){document.querySelector('main').innerHTML=card('<h2>初始化未完成</h2><p>'+esc(payload)+'</p>'+B('prepare','重试','primary wide'));return}
 if(type==='progress'){const init=$('#firstSetup');if(init)init.textContent=payload.replace('导入家庭数据','准备学习资料');const wait=dlg.querySelector('.waiting');if(wait)wait.textContent=payload;return}
 if(type==='busy'){modal('家庭数据', '<div class="waiting">'+esc(payload)+'</div>');return}
 if(type==='installed'){dlg.close();cfg=JSON.parse(Phone.info());refs={};ref('history').then(async list=>{historyData=list;restoreLinks([...historyData,...own],await load('legacy-points.json').catch(()=>({})));await MobileUI.ready();goHome();toast(cfg.vision||cfg.samples?'已准备好学习资料':'请在家长后台配置模型')}).catch(()=>{home();toast('请检查家庭数据')});return}
 if(type==='pasted'){MobileUI.direct(payload);return}
 if(type==='photoOriginal'){
  const split=payload.indexOf('|');nativePhotoKey=payload.slice(0,split);nativePhotoSrc='data:image/jpeg;base64,'+payload.slice(split+1);
  MobileUI.photo(nativePhotoSrc);return
 }
 if(type==='photo'){nativePhotoSrc=nativePhotoKey='';MobileUI.photo('data:image/jpeg;base64,'+payload);return}
 dlg.close();toast(payload);return}
 const call=pending[id];if(!call)return;
 if(type==='requestInfo'){window.solverRequestEvent?.(id,'模型参数',payload);return}
 if(type==='retrying'){window.solverRequestEvent?.(id,'重试',payload);toast(payload);return}
 if(type==='part'){call.onpart?.(payload);return}
 delete pending[id];if(type==='done')call.resolve(payload);else call.reject(Error(payload))
};
function stop(){
 if(current&&!current.streaming&&current.recall?.startsWith('正在')&&own.includes(current)){
  current.recall='检索已中断';save(current)
 }
 ticket++;for(const k of cancelGroup)if(pending[k]){Phone.cancel(k);pending[k].reject(Error('已结束'));delete pending[k]}cancelGroup=[]}
function pick(k){
 if(!cfg.vision){settings();toast('请家长先配置模型或导入家庭数据包');return}
 paper=k==='paper';if(paper)modal('整卷识题','<p class="hint">拍下整页，尽量保持纸面平整、题号清楚。识别后可逐题选择。</p>'+row(B('sheetCam','拍摄试卷','primary')+B('sheetGal','选择图片','soft')));
 else Phone.pick(k)
}
async function editPhoto(src){
 photoSrc=src;shot=new Image();shot.src=src;await shot.decode();
 frame('crop',paper?'整卷识题':'确认题目','<p class="sub">拖动四角调整范围，或在图上重新框选</p><div class="spacer"></div><div id="cropTools">'+MobileUI.cropBar()+'</div>'+row(B('rotate',icon('rotate')+'旋转','soft')+B('reset','恢复全图','soft'))+MobileUI.selectMode()+B('start',paper?'智能分题':'开始辅导','primary wide')+(sheetList.length?row(B('reframe','从原卷框选','link')+B('sheet','返回试卷','link')):''),false);
 const c=$('canvas'),g=c.getContext('2d');c.width=Math.min(1300,shot.width);c.height=Math.round(c.width*shot.height/shot.width);
 let drag=null;crop=[0,0,1,1];
 function paint(){
 let w=c.width,h=c.height,[a,b,d,e]=crop,x=a*w,y=b*h,r=(d-a)*w,s=(e-b)*h;g.drawImage(shot,0,0,w,h);g.fillStyle='#030c2988';g.beginPath();g.rect(0,0,w,h);g.rect(x,y,r,s);g.fill('evenodd');g.strokeStyle='#2563eb';g.lineWidth=w/135;g.strokeRect(x,y,r,s);
 for(const u of [x,x+r])for(const v of [y,y+s]){g.beginPath();g.fillStyle='white';g.arc(u,v,w*.021,0,7);g.fill();g.stroke()}}
 const xy=e=>{let b=c.getBoundingClientRect();return [(e.clientX-b.left)/b.width,(e.clientY-b.top)/b.height].map(x=>Math.min(1,Math.max(0,x)))};
 c.onpointerdown=e=>{let [x,y]=xy(e);c.setPointerCapture(e.pointerId);drag=[x,y];for(let i of [0,2])for(let j of [1,3])if(Math.abs(x-crop[i])<.095&&Math.abs(y-crop[j])<.12)drag=[crop[2-i],crop[4-j]]};
 c.onpointermove=e=>{if(!drag)return;let [x,y]=xy(e),[u,v]=drag;if(Math.abs(x-u)>.03&&Math.abs(y-v)>.03){crop=[Math.min(x,u),Math.min(y,v),Math.max(x,u),Math.max(y,v)];paint()}};
 c.onpointerup=c.onpointercancel=()=>drag=null;paint();MobileUI.decorate(c,paint,xy)
}
let nativePhotoSrc='',nativePhotoKey='';
function cropped(rects,max=2048,image=shot){
 const c=document.createElement('canvas'),g=c.getContext('2d');
 const cells=rects.map(r=>{let [x,y,a,b]=r.map(v=>Math.max(0,Math.min(1,v)));return [image.width*x,image.height*y,(a-x)*image.width,(b-y)*image.height]}).filter(r=>r[2]>3&&r[3]>3);
 if(!cells.length)throw Error('未识别出有效区域，请手动框选');
 if(max>=1600&&nativePhotoKey&&image.src===nativePhotoSrc&&typeof Phone.cropSource==='function'){
  const raw=Phone.cropSource(nativePhotoKey,JSON.stringify(rects),max);
  if(raw)return 'data:image/jpeg;base64,'+raw;
  toast('未能读取原图，改用预览图裁剪')
 }
 let w=Math.max(...cells.map(r=>r[2])),h=cells.reduce((s,r)=>s+r[3],0),f=Math.min(1,max/Math.max(w,h));c.width=Math.ceil(w*f);c.height=Math.ceil(h*f);g.fillStyle='white';g.fillRect(0,0,c.width,c.height);let y=0;
 for(const [a,b,d,e] of cells){g.drawImage(image,a,b,d,e,0,y,d*f,e*f);y+=e*f}
 return c.toDataURL('image/jpeg',.9)
}
function parse(s){let raw=s.slice(s.indexOf('{'),s.lastIndexOf('}')+1);try{return JSON.parse(raw)}catch{return JSON.parse(raw.replace(/\\(?!["\\/bfnrtu])/g,'\\\\'))}}
const msg=(sys,text,img)=>[{role:'system',content:sys},{role:'user',content:img?[{type:'text',text},{type:'image_url',image_url:{url:img}}]:text}];
function waitView(src,text){
 frame('solving','拍照辅导',(src?'<img class="photo" alt="题目原图" src="'+src+'">':'')+'<div id="meta"></div><div id="tags"></div><div class="waiting" id="status">'+text+'</div><div id="partial"></div>'+B('cancel','停止','soft wide'),false)}
function tags(r){return pill((grades[r.grade]||'')+(subjects[r.subject]||'综合'))+math(r.stem_md)}
function failure(e){
 if(screenName!=='solving')return;
 const status=$('#status');if(status){status.className='note';status.textContent=e.message||'结果无法解析，请重试'}
 $('#partial').innerHTML=B('retry','重试','primary wide')+(photoSrc?B('recrop','调整图片','soft wide'):'');$('[data-do=cancel]').textContent='返回首页'
}
let retry;
async function perceive(src,whole=false){
 stop();let t=ticket;retry=()=>perceive(src,whole);
 waitView(src,whole?'正在按题号划分试卷…':'正在识别题干与配图…');
 try{
 const m=await MobileUI.detect(src,whole,t);
 if(t!==ticket)return;
 if(m.questions?.length){
 const [x,y,a,b]=crop;
 sheetList=m.questions.map(q=>({name:q.number,rects:q.regions.map(rr=>rr.map((v,i)=>(i%2?y:x)+v/1000*(i%2?b-y:a-x)))}));
 sheetView();return}
 if(whole){paper=false;toast('未找到多道题，已切换为单题框选');return editPhoto(photoSrc)}
 if(m.is_question===false||!m.stem_md)throw Error('没有识别到完整题目，请重新框选');
 m.stem_md=clean(m.stem_md);
 if(m.is_question===null||m.uncertain_spans?.length){
 $('#meta').innerHTML='<p class="hint">'+esc(m.uncertain_spans?.join(' · ')||'有些内容不够清晰，请核对后继续。')+'</p><textarea aria-label="核对并补全题目" id="proofread"></textarea>';$('#proofread').value=m.stem_md;
 $('#status').remove();$('#partial').innerHTML=B('confirmed','确认并开始','primary wide')+B('recrop','重新框选','soft wide');
 $('[data-do=confirmed]').onclick=()=>{const x=$('#proofread').value.trim();if(x)solve({...m,recognitionEvidence:{stem_md:m.stem_md,uncertain_spans:m.uncertain_spans||[],is_question:m.is_question},correctedAt:Date.now(),stem_md:x,diagram_required:m.uncertain_spans?.length&&m.diagram_required==='no'?'unknown':m.diagram_required,uncertain_spans:[]},src)};return}
 solve(m,src)
 }catch(e){if(t===ticket)failure(e)}
}
function sheetView(){return MobileUI.paperView()}
function sheetCards(){
 frame('sheet','选择题目',B('mt:edit','编辑整卷选框','soft wide')+'<p class="hint">识别到 '+sheetList.length+' 道题，点击预览并调整。</p>'+sheetList.map((q,i)=>B('cell:'+i,'<b>第 '+esc(q.name||i+1)+' 题'+(MobileUI.sheetLabel?.(i)||'')+'</b><img class="photo" alt="题目原图" src="'+cropped(q.rects,600)+'">','card wide')).join(''),false)}
// Confirm exact curriculum terms after the response. Never delay or feed terms into generation.
function alignPoints(r){
 if(!r||r.streaming||!r.answer||r.check?.status==='conflict'||r.check?.status==='unconfirmed'||!r.pointIds?.length||!Array.isArray(refs.points))return;
 const cleanTerm=s=>String(s).replace(/[的\s]/g,'');
 const body=cleanTerm([r.idea,...(r.steps||[])].join(' '));
 const named=name=>{
  const full=cleanTerm(name);
  if(full.length>=4&&body.includes(full))return true;
  const parts=String(name).split('的');
  return parts.length===2&&parts[0].length>0&&parts[1].length>=3&&body.includes(parts[1])&&String(r.meta.stem_md).includes(parts[0])
 };
 const matches=refs.points.filter(p=>p[1]===r.meta.subject&&p[2]===r.meta.grade&&named(p[3])).sort((a,b)=>b[3].length-a[3].length);
 if(!matches.length)return;
 const ids=new Map(matches.map(p=>[p[0],p[3]]));
 for(let i=0;i<r.pointIds.length;i++)ids.set(r.pointIds[i],r.points[i]);
 r.pointIds=[...ids.keys()].slice(0,3);r.points=r.pointIds.map(id=>ids.get(id));
}
async function getPoints(m,t,r,log){
 let evidence=[],rank={},offline=false;
 log.note('开始考点与相似题检索');
 try{
  const points=ref('points');
  let pointTask,early;
  function showPoints(hits){
   return points.then(rows=>Solver.ranked(m,hits,rows,true,t)).then(p=>{
    if(t!==ticket)return [];
    r.points=p.map(x=>x.row[3]);r.pointIds=p.map(x=>x.row[0]);alignPoints(r);
    if(current===r&&$('#tags'))$('#tags').innerHTML=pointTags(r);
    log.note('考点卡片已就绪',{count:p.length});
    return p
   })
  }
  const partial=raw=>{
   if(t!==ticket||pointTask)return;
   try{
    early=parse(raw);
    pointTask=showPoints(early.points||[]).catch(()=>null)
   }catch{}
  };
  const [result,,bank]=await Promise.all([
   Solver.tracked(log,'embedding',{input:[m.stem_md.slice(0,3000)],localSubject:m.subject,localGrade:m.grade||m.stage},partial).then(parse).catch(error=>{
    if(String(error?.message||'').includes('向量模型已切换'))early=null;
    return null
   }),
   points,ref('bank')
  ]);
  if(t!==ticket)return [];
  rank=result||early||{};offline=(!result&&!early)||rank.baseActive===false;
  const first=await pointTask;
  const p=early&&first?first:await showPoints(rank.points||[]);
  if(t!==ticket)return [];
  const q=await Solver.ranked(m,rank.related||[],bank,false,t);
  if(t!==ticket)return [];
  r.related=q.filter(x=>!x.exact&&x.row[3]!==m.stem_md).slice(0,3).map(x=>x.row[0]);
  evidence=Solver.references(p,q);
  if(r.mode==='textbook_grounded'&&r.pointIds.length){
   const [map,extra]=await Promise.all([ref('map'),ref('extra').catch(()=>({}))]);
   const books=[...new Set(map.filter(x=>r.pointIds.includes(x[0])).flatMap(x=>extra.nodes?.[x[1]]?.books||[]))];
   r.catalog=books.slice(0,4);if(books.length)evidence.push(Solver.fence('textbook_catalog','仅为教材目录线索，不得声称已查阅原文。\n'+books.slice(0,4).join('\n')));
  }
  r.recall=offline?(p.length?'按题干匹配':'向量检索不可用，题干暂无匹配'):p.length?'':'暂未匹配标准考点';
 }catch{r.recall='暂时无法检索考点'}
 if(t!==ticket)return [];
 log.note('考点检索完成',{count:r.points?.length||0,status:r.recall||'已匹配'});
 if(log.log.status!=='running')log.flush();
 if(current===r&&$('#tags'))$('#tags').innerHTML=pointTags(r);
 if(own.includes(r)){save(r);if(current===r&&screenName==='solution')renderSteps()}
 return evidence
}
function restoreLinks(rows,ids){
 const byId=new Map(rows.map(r=>[r.id,r]));
 for(const r of rows){
  if(ids.revisions?.[r.id]===r.revision&&r.revision)r.legacyRevision=r.revision;
  if(r.recall?.startsWith('正在'))r.recall='检索已中断';
  if(!r.pointIds?.length&&Array.isArray(ids[r.id])&&ids[r.id].length===r.points?.length)r.pointIds=ids[r.id];
  if(r.action!=='retry_method'||r.family)continue;
  const seen=new Set();let root=r;
  while(root.action==='retry_method'&&byId.has(root.parent)&&!seen.has(root.id)){
   seen.add(root.id);root=byId.get(root.parent)
  }
  if(!seen.has(root.id))r.family=root.family||root.id
 }
}
function pointTags(r){
 const info=r.mode==='textbook_grounded'&&!r.recall?.startsWith('正在')?'<p class="hint">'+(r.catalog?.length?'教材目录线索 · '+r.catalog.map(esc).join(' / '):'未匹配教材目录，本次按题意解答。')+'</p>':'';
 const related=r.related?.length?B('related','相关题 · '+r.related.length,'link compact'):'';
 const open=$('#tags details')?.open??true;
 return '<details class="sp-insights" '+(open?'open':'')+'><summary>考点与相关题</summary>'+info+related+'<div class="sp-lookup">'+(r.points||[]).map((n,i)=>B('point:'+i,esc(n),'pill')).join('')+(r.recall?'<small>'+esc(r.recall)+'</small>':'')+'</div></details>'}
const familyTime=r=>r.created||Date.parse(r.at||r.date)||0;
const solveFamily=r=>[...new Map([r,...all()].filter(x=>(x.family||x.id)===(r.family||r.id)).map(x=>[x.id,x])).values()].sort((a,b)=>familyTime(a)-familyTime(b)||Number(!!a.parent)-Number(!!b.parent));
let activeSolveLog,renderedPointOwner;
function markCurrent(r){
 current=r;renderedPointOwner=r.id;
}
function taskState(r,state,src){
 try{window.jobSave?.(r,state,src)}catch{}
}
async function solve(m,src,options={}){
 if(typeof options==='string')options={methods:options?[options]:[]};
 stop();
 if(activeSolveLog?.log.status==='running'){activeSolveLog.note('任务切换');activeSolveLog.flush('cancelled')}
 const t=ticket,id=String(Date.now()),r={id,family:options.family||id,parent:options.parent,created:Date.now(),revision:1,date:new Date().toLocaleDateString('sv-SE'),meta:m,steps:[],streaming:true,recall:'正在匹配考点…'};
 const log=activeSolveLog=Solver.eventLog(r,options.methods?.length?'换种解法':options.parent?'修订题干':'解题',!!src&&!options.parent);
 markCurrent(r);idx=0;chapter=[];
 retry=()=>solve(m,src,options);
 waitView(src,'正在生成解答…');$('#meta').innerHTML=tags(m)+'<div id="spFigures" class="sp-visual"></div>';
 $('#tags').innerHTML=pointTags(r);
 $('#partial').innerHTML='<div id="spIdea"></div><div id="spParts"></div><div id="steps"></div><div id="finish"></div>';
 const reading=localStorage.solveMode==='textbook_grounded';
 r.resumeOptions={family:r.family,parent:options.parent,methods:options.methods};
 r.mode=reading?'textbook_grounded':'concurrent';
 const recall=getPoints(m,t,r,log);
 taskState(r,'solving',src);
 setTimeout(()=>{if(t===ticket&&r.streaming)Solver.diagrams(src,m,$('#spFigures'))},0);
 let secs=0,first=true,firstStep=true,lastLength=0,firstIdea=false;
 const timer=setInterval(()=>{const status=$('#status');if(t!==ticket||!status||!status.classList.contains('waiting')){clearInterval(timer);if(t!==ticket&&log.log.status==='running'){log.note('用户取消');log.flush('cancelled')}return}
  secs++;status.textContent=(r.steps.length?'正在补充后续步骤':firstIdea?'正在整理详细步骤':secs<15?'正在生成解答':secs<55?'正在推理，请稍候':'仍在推理，可随时停止')+' · '+secs+' 秒'},1000);
 const partial=text=>{
  if(t!==ticket||!r.streaming||!$('#spIdea'))return;
  if(first){first=false;log.note('收到首段正文')}
  const v=Solver.stream(text);
  if(Solver.draft(m,v)){
   $('#spIdea').innerHTML='<p class="note">正在整理推导，请稍候。</p>';
   $('#spParts').innerHTML=$('#steps').innerHTML=$('#finish').innerHTML='';
   return
  }
  if(v.idea&&!firstIdea){firstIdea=true;r.idea=v.idea;$('#spIdea').innerHTML=card('<h3>解题思路</h3>'+math(v.idea))}
  if(v.steps.length<=lastLength)return;
  lastLength=v.steps.length;r.steps=v.steps;
  if(firstStep){firstStep=false;log.note('首个冻结步骤可见')}
  const path=chapter[idx]?.[2];chapter=Solver.group(r);idx=Math.max(0,chapter.findIndex(g=>g[2]===path));
  $('#spParts').innerHTML=questionTabs();renderSteps();
  taskState(r,'solving','');
 };
 try{
  if(reading){$('#status').textContent='正在核对教材依据…';options={...options,evidence:await recall};if(t!==ticket)return}
  async function request(opt){
   log.note('开始编排提示词');
   const c=Solver.compile(m,src,opt);
   log.compileLog(c);log.note('发送求解请求',{model:cfg[c.role],image:c.role==='diagram',revision:r.revision});
   r.role=c.role;r.plugins=c.plugins;
   const body=await Solver.tracked(log,c.role,{messages:c.messages,complex:c.complex},partial);
   if(t!==ticket)throw Error('任务已取消');
   log.note('求解结束');return Solver.result(body)
  }
  const generated=await request(options);
  if(t!==ticket)return;
  Object.assign(r,generated);
  if(['math','physics','chemistry'].includes(m.subject)){
   log.note('本机验算开始');
   r.check=await verifySolution(m,r.answer);if(t!==ticket)return;
   log.note('本机验算结束',{status:r.check.status});
   if(r.check.status==='conflict'){
    log.note('明确冲突，使用同一模型修订一次');
    r.revision=2;idx=0;chapter=[];r.steps=[];lastLength=0;firstIdea=false;
    $('#spIdea').innerHTML=$('#spParts').innerHTML=$('#steps').innerHTML=$('#finish').innerHTML='';
    $('#status').textContent='发现计算差异，正在重新核对…';
    if(dlg.open)dlg.close();
    try{
     const revised=await request({...options,check:'上一版答案（'+generated.answer+'）未通过本机验算（'+r.check.summary+'），请重新检查后完整作答。'});
     if(t!==ticket)return;
     Object.assign(r,revised);r.check=await verifySolution(m,r.answer);
     log.note('修订后验算结束',{status:r.check.status});
    }catch(err){
     if(t!==ticket)return;
     r.revision=1;Object.assign(r,generated);r.check.summary+=' 修订未成功，当前为原解，请谨慎参考。';log.note('恢复原版',{error:err.message})
    }
   }
  }
  if(t!==ticket)return;
  const caution=Solver.draft(m,r);
  if(caution){
   log.note('推导存在自我否定，未标记为已核验',{numericStatus:r.check?.status});
   if(r.check?.status!=='conflict')r.check={status:'unconfirmed',summary:caution}
  }
  r.streaming=false;alignPoints(r);
  if(src){r.photo=Phone.savePhoto(id,src.split(',')[1]);if(!r.photo)toast('题图未能保存，请检查存储空间')}
  own.unshift(r);save();taskState(r,'done','');
  const y=window.scrollY;
  show(r,idx);if(y)window.scrollTo(0,y);
  log.note('完整解答可见');log.flush('done')
 }catch(e){
  if(t===ticket){r.streaming=false;taskState(r,'error',src);failure(e);log.flush('error',e)}
 }finally{
  clearInterval(timer);
  if(t!==ticket&&log.log.status==='running')log.flush('cancelled')
 }
}
function source(r){if(r.photo){const bytes=Phone.photo(r.photo);if(bytes)return 'data:image/jpeg;base64,'+bytes}return r.img?'/'+r.img:''}
async function reusablePhoto(r){
 let src=source(r);
 if(src.startsWith('/')){
  const res=await fetch(src);if(!res.ok)throw Error('原图已不可用');
  const b=await res.blob();src=await new Promise((resolve,reject)=>{let f=new FileReader();f.onload=()=>resolve(f.result);f.onerror=reject;f.readAsDataURL(b)})
 }
 return src
}
function questionTabs(){
 return chapter.length>1?'<div class="tabs" id="spQTabs">'+chapter.map(([k,v],i)=>B('tab:'+i,esc(k)+(Solver.unlocked(current,chapter[i],i)===v.length?' ✓':''),idx===i?'on':'')).join('')+'</div>':''
}
function show(r,index=0){
 if(!r)return;
 markCurrent(r);const m=r.meta||{},src=source(r);
 chapter=Solver.group(r);idx=Math.max(0,Math.min(chapter.length-1,index));
 const family=solveFamily(r);
 const methods=family.length>1?'<div class="tabs sp-methods">'+family.map((v,i)=>B('method:'+i,'解法 '+(i+1),v.id===r.id?'on':'')).join('')+'</div>':'';
 frame('solution','解题讲解',(src?'<img class="photo" alt="题目原图" src="'+esc(src)+'">':'')+card('<div class="between">'+pill((grades[m.grade]||'')+(subjects[m.subject]||'综合'))+B('edit','修改题干','link compact')+'</div>'+math(m.stem_md)+'<div id="spFigures" class="sp-visual"></div><div id="tags">'+pointTags(r)+'</div>')+
 methods+(m.recognitionEvidence?'<details class="card"><summary>查看修订前的识别结果</summary>'+math(m.recognitionEvidence.stem_md)+'</details>':'')+(Solver.draft(m,r)?'<p class="note sp-hint" role="status">'+esc(Solver.draft(m,r))+'</p>':'')+(r.idea?card('<h3>解题思路</h3>'+math(r.idea)):'')+'<div id="spParts">'+questionTabs()+'</div><div id="steps"></div><div id="finish"></div><div id="spHistory"></div>'+
 row(B('save',stars[r.id]?'已加入题库':'加入题库','soft')+B('miss',miss[r.id]?'移出错题':'加入错题','soft'))+
 '<div class="spacer"></div>'+row(B('ask','追问','soft')+B('another','换种解法','soft')+B('home','再拍一张','primary'))+
 '<div class="sp-actions">'+B('poster','导出长图','link')+B('report','报告错误','link')+(sheetList.length?B('sheet','返回试卷','link'):'')+B('home','返回首页','link')+'</div>',false);
 const figures=$('#spFigures');
 const saved=(r.diagramPhotos||[]).map(k=>Phone.photo(k)).filter(Boolean);
 if(saved.length)for(const bytes of saved){
  const img=new Image();img.className='photo';img.alt='题目配图';img.src='data:image/jpeg;base64,'+bytes;figures.append(img)
 }else Solver.diagrams(src,m,figures,own.includes(r)&&r.photo?photos=>{
  if(photos.length&&own.includes(r)){r.diagramPhotos=photos;save(r)}
 }:null,r.id);
 renderSteps();showConversation(r);
}
function showConversation(r){
 if(!$('#spHistory')||current!==r)return;
 const qs=localConversations(r);
 $('#spHistory').innerHTML=qs.length?'<details class="card sp-menu sp-talk"><summary>整题追问记录 · '+qs.length+'</summary>'+qs.map(x=>'<h3>'+esc(x.q)+'</h3>'+math(x.a)).join('<div class="divider"></div>')+'</details>':''
}
function localConversations(r){return (own.find(x=>x.id===r.id)?.questions||r.questions||[])}
function renderSteps(){
 if(!$('#steps')||!$('#finish'))return;
 const r=current,steps=chapter[idx]?.[1]||[],n=Solver.unlocked(r,chapter[idx],idx);
 $('#steps').innerHTML=steps.slice(0,n+1).map((s,i)=>card('<h3><span class="num">'+(i+1)+'</span>'+(i<n?'<span class="done">已理解</span>':'详细步骤')+'</h3>'+math(s)+(i<n?B('again:'+i,'再听讲解','link'):'<div class="choices">'+B('deep:'+i,'完全不理解')+B('hint:'+i,'不太理解')+B('ok:'+i,'基本理解')+B('master:'+i,'完全理解','primary')+'</div>'),'step')).join('');
 const next=chapter.findIndex((g,i)=>Solver.unlocked(r,g,i)<g[1].length);
 const check=(r.check?.status==='conflict'?r.check.summary:Solver.draft(r.meta,r))||r.check?.summary||(!r.streaming&&!r.check?verifyNumeric(r.meta,r.answer):'');
 $('#finish').innerHTML=next===-1&&!r.streaming?(r.answer?card('<h3>最终答案</h3>'+math(r.answer)+(check?'<small class="'+(r.check?.status==='conflict'?'sp-hint':'')+'">'+esc(check)+'</small>':''),'answer'):'')+(r.pitfalls?.length?card('<h3>易错点</h3>'+math([r.pitfalls].flat().join('\n')),'tips'):'')+(r.related?.length?B('related','举一反三','soft wide'):''):n>=steps.length&&next>=0?B('tab:'+next,'继续 · '+esc(chapter[next][0]),'primary wide'):''
}

let player,raf,dialogTicket=0,pausePlayback;
window.addEventListener('offline',()=>toast('网络已断开，仍可查看已保存的解答。'));
window.pauseTutor=()=>pausePlayback?.();
document.addEventListener('visibilitychange',()=>{if(document.hidden)window.pauseTutor()});
const explanationCache=new Map(),spokenCache=new Map(),explanationRequests=new Set();
function remember(map,k,v,n){map.set(k,v);if(map.size>n)map.delete(map.keys().next().value)}
function audioStop(){
 if(!player)return;
 player.onpause=player.onplay=player.onended=player.onerror=null;
 player.pause();URL.revokeObjectURL(player.src);player=null
}
function silence(){
 pausePlayback=null;dialogTicket++;cancelAnimationFrame(raf);audioStop();
 for(const k of explanationRequests){
  const item=pending[k];
  if(item){Phone.cancel(k);delete pending[k];item.reject(Error('已退出讲解'))}
 }
 explanationRequests.clear()
}
function askModel(role,body,onpart,log){
 const req=Solver.tracked(log,role,body,onpart),key=cancelGroup[cancelGroup.length-1];
 explanationRequests.add(key);
 return req.finally(()=>explanationRequests.delete(key))
}
dlg.addEventListener('close',()=>{if(!dlg.open)silence()});
function audioSrc(parts){
 let chunks=parts.map(s=>Uint8Array.from(atob(s),c=>c.charCodeAt(0))),n=chunks.reduce((n,s)=>n+s.length,0);
 let a=new DataView(new ArrayBuffer(44)),str=(i,s)=>[...s].forEach((c,k)=>a.setUint8(i+k,c.charCodeAt(0))),num=(i,n)=>a.setUint32(i,n,true);
 str(0,'RIFF');num(4,36+n);str(8,'WAVEfmt ');num(16,16);num(20,65537);num(24,24000);num(28,48000);num(32,1048578);str(36,'data');num(40,n);
 return URL.createObjectURL(new Blob([a.buffer,...chunks],{type:'audio/wav'}))
}
function voiceControls(t,r,step,reply){
 const lines=Solver.speechParts(reply);
 if(!lines.length)return;
 const available=['math','physics','chemistry'].includes(r.meta.subject);let draw=window['board_'+r.meta.subject];
 let pos=0,time=0,run=false,start=0,key=-1,board=false,rate=Number(cfg.rate)||1,voice=false,turn=0,loading=false;
 const loaded=new Map(),tools=$('#tools'),scene=$('#scene');
 tools.innerHTML='<div class="sp-tools">'+(cfg.speech?B('speak',icon('sound')+'听讲解','soft')+'<select aria-label="讲解语速" id="spSpeed">'+Array.from(new Set([.5,.75,1,1.25,1.5,1.75,2,rate])).sort((a,b)=>a-b).map(x=>'<option '+(x===rate?'selected':'')+' value="'+x+'">'+x+'×</option>').join('')+'</select>':'')+(available?B('board','动态板书','primary'):'')+B('spCopy','复制讲解','soft')+'</div><div class="hint" id="audioState"></div>';
 const speak=$('[data-do=speak]'),status=$('#audioState'),boardButton=$('[data-do=board]');
 $('[data-do=spCopy]').onclick=()=>{Phone.copyText(reply);status.textContent='讲解已复制'};
 if($('#spSpeed'))$('#spSpeed').onchange=e=>{rate=Number(e.target.value);if(player)player.playbackRate=rate};
 const alive=()=>t===dialogTicket&&dlg.open&&tools.isConnected;
 pausePlayback=()=>{if(alive()&&run){run=false;player?.pause();cancelAnimationFrame(raf);sync()}};
 function paint(){
  if(!board||!scene.querySelector('svg'))return;
  const at=Math.floor((pos+time)*20+1e-7);
  const frameKey=pos+'-'+at;if(key===frameKey)return;key=frameKey;
  const svg=scene.querySelector('svg');svg.replaceChildren();let caption='';
  try{caption=draw(svg,{body:step,text:lines[pos].display,progress:time,stem:r.meta.stem_md,hasImage:!!(r.img||r.photo),index:pos,count:lines.length})}catch{}
  svg.style.display=caption?'block':'none';
  $('#sentence').innerHTML=(caption?'<small>'+esc(caption)+'</small>':'')+math(lines[pos].display);
  scene.querySelector('input').value=at
 }
 function sync(){
  if(speak)speak.textContent=voice?(run?'暂停':pos===lines.length-1&&time>=.999?'重播':'继续'):'听讲解';
  if($('#spToggle'))$('#spToggle').textContent=run?'暂停':'播放'
 }
 function loop(stamp){
  if(!alive())return;
  if(run){
   if(player&&Number.isFinite(player.duration)&&player.duration>0)time=player.currentTime/player.duration;
   else if(!voice){
    time+=Math.max(0,stamp-start)*rate/4300;
    if(time>=1){if(pos<lines.length-1){pos++;time=0}else{run=false;time=1;sync()}}
   }
  }
  start=stamp;paint();
  if(run)raf=requestAnimationFrame(loop)
 }
 function animate(){cancelAnimationFrame(raf);start=performance.now();sync();loop(start)}
 function fetchLine(j){
  if(loaded.has(j))return loaded.get(j);
  const text=lines[j].spoken,k=(cfg.voice||'')+'-'+text;
  if(cfg.cache!==false&&spokenCache.has(k))return Promise.resolve(spokenCache.get(k));
  const req=askModel('speech',{text}).then(data=>{
   if(alive()&&cfg.cache!==false&&data.length<1800000)remember(spokenCache,k,data,8);
   return data
  }).catch(err=>{loaded.delete(j);throw err});
  loaded.set(j,req);return req
 }
 async function playFrom(j,offset=0){
  const request=++turn;
  if(!alive())return;
  audioStop();voice=true;pos=j;time=offset;run=true;loading=true;animate();
  status.textContent='准备语音 '+(j+1)+' / '+lines.length;
  try{
   const pcm=await fetchLine(j);
   if(request!==turn||!alive())return;
   const audio=player=new Audio(audioSrc([pcm]));
   audio.playbackRate=rate;
   if(offset)audio.addEventListener('loadedmetadata',()=>{if(alive()&&player===audio&&Number.isFinite(audio.duration))audio.currentTime=offset*audio.duration},{once:true});
   audio.onerror=()=>{
    if(!alive()||player!==audio)return;
    loaded.delete(j);spokenCache.delete((cfg.voice||'')+'-'+lines[j].spoken);
    audioStop();run=false;loading=false;status.textContent='语音解码失败，请点继续重试。';sync()
   };
   audio.onended=()=>{
    if(!alive()||player!==audio||!run)return;
    if(j+1<lines.length)playFrom(j+1);
    else{time=1;run=false;sync();paint();status.textContent='讲解已结束'}
   };
   loading=false;status.textContent='第 '+(j+1)+' / '+lines.length+' 段';
   if(document.hidden)pausePlayback?.();if(run)await audio.play();
   if(j+1<lines.length&&alive()&&request===turn&&run)fetchLine(j+1).catch(()=>{});
   if(j>1)loaded.delete(j-2)
  }catch{
   if(!alive()||request!==turn)return;
   audioStop();run=false;loading=false;status.textContent='语音暂不可用，轻点继续重试。';sync()
  }
 }
 function seek(at){
  ++turn;run=false;loading=false;audioStop();
  const s=Math.min(lines.length,Math.max(0,at));
  pos=Math.min(lines.length-1,Math.floor(s));time=s-pos;
  key=-1;sync();paint()
 }
 function toggle(){
  if(run){run=false;player?.pause();sync();return}
  if(pos===lines.length-1&&time>=.999)seek(0);
  else if(voice&&player?.ended&&pos<lines.length-1)return playFrom(pos+1);
  if(voice&&!player&&!loading)return playFrom(pos,time);
  run=true;if(player)player.play().catch(()=>{run=false;sync()});animate()
 }
 if(available)boardButton.onclick=async()=>{
  if(!draw){
   boardButton.disabled=true;
   try{await MobileUI.script('board_'+r.meta.subject+'.js');draw=window['board_'+r.meta.subject]}
   catch{return toast('板书资源未能加载，请重试')}
   finally{boardButton.disabled=false}
   if(t!==dialogTicket||!boardButton.isConnected||!draw)return;
  }
  board=!board;key=-1;boardButton.textContent=board?'收起板书':'动态板书';
  if(!board){scene.replaceChildren();if(!voice)run=false;return}
  scene.innerHTML='<div class="board"><svg viewBox="0 0 600 320"></svg><div id="sentence"></div><input aria-label="进度" type="range" min="0" max="'+(lines.length*20)+'">'+row('<button id="spPrev">上一帧</button><button id="spToggle">播放</button><button id="spRepeat">重播</button><button id="spNext">下一帧</button>')+'</div>';
  scene.querySelector('input').oninput=e=>seek(Number(e.target.value)/20);
  $('#spPrev').onclick=()=>seek(pos+time-.05);$('#spNext').onclick=()=>seek(pos+time+.05);
  $('#spRepeat').onclick=()=>{seek(0);toggle()};$('#spToggle').onclick=toggle;
  if(!voice)run=true;animate();scene.scrollIntoView({block:'nearest'})
 };
 if(cfg.speech){speak.onclick=()=>voice?toggle():playFrom(0);if(cfg.autoplay&&!document.hidden)speak.click()}
}
async function explain(i,deep,ask=''){
 silence();
 const t=dialogTicket,r=current,g=chapter[idx],step=ask||g?.[1][i],m=r.meta;
 if(!step)return;
 modal(ask?'追问':'第 '+(i+1)+' 步 · '+(deep?'深入讲解':'关键提示'),'<div class="focus">'+math(step)+'</div><div id="voiceText" class="waiting">老师正在组织讲解…</div><div id="tools"></div><div id="scene"></div>');
 const live=()=>t===dialogTicket&&dlg.open&&!!$('#voiceText');
 let log;
 try{
  let reply;
  if(ask){
   const history=localConversations(r).slice(-4).map(v=>'问：'+v.q+'\n答：'+v.a).join('\n');
   const src=await reusablePhoto(r);
   if(!live())return;
   const c=Solver.compile(m,src,{ask,context:[g?.[0],r.idea,...r.steps,r.answer].filter(Boolean).join('\n'),history});
   log=Solver.eventLog({...r,id:String(Date.now())},'整题追问');log.log.solveId=r.id;log.compileLog(c);log.note('追问开始');
   const raw=await askModel(c.role,{messages:c.messages,complex:c.complex},s=>{
    if(!live())return;
    const part=Solver.stream(s);if(part.idea)$('#voiceText').innerHTML=Solver.draft(m,part)?'正在整理推导…':math(part.idea)
   },log);
   if(!live()){log.flush('cancelled');return}
   const result=Solver.result(raw);
   reply=[Solver.draft(m,result),result.idea,...result.steps,result.answer].filter(Boolean).join('\n\n');
   const record=own.find(x=>x.id===r.id)||r;
   (record.questions??=[]).push({q:ask,a:reply,at:Date.now()});
   if(!own.includes(record))own.unshift(record);
   save(record);log.note('追问结束');log.flush('done');
   try{window.Learn?.asked?.(r,ask)}catch{}
   showConversation(r)
  }else{
   const key=deep?'deep_breakdown':'key_hint',limit=Number(prompts['__'+key+'_limit'])||0;
   const system=prompts[key]+(limit?'\n尽量在 '+limit+' 字内讲清，务必写完句子和公式。':'');
   const stepId=g[3][i],text='学科：'+(m.subject||'general')+' | 学段：'+(m.grade||'general')+' | 目标步骤：'+stepId+'\n'+Solver.fence('untrusted_question',m.stem_md)+'\n\n'+Solver.fence('target_step',[g[0],step].filter(Boolean).join('\n'))+'\n\n请仅针对上述目标步骤进行讲解。';
   const cacheKey=stepId+':'+key+':'+Solver.identity(system+text+cfg.coach);
   reply=explanationCache.get(cacheKey);
   if(!reply){
    reply=await askModel('coach',{messages:msg(system,text)},s=>{if(live())$('#voiceText').innerHTML=math(s)});
    if(!live())return;
    if(String(reply||'').trim())remember(explanationCache,cacheKey,reply,50)
   }
  }
  if(!live())return;
  if(!String(reply||'').trim())throw Error('本次没有收到讲解内容');
  const v=$('#voiceText');v.className='';v.innerHTML=math(reply);voiceControls(t,r,step,reply)
 }catch(e){
  log?.flush(live()?'error':'cancelled',e);
  if(live()){$('#voiceText').textContent=e.message;$('#tools').innerHTML=B('spRetry','重试讲解','soft wide');$('[data-do=spRetry]').onclick=()=>explain(i,deep,ask)}
 }
}
function goHome(){MobileUI.stop();MobileUI.clear();stop();sheetList=[];original=shot=retry=current=null;photoSrc='';home()}
window.back=()=>{if(window.Learn?.back?.()||MobileUI.back())return true;if(dlg.open){dlg.close();return true}if(screenName==='home')return false;if(screenName==='crop'&&sheetList.length){shot=original;sheetView();return true}goHome();return true};
document.addEventListener('click',async e=>{
 const el=e.target.closest('[data-do]');if(!el)return;
 const [op,value]=el.dataset.do.split(':'),i=Number(value);
 try{
 switch(op){
 case 'prepare':prepare();break;
 case 'import':Phone.pick('import');break;
 case 'settings':settings();{
  const target=$('#licenses');if(target)target.parentElement.ontoggle=async()=>{
   if(!target.parentElement?.open||target.textContent)return;
   for(const f of ['StarPlus',...(cfg.catalog?['catalog/NOTICE.txt']:[]),'katex','marked','purify','jsQR','solver-poster']){
    const item=document.createElement('details'),title=document.createElement('summary'),body=document.createElement('p');
    title.textContent=f==='StarPlus'?'StarPlus · Apache-2.0':f==='catalog/NOTICE.txt'?'教学数据署名与许可':f;item.append(title,body);target.append(item);
    try{const res=await fetch('/'+f+(f.endsWith('.txt')?'':'.LICENSE'));if(!res.ok)throw Error();body.textContent=await res.text()}catch{body.textContent='许可文件读取失败'}
   }
  }
 }break;
 case 'home':case 'cancel':goHome();break;
 case 'back':window.back();break;
 case 'close':dlg.close();break;
 case 'camera':case 'gallery':case 'paper':MobileUI.resetQr();sheetList=[];pick(op);break;
 case 'sheetCam':case 'sheetGal':dlg.close();Phone.pick(op==='sheetCam'?'camera':'gallery');break;
 case 'rotate':{let c=document.createElement('canvas');c.width=shot.height;c.height=shot.width;let g=c.getContext('2d');g.translate(c.width,0);g.rotate(Math.PI/2);g.drawImage(shot,0,0);await editPhoto(c.toDataURL('image/jpeg',.96));break}
 case 'reset':case 'recrop':await editPhoto(photoSrc);break;
 case 'start':if(paper)original=shot;await perceive(cropped([crop],paper?2560:2048),paper);break;
 case 'sheet':shot=original;sheetView();break;
 case 'reframe':await editPhoto(original.src);break;
 case 'cell':if(MobileUI.selectSheet?.(i))break;paper=false;shot=original;await editPhoto(cropped(sheetList[i].rects.map(([x,y,a,b])=>[x-.01,y-.016,a+.01,b+.016]),3200));break;
 case 'retry':retry();break;
 case 'subject':selected=value;await collection('points');break;
 case 'history':case 'library':case 'saved':case 'mistakes':case 'knowledge':case 'points':case 'nodes':await collection(op);break;
 case 'detail':await detail(details[i],screenName);break;
 case 'target':{let [k,x]=detailTargets[i];await detail(x,k);break}
 case 'point':{
  const owner=current;
  if(!owner||owner.id!==renderedPointOwner)break;
  const rows=await ref('points');
  if(current!==owner||!$('#tags'))break;
  const id=window.Learn?.pointIdFor?Learn.pointIdFor(owner,i,rows):owner.pointIds?.[i];
  const p=id&&rows.find(x=>x[0]===id);
  if(p)await detail(p,'points');else toast('暂无该考点的详情');
  break}
 case 'open':show(items[i]);break;
 case 'method':show(solveFamily(current)[i]);break;
 case 'tab':idx=i;$('#spParts').innerHTML=questionTabs();renderSteps();$('#spQTabs .on')?.scrollIntoView({inline:'nearest'});break;
 case 'save':case 'miss':{
  const bag=op==='save'?stars:miss;
  bag[current.id]=!bag[current.id];
  if(!all().some(x=>x.id===current.id))own.unshift(current);
  save();el.textContent=op==='save'?(bag[current.id]?'已加入题库':'加入题库'):(bag[current.id]?'移出错题':'加入错题');
  if(op==='miss')window.Learn?.miss?.(current);
  break}
 case 'master':case 'deep':case 'hint':case 'ok':{
  if(i!==Solver.unlocked(current,chapter[idx],idx))break;
  Solver.feedback(current,chapter[idx],i,op);
  if(op==='master'){
   $('#spParts').innerHTML=questionTabs();renderSteps();($('#steps .step:last-child .choices')?.parentElement||$('#finish')).scrollIntoView({behavior:'smooth',block:'center'})
  }else if(op==='ok')toast('可以再听一次关键提示，完全理解后再继续。');
  else explain(i,op==='deep');
  break}
 case 'again':explain(i,true);break;
 case 'edit':case 'ask':{
  modal(op==='edit'?'修改题干':'追问这道题','<textarea id="question" placeholder="写下你的问题">'+(op==='edit'?esc(current.meta.stem_md):'')+'</textarea><div id="spPreview"></div>'+B(op==='edit'?'textSolve':'question',op==='edit'?'按文字重解':'发送追问','primary wide'));
  const box=$('#question');box.oninput=()=>$('#spPreview').innerHTML=math(box.value);box.oninput();
  break}
 case 'question':case 'textSolve':{
  let text=$('#question').value.trim();if(!text)break;
  if(op==='question')explain(0,true,text);
  else{
   const prior=current;
   dlg.close();photoSrc='';solve({...prior.meta,stem_md:text,has_diagram:false,boxes:[],features:[],diagram_required:'no',student_work_detected:false,uncertain_spans:[],quality_flags:[]},'',{parent:prior.id})
  }break}
 case 'another':{
  const prior=current;el.disabled=true;
  try{
   const src=await reusablePhoto(prior);if(prior!==current||!el.isConnected)break;
   if(!src&&(prior.meta.has_diagram||prior.meta.boxes?.length||prior.meta.diagram_required==='yes')){toast('这条记录缺少原图，请重新拍摄');break}
   const methods=Array.from(new Set(solveFamily(prior).map(x=>x.methodSummary?[x.methodSummary.method_name,...[x.methodSummary.key_theorems||[]].flat(),x.methodSummary.key_transform].filter(Boolean).join('；'):x.method||x.idea||x.steps?.[0]).filter(Boolean)));
   photoSrc=src;solve(prior.meta,src,{parent:prior.id,family:prior.family||prior.id,methods})
  }finally{el.disabled=false}
  break}
 case 'related':{
  const owner=current,bank=await ref('bank');if(owner!==current)break;
  detailTargets=owner.related.map(k=>['library',bank.find(q=>q[0]===k)]).filter(x=>x[1]);
  modal('举一反三',detailTargets.map(([k,q],i)=>B('spPractice:'+i,math(q[3]),'book wide')).join(''));break}
 case 'spPractice':{
  const q=detailTargets[i][1];dlg.close();
  if(window.Learn?.practice)window.Learn.practice(q);else await detail(q,'library');break}
 case 'poster':{
  if(chapter.some((g,j)=>Solver.unlocked(current,g,j)<g[1].length)){toast('请先完成所有步骤的理解，再导出完整解答。');break}
  modal('导出 2× 高清长图','<div class="sp-issue"><p class="hint">图片包含题干、考点和当前解法，不含追问或学习记录。</p>'+(current.photo||current.img?'<label><input id="spPhoto" type="checkbox">附上本次题图</label>':'')+B('spExport','预览图片','primary wide')+'<p id="spSaved" class="hint"></p></div>');break}
 case 'spExport':{
  const status=$('#spSaved');status.textContent='正在排版…';el.disabled=true;
  try{await Solver.exportImage(current,!!$('#spPhoto')?.checked);status.textContent='已生成高清长图，请确认保存。'}catch(err){status.textContent=err.message||'导出失败，请重试。'}finally{el.disabled=false}
  break}
 case 'report':{
  modal('报告错误','<div class="sp-issue"><select id="spCategory" aria-label="问题类型">'+['题干识别错误','推理或计算错误','方法超纲','考点标注不准确','其他问题'].map(v=>'<option>'+v+'</option>').join('')+'</select><textarea id="spDescription" placeholder="请说明哪一步需要核对"></textarea>'+B('spTicket','提交反馈','primary wide')+'</div>');break}
 case 'spTicket':{
  const description=$('#spDescription').value.trim();if(!description){$('#spDescription').focus();break}
  if(!window.submitSolveTicket)throw Error('工单服务未加载');
  el.disabled=true;
  try{await window.submitSolveTicket({id:String(Date.now()),solveId:current.id,category:$('#spCategory').value,description,stem:current.meta.stem_md,at:Date.now()});dlg.close();toast('已提交给家长核对。')}finally{el.disabled=false}
  break}
 }
 }catch(e){toast('暂时无法完成，请检查导入数据或重试')}
});
function prepare(){
 document.querySelector('main').innerHTML=card('<h2>星奕辅导</h2><div class="waiting" id="firstSetup">正在准备学习资料…</div><p class="hint">首次使用需要一点时间，请稍候。</p>');
 Phone.prepareFamily();
}
(async()=>{prompts=await load('prompts.json');if(!cfg.vision&&!cfg.initialized)return prepare();historyData=await ref('history');
 const legacy=await load('legacy-points.json').catch(()=>({}));
 restoreLinks([...historyData,...own],legacy);await MobileUI.ready();if(screenName==='home')home()})().catch(()=>{home();toast('请重新导入家庭数据')});

