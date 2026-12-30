'use strict';
const StudyStore={
 keys(){return [...new Set([...Object.keys(localStorage),...JSON.parse(Phone.stateKeys?.()||'[]')])]},
 getItem(k){if(k.startsWith('lr_')&&Phone.stateRead){let v=Phone.stateRead(k);if(v==='!')throw Error('本机学习档案需要恢复');if(v!=null)return v}return localStorage.getItem(k)},
 setItem(k,v){if(k.startsWith('lr_')&&Phone.stateWrite){if(!Phone.stateWrite(k,v))throw Error('学习档案无法保存');return}localStorage.setItem(k,v)},
 removeItem(k){if(k.startsWith('lr_')&&Phone.stateWrite)Phone.stateWrite(k,null);localStorage.removeItem(k)}
};
const MobileUI=(()=>{
 let qr=false,db,editor,job,sheetJob,sel,history=[],target='auto',prior='',queued=null;
 const theme=dark=>{document.documentElement.classList.toggle('dark',dark);document.body.classList.toggle('read-theme-dark',dark);Phone.theme(dark);localStorage.appearance=dark?'dark':'light'};
 theme(localStorage.appearance==='dark');
 // Keep heavy media out of the task list and write it once per source.
 const savedSources=new Map();
 const request=(method,v)=>new Promise((ok,bad)=>{
  if(!db){
   db=indexedDB.open('starplus-jobs',2);
   db.onupgradeneeded=()=>{
    for(const k of ['recent','images'])if(!db.result.objectStoreNames.contains(k))db.result.createObjectStore(k)
   }
  }
  const run=()=>{try{
   const tx=db.result.transaction(['recent','images'],['get','getAll','image'].includes(method)?'readonly':'readwrite');
   const o=tx.objectStore('recent'),images=tx.objectStore('images');
   let r,stored;
   if(method==='put'){
    const {src,...meta}=v;
    if(src){
     meta.hasSource=true;
     if(savedSources.get(v.key)!==src){images.put(src,v.key);stored=src}
    }
    r=o.put(meta,v.key)
   }else if(method==='delete'){
    savedSources.delete(v);images.delete(v);r=o.delete(v)
   }else if(method==='image')r=images.get(v);
   else r=method==='getAll'?o.getAll():o.get(v);
   tx.oncomplete=()=>{
    if(stored){savedSources.set(v.key,stored);if(savedSources.size>2)savedSources.delete(savedSources.keys().next().value)}
    ok(r.result)
   };
   tx.onabort=()=>bad(tx.error)
  }catch(e){bad(e)}};
  if(db.readyState==='done')run();else{db.addEventListener('success',run,{once:true});db.addEventListener('error',bad,{once:true})}
 });
 async function hydrate(t){
  if(t?.hasSource&&!t.src){
   t.src=await request('image',t.key);
   if(!t.src)throw Error('原图暂时不可用，请重新选择图片')
  }
 }
 const saveJob=(next,src)=>{
  if(!job)job={key:'job'+Date.now()};
  if(sheetJob&&sel){const q=sheetList.find((v,i)=>(v.id||String(i+1))===sel);if(q)Object.assign(job,{paperKey:sheetJob.key,itemKey:sheetKey(q)})}
  Object.assign(job,next,{at:Date.now(),sequence:(job.sequence||0)+1});if(src)job.src=src;
  request('put',{...job}).catch(()=>toast('本机未能保存任务，学习记录不受影响'))
 };
 const purge=async()=>{let list=await request('getAll');list.sort((a,b)=>b.at-a.at);let counts={};
  return list.filter(t=>{let k=t.key.startsWith('job')?'job':'vision';counts[k]=(counts[k]||0)+1;
   if(Date.now()-t.at>86400000||counts[k]>(k==='job'?30:12)){request('delete',t.key).catch(()=>{});return false}return k==='job'})
 };
 const sheetKey=q=>JSON.stringify([String(q.name),q.rects.map(r=>r.map(n=>Math.round(n*1000)))]);
 const solved=q=>q&&sheetJob?.answers?.[sheetKey(q)];
 const sheetLabel=i=>solved(sheetList[i])?' ✓':'';
 const selectSheet=i=>{
  const q=sheetList[i];if(!q)return false;
  sel=q.id||String(i+1);
  const id=solved(q),r=id&&all().find(x=>x.id===id);
  if(!r)return false;
  editor?.destroy();editor=null;show(r);return true
 };
 function persistSheet(){
  if(!sheetJob)return;
  Object.assign(sheetJob,{sheet:sheetList,selected:sel,at:Date.now(),sequence:(sheetJob.sequence||0)+1});
  request('put',{...sheetJob}).catch(()=>toast('本机未能保存试卷进度'))
 }
 window.jobSave=(r,state,src)=>{
  if(state==='done'&&sheetJob&&sel){
   const q=sheetList.find((q,i)=>(q.id||String(i+1))===sel);
   if(q){sheetJob.answers??={};sheetJob.answers[sheetKey(q)]=r.id;persistSheet()}
  }
  if(state==='solving'&&(!job||job.run!==r.id&&job.state!=='reading'&&job.state!=='confirm'))job=null;
  saveJob({state,meta:r.meta,run:r.id,revision:r.revision,steps:r.steps.slice(),idea:r.idea||'',family:r.family,attempt:r.resumeOptions},src)};
 async function recent(){
  let list=await purge(),names={reading:'识别中断',solving:'解题中断',done:'已完成',confirm:'待确认',paper:'整卷进度',error:'请求失败',cancel:'已取消'};
  modal('最近任务', '<p class="sub">24 小时内 · 最多 30 项，移除不影响学习记录</p>'+ (list.map((t,i)=>card('<b>'+esc(names[t.state]||'待恢复')+' · '+new Date(t.at).toLocaleTimeString()+'</b><div>'+esc(preview(t.meta?.stem_md||(t.sheet?'共 '+t.sheet.length+' 题，已解 '+t.sheet.filter(q=>t.answers?.[sheetKey(q)]).length+' 题':'图片任务')).slice(0,52))+'</div>'+row(B('continue:'+i,t.state==='done'?'查看':'恢复','link')+B('forget:'+i,'移除','link')))).join('')||'<p class="empty">暂无任务</p>'));
  for(const b of dlg.querySelectorAll('[data-do^="forget:"],[data-do^="continue:"]'))b.onclick=async()=>{
   const [k,n]=b.dataset.do.split(':'),t=list[n];if(k==='forget'){await request('delete',t.key);return recent()}
   const r=all().find(x=>x.id===t.run);if(r){dlg.close();goHome();return show(r)}
   try{await hydrate(t);if(t.paperKey)await hydrate(list.find(v=>v.key===t.paperKey))}catch(e){toast(e.message);return}
   if(!dlg.open||!b.isConnected)return;
   if(t.state==='paper'&&t.src){dlg.close();goHome();sheetJob=t;sel=t.selected;original=new Image();original.src=t.src;await original.decode();shot=original;sheetList=t.sheet;return sheetView()}
   let started=false;
   const restoreSheet=async()=>{
    const page=t.paperKey&&list.find(v=>v.key===t.paperKey&&v.state==='paper');
    if(!page?.src||!page.sheet.some(q=>sheetKey(q)===t.itemKey))return;
    const token=ticket,image=new Image();image.src=page.src;
    try{await image.decode()}catch{return}
    if(ticket!==token)return;
    sheetJob=page;original=image;sheetList=page.sheet;
    const i=sheetList.findIndex(q=>sheetKey(q)===t.itemKey);sel=sheetList[i].id||String(i+1)
   };
   const resume=async()=>{
    if(started)return;
    started=true;dlg.close();goHome();
    const token=ticket;await restoreSheet();if(token!==ticket)return;
    if(t.meta&&t.state!=='confirm')return solve(t.meta,t.src||'',t.attempt||{});
    paper=t.whole;editPhoto(t.src)
   };
   if(t.meta&&t.run&&t.steps?.length){
    dlg.close();goHome();
    const snap={id:t.run,revision:t.revision||1,meta:t.meta,steps:t.steps,idea:t.idea,streaming:true};
    markCurrent(snap);chapter=Solver.group(snap);idx=Math.max(0,chapter.findIndex((g,j)=>Solver.unlocked(snap,g,j)<g[1].length));
    frame('interrupted','已保存的步骤',card(math(t.meta.stem_md))+'<p class="hint">本机快照 · 序号 '+(t.sequence||1)+' · 已保存 '+t.steps.length+' 步。原请求已中断，以下内容不完整，未经核验。</p>'+(t.idea?card(math(t.idea)):'')+'<div id="spParts">'+questionTabs()+'</div><div id="steps"></div><div id="finish"></div><p class="hint">重新求解将发起新的模型请求，消耗账户额度。</p>'+B('recover','重新求解','primary wide'),false);
    renderSteps()
   }else if(t.state==='confirm'&&t.meta){
    modal('核对题目','<p class="hint">'+esc(t.meta.uncertain_spans?.join(' · ')||'请核对题目')+'</p><textarea id="recheck"></textarea>'+B('recheckGo','确认并开始','primary wide')+B('recover','返回框选','soft wide'));
    $('#recheck').value=t.meta.stem_md;
    $('[data-do=recheckGo]').onclick=async()=>{const stem=$('#recheck').value.trim();if(!stem||started)return;started=true;dlg.close();goHome();const token=ticket;await restoreSheet();if(token!==ticket)return;solve({...t.meta,recognitionEvidence:{stem_md:t.meta.stem_md,uncertain_spans:t.meta.uncertain_spans||[],is_question:t.meta.is_question},correctedAt:Date.now(),stem_md:stem,uncertain_spans:[],diagram_required:'unknown'},t.src||'')}
   }else modal('继续任务','<p>只恢复本地保存的内容。重新请求模型会使用账户额度。</p>'+B('recover',t.meta?'重新求解':'返回框选','primary wide'));
   $('[data-do=recover]').onclick=resume
  }
 }
 const modules=new Map();
 const script=src=>{if(modules.has(src))return modules.get(src);const task=new Promise((ok,bad)=>{let s=document.createElement('script');s.src=src;s.onload=ok;s.onerror=bad;document.head.appendChild(s)});modules.set(src,task);task.catch(()=>modules.delete(src));return task};
 document.addEventListener('dragover',e=>{if(e.dataTransfer?.types.includes('Files'))e.preventDefault()});
 document.addEventListener('drop',async e=>{
  if(!e.dataTransfer?.files.length)return;
  e.preventDefault();if(!['home','crop'].includes(screenName)||dlg.open)return toast('请先返回首页再拖入题图');
  const file=e.dataTransfer.files[0],at=ticket;
  if(!/^image\/(png|jpe?g|webp)$/i.test(file.type)||file.size>20*1024*1024)return toast('请使用相册选择原图');
  try{const src=await fromBlob(file);if(at===ticket){qr=false;await photo(src)}}catch{toast('图片无法读取，请从相册选择')}
 });
 const fromBlob=file=>new Promise((ok,bad)=>{let r=new FileReader();r.onload=()=>ok(r.result);r.onerror=bad;r.readAsDataURL(file)});
 const toBlob=src=>fetch(src).then(r=>r.blob());
 async function photo(src){
  if(qr){qr=false;try{if(!window.jsQR)await script('jsQR.js');let im=new Image();im.src=src;await im.decode();let c=document.createElement('canvas'),f=Math.min(1,1600/Math.max(im.width,im.height));c.width=im.width*f;c.height=im.height*f;let g=c.getContext('2d');g.drawImage(im,0,0,c.width,c.height);let res=jsQR(g.getImageData(0,0,c.width,c.height).data,c.width,c.height);if(res)return Phone.pair(res.data)}catch{}return toast('没有读到电脑二维码，请正对屏幕重拍')}
  if(!cfg.vision){queued=src;return}
  if(dlg.open)dlg.close();
  let full=!!paper;goHome();paper=full;prior='';target=paper?'page':'auto';return editPhoto(src)
 }
 const tools=()=>modal('辅导工具','<div class="toolsheet">'+[['direct','文字辅导','输入题干与公式'],['paste','粘贴题目','文字或剪贴板图片'],['pair','传给电脑','扫描电脑二维码'],['recent','最近任务','继续上次进度'],['capture','屏幕截图','系统授权单次抓帧'],['delay','延时截图','3 秒后抓帧'],['scan','扫描练习卷','核对与批改'],['theme','切换配色',localStorage.appearance==='dark'?'当前为深空':'当前为纸感']].map(([k,t,d])=>B('mt:'+k,'<b>'+t+'</b><small>'+d+'</small>')).join('')+'</div><p class="hint">屏幕上的题目也可截图后，点系统分享，选择星奕辅导。</p>'+options());
 function options(){return '<div class="mt-buttons"><span>检索模式</span><select aria-label="检索模式" id="solveMode"><option value="concurrent">默认并发 · 不等检索</option><option value="textbook_grounded" '+(localStorage.solveMode==='textbook_grounded'?'selected':'')+'>教材依据 · 先检后讲</option></select></div>'}
 document.addEventListener('change',e=>{if(e.target.id==='solveMode')localStorage.solveMode=e.target.value});
 function direct(value=''){
  const syms=['$x^2$','$\\sqrt{}$','$\\frac{}{}$','$\\pi$','$\\angle$','$\\le$','$\\ce{}$'];
  modal('文字辅导','<div class="mt-text">'+row('<select aria-label="学段" id="mg">'+Object.entries(grades).map(([k,t])=>'<option value="'+k+'" '+(k==='junior_high'?'selected':'')+'>'+t+'</option>').join('')+'</select><select aria-label="学科" id="ms">'+Object.entries(subjects).map(([k,t])=>'<option value="'+k+'">'+t+'</option>').join('')+'</select><select aria-label="题型" id="mq">'+Object.entries({solution:'解答题',choice:'选择题',multiple_choice:'多选题',fill:'填空题',judge:'判断题',equation:'方程题',calculation:'计算题',proof:'证明题',application:'应用题',experiment:'实验题',reading:'阅读题',short_answer:'简答题',essay:'作文',comprehensive:'综合题'}).map(([k,t])=>'<option value="'+k+'">'+t+'</option>').join('')+'</select>')+'<textarea id="mtInput" aria-label="题干" placeholder="输入题目，支持 LaTeX"></textarea><div class="mt-buttons">'+syms.map((s,i)=>B('sym:'+i,math(s))).join('')+'</div><div id="mtPreview"></div>'+options()+B('mt:go','开始辅导','primary wide')+'</div>');
  let field=$('#mtInput');field.value=value;field.oninput=()=>$('#mtPreview').innerHTML=math(field.value);field.oninput();
  dlg.querySelectorAll('[data-do^="sym:"]').forEach((el,i)=>el.onclick=()=>{let at=field.selectionStart;field.setRangeText(syms[i],at,field.selectionEnd,'end');field.focus();let p=syms[i].indexOf('{}');if(p>=0)field.setSelectionRange(at+p+1,at+p+1);field.oninput()})
 }
 function clear(){if(editor){editor.destroy();editor=null}job=sel=sheetJob=null;history=[];target='auto';prior='';paper=false;window.visionTrace=null}
 async function ready(){
  try{let ext=await ref('extra');Object.assign(prompts,ext.published||{})}catch{}
  Object.assign(prompts,JSON.parse(Parent.plugins()));window.Learn?.invalidate?.();Phone.ready();purge().catch(()=>{});
  if(queued){let x=queued;queued=null;photo(x)}
 }
 const validType=new Set('choice multiple_choice fill judge equation calculation proof application solution experiment reading short_answer essay comprehensive'.split(' '));
 // A list of referenced labels alone does not supply the alternatives.
 function conditionWarning(stem){
  const text=String(stem||'').replace(/\s+/g,'');
  const refs=Array.from(text.matchAll(/(?:条件|命题|材料|方案)([①-⑳])/g));
  if(new Set(refs.map(x=>x[1])).size<2||!/(?:选择|选取|选用|任选|选出|选一)/.test(text))return '';
  const listed=refs.filter(x=>/^[、,，和与或及这中任选]/.test(text.slice(x.index+x[0].length)));
  if(listed.length<2)return '';
  const absent=[...new Set(listed.map(x=>x[1]))].filter(label=>text.split(label).length===2);
  return absent.length?'题目引用了'+absent.join('、')+'，但未识别到对应内容。请补拍或补全条件后再确认。':''
 }
 function normalize(m){
  if(typeof m.stem_md!=='string'||![true,false,null].includes(m.is_question??null))throw Error('识别格式不完整，请重新框选');
  let review=false;
  m.stem_md=m.stem_md.trim();
  for(const [k,table] of [['grade',grades],['subject',subjects]]){
   if(typeof m[k]!=='string'||!Object.hasOwn(table,m[k])){m[k]=null;review=true}
  }
  if(!validType.has(m.question_type)){m.question_type=null;review=true}
  for(const k of ['features','quality_flags','uncertain_spans']){
   const list=m[k]??[];
   if(!Array.isArray(list)||list.some(v=>typeof v!=='string'))review=true;
   m[k]=Array.isArray(list)?list.filter(v=>typeof v==='string').map(v=>v.trim()).filter(Boolean):[];
  }
  const warning=conditionWarning(m.stem_md);
  if(warning){review=true;if(!m.uncertain_spans.includes(warning))m.uncertain_spans.push(warning)}
  const boxes=m.boxes??[];
  m.boxes=Array.isArray(boxes)?boxes.filter(b=>Array.isArray(b)&&b.length===4&&b.every(v=>Number.isFinite(v)&&v>=0&&v<=1)&&b[2]>b[0]&&b[3]>b[1]):[];
  if(!Array.isArray(boxes)||m.boxes.length!==boxes.length){review=true;m.diagram_required='unknown'}
  if(typeof m.has_diagram!=='boolean'||!['yes','no','unknown'].includes(m.diagram_required)){m.diagram_required='unknown';review=true}
  m.has_diagram=m.has_diagram===true||!!m.boxes.length;
  if(m.has_diagram&&m.diagram_required==='no')m.diagram_required='unknown';
  if(m.student_work_detected!=null&&typeof m.student_work_detected!=='boolean')review=true;
  m.student_work_detected=m.student_work_detected===true;
  if(m.student_work_detected||review)m.diagram_required='unknown';
  if(m.is_question!==false&&(review||m.is_question==null||/cut|missing|blur|occlud|incomplete|遮挡|残缺|缺失/i.test(m.quality_flags.join(' '))))m.is_question=null;
  return m
 }
 async function detect(src,whole,t){
  const log=Solver.eventLog({id:'vision-'+Date.now()},whole?'整卷分题':'视觉感知');
  log.log.role='vision';log.log.model=cfg.vision;
  log.note('开始识别');
  try{
   const m=await detectOnce(src,whole,t,log);
   if(m.questions?.length){log.note('完成分题',{count:m.questions.length});log.flush('done')}
   else if(m.is_question===false||!m.stem_md){
    saveJob({state:'error'});log.note('未识别到完整试题');log.flush('error','未识别到完整试题')
   }else if(m.is_question===null||m.uncertain_spans.length){
    log.log.stem=m.stem_md;log.note('等待学生确认');log.flush('needs_confirmation')
   }
   return m
  }catch(err){
   if(t===ticket)saveJob({state:'error'});
   log.note(t===ticket?'识别失败':'取消识别');log.flush(t===ticket?'error':'cancelled',err);throw err
  }
 }
 async function detectOnce(src,whole,t,log){
  let kind=whole?'page':sheetList.length?'single':target;
  let sys=kind==='page'?prompts.vision_paper+'\n仅执行分题，即使只有一道题也返回其区域。没有可辨认的试题则 questions 为空。':kind==='single'?prompts.vision_perception:prompts.vision_paper+'\n只在至少两道独立试题时按上面的分题协议返回，绝不同时转录。若只有一道题（包括一题多问）、非试题或无法判断，则仅按以下单题协议返回，不含 questions：\n'+prompts.vision_perception+'\n若有多道独立题，唯一允许的顶层字段是 page_type 和 questions。';
  window.visionTrace={start:log.log.start,model:cfg.vision,system:sys,events:log.log.events};job=null;saveJob({state:'reading',whole},src);
  let key,cache;try{
   let h=new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(JSON.stringify([cfg.vision,Parent.versions(),sys,src]))));key='vision'+[...h].join('.');cache=await request('get',key);
  }catch{}
  if(t!==ticket)throw Error('任务已取消');
  let m;
  if(cache&&Date.now()-cache.at<86400000){m=cache.m;window.visionTrace.cached=true;log.note('命中识别缓存')}
  else{
   const message=msg(sys,whole?'按题号返回完整的 JSON 区域。':'只输出识别 JSON。',src);
   const invoke=()=>{
    log.compileLog({role:'vision',messages:message,plugins:[kind]});
    log.note('请求视觉模型',{attempt:log.log.attempts.length,model:cfg.vision});
    return Solver.tracked(log,'vision',{messages:message,response_format:{type:'json_object'}})
   };
   const raw=await invoke();
   if(t!==ticket)throw Error('任务已取消');
   try{m=parse(raw)}catch{log.note('识别格式异常，重试一次');m=parse(await invoke())}
  }
  if(t!==ticket)throw Error('任务已取消');
  log.note('识别返回');
  if(!m||typeof m!=='object'||Array.isArray(m))throw Error('识别信息不完整，请重试');
  if(kind!=='single'&&Array.isArray(m.questions)){
   m.questions=m.questions.slice(0,100).map((q,i)=>({number:String(q?.number||i+1).slice(0,18),regions:(Array.isArray(q?.regions)?q.regions:[]).filter(r=>Array.isArray(r)&&r.length===4&&r.every(x=>typeof x==='number'&&x>=0&&x<=1000)&&r[2]-r[0]>3&&r[3]-r[1]>3)})).filter(q=>q.regions.length);
   if(kind==='auto'&&m.questions.length===1){
    if(typeof m.stem_md!=='string'||!m.stem_md.trim()){
     // A one-box response is not a multi-question paper. Use the whole image once.
     const single=msg(prompts.vision_perception,'只输出单题识别 JSON，保留全部小问。',src);
     log.note('仅一个题框，转为单题识别');
     log.compileLog({role:'vision',messages:single,plugins:['single']});
     window.visionTrace.system=prompts.vision_perception;
     m=parse(await Solver.tracked(log,'vision',{messages:single,response_format:{type:'json_object'}}));
     if(t!==ticket)throw Error('任务已取消');
     if(!m||typeof m!=='object'||Array.isArray(m))throw Error('单题识别格式不完整，请重试')
    }
    delete m.questions
   }
   if(m.questions?.length){await script("paper.js");if(t!==ticket)throw Error("任务已取消");original=shot;m.questions=await refineBoxes(await toBlob(src),m.questions)}
  }else delete m.questions;
  if(!m.questions?.length&&m.stem_md!=null){
   normalize(m);
   if(!m.stem_md)return m;
   if(m.is_question===null||m.uncertain_spans.length)saveJob({state:'confirm',meta:m},src)
  }
  if(t!==ticket)throw Error('任务已取消');
  window.visionTrace.end=Date.now();
  if(key&&(!cache||Date.now()-cache.at>=86400000||cache.m?.questions?.length===1&&kind==='auto')&&(m.questions?.length||m.is_question===true))request('put',{key,m,at:Date.now()}).catch(()=>{});
  return m
 }
 async function poster(stage){
  const width=stage.offsetWidth,height=stage.offsetHeight,limit=Math.min(3600,Math.floor(2200000/width));
  const base=stage.getBoundingClientRect().top,lines=[];
  // Each strip ends in whitespace, never in the middle of a formula, image or line.
  function measure(node){
   if(node.nodeType===3){
    const range=document.createRange();range.selectNodeContents(node);
    for(const rect of range.getClientRects())if(rect.height&&rect.width)lines.push([Math.floor(rect.top-base),Math.ceil(rect.bottom-base)])
   }else if(node.nodeType===1){
    if(node.matches('img,svg,.katex,.katex-display,.pill,.num')){const rect=node.getBoundingClientRect();lines.push([Math.floor(rect.top-base),Math.ceil(rect.bottom-base)])}
    else node.childNodes.forEach(measure)
   }
  }
  measure(stage);lines.sort((a,b)=>a[0]-b[0]);
  const blocks=[];
  for(const x of lines){const prev=blocks.at(-1);if(prev&&prev[1]>x[0])prev[1]=Math.max(prev[1],x[1]);else blocks.push(x)}
  const pages=[];
  for(let y=0;y<height;){
   let end=Math.min(height,y+limit);
   const block=blocks.find(([a,b])=>a<end&&end<b);
   if(block)end=block[0]>y?block[0]:block[1];
   if(end<=y||end-y>8000)throw Error('单个图形过高，请缩小题图后重试');
   pages.push([y,end]);y=end
  }
  const token=ticket,originalButton=$('#spExport')||$('[data-do="spExport"]');
  const frame=document.createElement('div');stage.before(frame);frame.append(stage);
  frame.style.cssText='position:relative;overflow:hidden;background:#fff;width:'+width+'px';
  stage.style.position='absolute';stage.style.left='0';
  const result=[];
  for(const [y,end] of pages){
   if(ticket!==token||originalButton&&(!dlg.open||!originalButton.isConnected))return;
   stage.style.top=-y+'px';frame.style.height=(end-y)+'px';
   const png=await modernScreenshot.domToPng(frame,{scale:2,backgroundColor:'#ffffff',width,height:end-y});
   if(!png.startsWith('data:image/png;base64,')||png.length<1500)throw Error('图片生成失败，请重试');
   result.push(png)
  }
  if(ticket!==token||originalButton&&(!dlg.open||!originalButton.isConnected))return;
  modal('解答预览','<div class="between"><button id="spPrev">上一页</button><span id="spPage"></span><button id="spNext">下一页</button></div><img id="spPageImage" alt="解答海报" style="width:100%;margin:10px 0">'+row('<button class="soft" id="spSave">保存'+(pages.length>1?'全部':'图片')+'</button><button class="primary" id="spShare">保存并分享本页</button>'));
  let page=0;
  function refresh(){
   $('#spPrev').disabled=!page;$('#spNext').disabled=page===result.length-1;
   $('#spPage').textContent=(page+1)+' / '+result.length;$('#spPageImage').src=result[page];dlg.scrollTop=0
  }
  $('#spPrev').onclick=()=>{page--;refresh()};$('#spNext').onclick=()=>{page++;refresh()};
  $('#spSave').onclick=()=>result.forEach(png=>Phone.exportPng(png.split(',')[1]));
  $('#spShare').onclick=()=>Phone.sharePng(result[page].split(',')[1]);
  refresh();
  dlg.addEventListener('close',()=>{result.length=0;$('#spPageImage')?.removeAttribute('src')},{once:true})
 }
 async function paperView(){
  const token=ticket;await script('paper.js');if(token!==ticket)return;
  if(editor)editor.destroy();
  frame('sheet','选择题目','<p class="hint">选择题号可调整选框。分区题目可以合并或拆分。</p><div id="paperEditor"></div>'+row(B('mt:list','题目列表','soft')+B('mt:redetect','重新分题','soft')),false);
  const q=sheetList.map((q,i)=>({id:q.id||String(i+1),number:q.name,regions:q.rects.map(r=>r.map(k=>Math.round(k*1000)))}));
  const img=original.src;let f=await toBlob(img);if(screenName!=='sheet')return;
  if(!sheetJob||sheetJob.src!==img)sheetJob={key:'job-sheet-'+Date.now(),state:'paper',src:img,answers:{}};
  if(job?.state==='reading'){request('delete',job.key).catch(()=>{});job=null}
  persistSheet();
  editor=await createPaperEditor($('#paperEditor'),f,q,{
   onSelect:q=>{sel=q?.id||null},
   onChange:qs=>{sheetList=qs.map(x=>({id:x.id,name:x.number,rects:x.regions.map(r=>r.map(k=>k/1000))}));persistSheet();queueMicrotask(()=>syncMarkers())},
   onSolve:async(q,blob)=>{sel=q.id;paper=false;target='single';let s=original&&q.regions?.length&&typeof nativePhotoSrc!=='undefined'&&original.src===nativePhotoSrc?cropped(q.regions.map(r=>r.map(n=>n/1000)),3200,original):await fromBlob(blob);editor?.destroy();editor=null;await editPhoto(s);toast('请确认题图，再开始辅导')}
  });
  function syncMarkers(){
   if(!editor)return;
   sheetList.forEach((x,i)=>{if(solved(x)&&all().some(r=>r.id===solved(x)))editor.setStatus(x.id||String(i+1),'done')})
  }
  syncMarkers();if(sel)editor.select(sel);
  $('#paperEditor').addEventListener('click',e=>{
   if(!e.target.closest('[data-act="solve"]')||!sel)return;
   const i=sheetList.findIndex((q,k)=>(q.id||String(k+1))===sel);
   if(solved(sheetList[i])&&selectSheet(i)){e.preventDefault();e.stopImmediatePropagation()}
  },true)
 }
 function cropBar(){
  return '<div class="mt-buttons">'+B('mt:zoomout','－')+B('mt:zoomin','＋')+B('mt:fit','适应')+B('mt:one','1:1')+B('mt:pan','平移')+B('mt:full','全屏')+'</div><div class="mt-paper"><div class="sheet"><canvas></canvas></div></div><div class="mt-buttons">'+B('mt:mask','白色遮挡')+B('mt:undo','撤销遮挡')+B('mt:rectify',prior?'撤销纠偏':'四角纠偏')+B('mt:change','换图')+'</div>'
 }
 function selectMode(){
  return '<div class="mt-buttons"><select id="scanMode" aria-label="识别方式">'+Object.entries({auto:'自动识别',page:'整卷识题',single:'单题（含小问）'}).map(([k,v])=>'<option value="'+k+'" '+(k===(paper?'page':sheetList.length?'single':target)?'selected':'')+'>'+v+'</option>').join('')+'</select></div>'+options()
 }
 function decorate(c,paint,xy){
  const stage=c.closest('.mt-paper'),sheet=c.parentElement;let zoom=1,mask=false,pan=false,start,old,scroll;
  const down=c.onpointerdown,move=c.onpointermove,end=c.onpointerup;
  const scale=n=>{zoom=Math.min(12,Math.max(1,n));sheet.style.width=zoom*100+'%'};
  const button=k=>$('[data-do="mt:'+k+'"]');
  button('zoomout').onclick=()=>scale(zoom/1.4);button('zoomin').onclick=()=>scale(zoom*1.4);button('fit').onclick=()=>scale(1);button('one').onclick=()=>scale(shot.width/stage.clientWidth);
  button('full').onclick=()=>{let full=stage.parentElement.classList.toggle('mt-full');button('full').textContent=full?'退出':'全屏'};
  button('pan').onclick=()=>{pan=!pan;mask=false;button('mask').classList.remove('active');button('pan').classList.toggle('active',pan)};
  button('mask').onclick=()=>{mask=!mask;pan=false;button('pan').classList.remove('active');button('mask').classList.toggle('active',mask)};
  button('undo').onclick=async()=>{if(history.length){let r=crop.slice();await editPhoto(history.pop());crop=r;repaint()}else toast('暂无可撤销的遮挡')};
  button('rectify').onclick=async()=>{if(prior){let p=prior;prior='';return editPhoto(p)}
   const old=shot;await script("paper.js");if(old!==shot)return;let file=await toBlob(shot.src),out=await rectifyPaper(file);if(old!==shot)return;if(file===out)return toast('未检测到需要纠偏的纸张边界');prior=shot.src;return editPhoto(await fromBlob(out))};
  button('change').onclick=()=>{sheetList=[];Phone.pick('gallery')};
  $('#scanMode').onchange=e=>{target=e.target.value;paper=target==='page';$('[data-do=start]').textContent=paper?'智能分题':'开始辅导'};
  let touches=new Map(),dist=0;const distance=()=>{let [a,b]=[...touches.values()];return Math.hypot(a[0]-b[0],a[1]-b[1])};
  c.onpointerdown=e=>{touches.set(e.pointerId,[e.clientX,e.clientY]);c.setPointerCapture(e.pointerId);if(touches.size===2){dist=distance();end();start=null;scroll=null;return}
   if(pan){scroll=[e.clientX+stage.scrollLeft,e.clientY+stage.scrollTop];return}
   if(!mask)return down(e);start=xy(e);old=crop.slice()};
  c.onpointermove=e=>{if(!touches.has(e.pointerId))return;touches.set(e.pointerId,[e.clientX,e.clientY]);if(touches.size===2){let d=distance();if(dist>5)scale(zoom*d/dist);dist=d;return}
   if(scroll){stage.scrollLeft=scroll[0]-e.clientX;stage.scrollTop=scroll[1]-e.clientY;return}
   if(!start)return move(e);paint();let [x,y]=xy(e),ctx=c.getContext('2d');ctx.fillStyle='#fff';ctx.fillRect(start[0]*c.width,start[1]*c.height,(x-start[0])*c.width,(y-start[1])*c.height)};
  c.onpointercancel=e=>{touches.clear();scroll=start=null;end();paint()};
  c.onpointerup=async e=>{touches.delete(e.pointerId);scroll=null;end();if(!start)return;
   let [x,y]=xy(e),[l,t]=start;start=null;if(Math.abs(x-l)<.002||Math.abs(y-t)<.002)return paint();
   let tmp=document.createElement('canvas');tmp.width=shot.width;tmp.height=shot.height;let g=tmp.getContext('2d');g.drawImage(shot,0,0);g.fillStyle='white';g.fillRect(l*tmp.width,t*tmp.height,(x-l)*tmp.width,(y-t)*tmp.height);
   history.push(shot.src);if(history.length>4)history.shift();prior='';await editPhoto(tmp.toDataURL('image/jpeg',.97));crop=old;repaint()};
  c.repaint=paint;
 }
 function repaint(){document.querySelector('.sheet canvas')?.repaint?.()}
 document.addEventListener('click',e=>{
  let op=e.target.closest('[data-do]')?.dataset.do;
  if(!op?.startsWith('mt:'))return;
  switch(op.slice(3)){
   case 'theme':theme(localStorage.appearance!=='dark');dlg.close();break;
   case 'tools':tools();break;
   case 'direct':direct();break;
   case 'go':{let text=$('#mtInput').value.trim();if(!text)return toast('请输入题目');let m={grade:$('#mg').value,subject:$('#ms').value,question_type:$('#mq').value,stem_md:text,is_question:true,has_diagram:false,diagram_required:'no'};dlg.close();goHome();solve(m,'');break}
   case 'paste':dlg.close();Phone.paste();break;
   case 'pair':modal('手机拍照，电脑辅导','<p>在电脑首页点「手机拍照」，手机和电脑连接同一家庭网络。拍下配对二维码，核对地址后进入传图页，可连续拍摄。</p>'+B('mt:qr','拍摄二维码','primary wide')+B('mt:qra','从相册选二维码','soft wide'));break;
   case 'qr':case 'qra':dlg.close();qr=true;Phone.pick(op==='mt:qr'?'camera':'gallery');break;
   case 'capture':case 'delay':dlg.close();qr=false;paper=false;Phone.capture(op==='mt:delay');break;
   case 'scan':dlg.close();window.Learn?.examScan();break;
   case 'parent':window.openParent();break;
   case 'recent':recent().catch(()=>toast('暂时无法读取任务'));break;
   case 'list':editor?.destroy();editor=null;shot=original;sheetCards();break;
   case 'edit':paperView();break;
   case 'redetect':editor?.destroy();editor=null;sheetList=[];paper=true;editPhoto(original.src);break;
  }
 });
 return {conditionWarning,poster,sheetLabel,selectSheet,script,photo,tools,ready,clear,direct,detect,paperView,decorate,cropBar,selectMode,stop(){if(job?.state==='solving'||job?.state==='reading')saveJob({state:'cancel'})},resetQr(){qr=false},back(){if(document.querySelector('.mt-full')){document.querySelector('[data-do="mt:full"]').click();return true}return false}}
})();
