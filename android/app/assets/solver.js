'use strict';
// Pure request compiler and streaming helpers shared by photo, re-solve and follow-up.
const Solver=(()=>{
 const spatial=/如图|见下图|见上图|见右图|见左图|见图|读表|如表|如右图|图示|如下图|下表中|根据下表|根据图|左图所|右图所|阴影部分|根据表格|读图|下图中|右图中|左图中|图中/;
 const later=/^\s*(?:[（(](?:[2-9]\d*|[1-9]\d+|II|III|IV|V|VI{1,3}|IX|X|[Ⅱ-Ⅻ]|[二三四五六七八九十])[)）]|[②-⑳]|第(?:[2-9]|[二三四五六七八九十])问)/i;
 const partial=m=>m.student_work_detected&&(m.diagram_required==='unknown'||later.test(m.stem_md));
 function needsImage(m){return !(m.has_diagram===false&&m.diagram_required==='no'&&!spatial.test(m.stem_md)&&!m.uncertain_spans?.length&&!m.boxes?.length&&!partial(m))}
 const protect=t=>String(t??'').replace(/<(\/?)(untrusted_\w+|target_step|textbook_catalog|reference_\w+|exclude_methods|previous_solution|previous_conversation|check_note)\b/gi,'&lt;$1$2');
 const fence=(k,t)=>'<'+k+'>\n'+protect(t)+'\n</'+k+'>';
 const segment=t=>/^[a-z0-9_]+$/i.test(t||'')?t:'';
 const keynums=s=>(s.trim().replace(/^\s*(?:第?\d+[.、．\s题]+)/gm,'').replace(/[（(]\s*\d+\s*[)）]/g,'').match(/\d+(?:\.\d+)?/g)||[]).join('|');
 // Flag explicit repudiation of the model's own working, never a contradiction
 // in a proof, a question mark, or the rejection of a proposition by itself.
 function draft(m,v){
  if(m?.subject!=='math')return '';
  const text=[v.idea,...(v.steps||[]),v.answer].filter(Boolean).join('\n');
  const discarded=/(?:我(?:们)?(?:刚才|之前|这里)?(?:算错|弄错|写错|搞错)|(?:刚才|先前|前面|上面|上述|上一步|前一步|前面的|上面的)(?:的)?(?:推导|计算|推理|结果|做法|解法|分析|结论|思路|算式)?(?:存在错误|有误|算错了|错了|不对)|(?:有误|算错了?|不对|不成立|矛盾)[，,。！!；;：:\s]{1,8}(?:需|应|请|让我们|这里|现在)?重新(?:整理|计算|推导|思考|分析|审题)|(?:等等|等一下|不对)[，,。！!；;：:\s]{1,8}(?:我|应该是|应为|重算)|<(?:coord_calc|scratchpad|think)>)/i;
  return discarded.test(text)||/(?:符号|推导|计算)有误[，；。;：].{0,18}(?:正确|重算|应为)/u.test(text)?'解题过程中出现了对先前推导的否定，步骤与结论尚未核验。请核对关键推导，或换种解法。':''
 }
 function compile(m,src,opt={}){
  const multimodal=!!src&&needsImage(m),role=multimodal?'diagram':'coach',subject=segment(m.subject),type=segment(m.question_type);
  const sections=[],plugins=[],blocks=[];
  function add(k){
   const body=prompts[k]?.trim();
   if(!body)return false;
   sections.push(body);plugins.push(k+':'+(window.pluginVersions?.[k]??'内置'));return true
  }
  add('L1_base');
  add('L2_grade_'+(segment(m.grade)||'general'));
  const combo=subject&&type&&add('L3_combo_'+subject+'_'+type);
  if(subject)add('L3_subject_'+subject);
  if(type&&!combo)add('L3_type_'+type);
  add(multimodal?'L4_modality_multimodal':'L4_modality_text_only');
  if(multimodal&&partial(m))add('L4_modality_partial_context');
  if(multimodal)blocks.push('【识别草稿，图文冲突以原图为准】');
  blocks.push(fence('untrusted_question',m.stem_md));
  if(opt.methods?.length){
   add('L5_context_retry_method');
   blocks.push(fence('exclude_methods','以下方法已使用，请换用实质不同的新解法：\n'+opt.methods.map(x=>'- '+x).join('\n')))
  }
  if(opt.ask){
   add('L5_context_followup');
   if(opt.context)blocks.push(fence('previous_solution',opt.context));
   if(opt.history)blocks.push(fence('previous_conversation',opt.history));
   blocks.push(fence('untrusted_followup',opt.ask))
  }
  if(opt.evidence?.length){
   add('L5_context_textbook_grounded');
   blocks.push(...opt.evidence);
  }
  if(opt.check)blocks.push(fence('check_note',opt.check));
  const messages=msg(sections.join('\n\n'),blocks.join('\n\n'),multimodal?src:null);
  return {role,messages,plugins,complex:m.stem_md.length>300||['proof','solution','general','comprehensive'].includes(type)}
 }
 function stream(text){
  const idea=text.match(/"idea"\s*:\s*("(?:[^"\\]|\\.)*")/s);
  let intro='',steps=[];
  if(idea)try{intro=JSON.parse(idea[1])}catch{}
  const marker=/"steps"\s*:\s*\[/g.exec(text);
  if(marker){
   const read=/\s*("(?:[^"\\]|\\.)*")\s*([,\]])/sy;
   read.lastIndex=marker.index+marker[0].length;
   let m;while((m=read.exec(text))){
    try{const item=JSON.parse(m[1]);if(!item.trim())break;steps.push(item)}catch{break}
    if(m[2]===']')break;
   }
  }
  return {idea:intro,steps}
 }
 function result(raw){
  const v=parse(raw),steps=Array.isArray(v.steps)?v.steps.map(s=>typeof s==='string'?s:s?.text||s?.content||''):[];
  if(!steps.length||steps.some(s=>typeof s!=='string'||!s.trim())||!String(v.answer??'').trim())throw Error('返回的步骤不完整，请重试');
  return {idea:v.idea||'',steps,answer:String(v.answer),pitfalls:[v.pitfalls||[]].flat(),method:v.method_summary?.method_name||'',methodSummary:v.method_summary}
 }
 function identity(str){
  let a=2166136261,b=5381;
  for(let i=0;i<str.length;i++){a=Math.imul(a^str.charCodeAt(i),16777619);b=Math.imul(b,33)^str.charCodeAt(i)}
  return (a>>>0).toString(36)+'-'+(b>>>0).toString(36)
 }
 function group(r){
  return groupStepsBySubQuestion((r.steps||[]).map((text,i)=>({text,frozen:true,i})),r.meta?.stem_md).groups.map(g=>{
   let prefix=r.id+':'+(r.revision||1)+':'+g.key;
   const ids=g.items.map(item=>prefix+=':'+identity(item.rawText)),keys=ids.map(k=>'step:'+identity(k));
   return [g.label,g.items.map(v=>v.displayText),g.key,keys]
  });
 }
 function unlocked(r,g,index){
  if(!g)return 0;
  const [label,steps,path,keys]=g;
  if((!r.revision||r.legacyRevision===r.revision)&&progress[r.id+'-'+index]&&!progress['migrated:'+r.id+':'+index]){
   for(const k of keys.slice(0,progress[r.id+'-'+index]))progress[k]=true;
   progress['migrated:'+r.id+':'+index]=true;
   save();
  }
  const n=keys.findIndex(k=>!progress[k]);
  return n<0?steps.length:n
 }
 function feedback(r,g,i,level){
  if(!g||!g[3][i])return;
  const e={stepId:g[3][i],level,path:g[2],step:g[1][i],at:Date.now(),revision:r.revision||1};
  try{window.Learn?.feedback?.(r,e)}catch{}
  if(level==='master'){progress[e.stepId]=true;save()}
 }
 const calls=new Map();
 window.solverRequestEvent=(id,name,info)=>{
  const entry=calls.get(id);
  if(!entry)return;
  let meta=info;
  if(typeof info==='string'&&info.startsWith('{'))try{meta=JSON.parse(info)}catch{}
  entry.log.note(entry.role+' · '+name,{requestId:id,detail:meta})
 };
 function tracked(log,role,body,onpart){
  const req=send(role,body,onpart),id=cancelGroup[cancelGroup.length-1];
  if(log)calls.set(id,{role,log});
  return req.finally(()=>calls.delete(id))
 }
 function eventLog(r,action,withVision=false){
  const now=Date.now(),v=withVision?window.visionTrace:null;
  const start=v?.start&&v.end>=v.start&&now-v.end<300000?v.start:now;
  const log={id:r.id,solveId:r.id,action,start,status:'running',events:[],stem:r.meta?.stem_md||'',attempts:[]};
  if(start!==now){
   log.events.push(...(v.events||[]));
   log.events.push({name:'视觉感知结束',ms:v.end-start,model:v.model,cache:!!v.cached,system:v.system});
   log.events.push({name:'进入求解',ms:now-start})
  }
  const note=(name,extra={})=>{log.events.push({name,ms:Date.now()-start,...extra})};
  function compileLog(c){
   const messages=c.messages.map(({role,content})=>({role,content:Array.isArray(content)?content.map(x=>x.type==='text'?x:{type:'image_url',image_url:{url:'[题图已脱敏]'}}):content}));
   Object.assign(log,{messages,plugins:c.plugins,role:c.role,model:cfg[c.role]});
   log.attempts.push({messages,plugins:c.plugins,role:c.role,model:cfg[c.role],ms:Date.now()-start});
  }
  function flush(status,error){
   if(status){log.status=status;log.elapsed=Date.now()-start}
   if(error)log.error=String(error.message||error);
   try{window.recordSolveTrace?.(log)}catch{}
  }
  return {note,compileLog,flush,log}
 }
 const tokens=t=>new Set(String(t).toLowerCase().match(/[a-z0-9_]+|[\u4e00-\u9fff]{2}|[\u4e00-\u9fff]/g)||[]);
 const yieldFrame=()=>new Promise(resolve=>setTimeout(resolve,0));
 async function ranked(m,hits,data,points,token){
  const query=m.stem_md,q=tokens(query),sem=new Map(hits),out=[],seen=new Set(),qKey=query.replace(/\s+/g,'');
  // Only for lexical matching. Keep the transcription and both model messages intact.
  const terms=points&&m.subject==='math'?qKey.replace(/\\parallel\b|∥|\/\//g,'平行').replace(/\\perp\b|⊥/g,'垂直').replace(/\\angle\b|∠/g,'角').replace(/\\triangle\b|△/g,'三角形'):'';
  let since=performance.now();
  for(const row of data){
   if(performance.now()-since>9){await yieldFrame();if(token!==ticket)return [];since=performance.now()}
   if(!row||!row[0]||!row[3]||seen.has(row[0])||(m.subject&&row[1]!==m.subject)||(m.grade&&row[2]!==m.grade))continue;
   const name=row[3],raw=sem.get(row[0]),lex=tokens(points?[name,row[4],row[5],row[6]].join(' '):name);
   let inter=0;
   for(const word of q)if(lex.has(word))inter++;
   const overlap=inter/Math.max(1,Math.min(q.size,lex.size));
   const direct=points?name.length>=2&&query.includes(name):name.replace(/\s+/g,'')===qKey;
   let score=direct?1:typeof raw==='number'&&raw>=-1&&raw<=1?Math.min(1,.82*((raw+1)/2)+.18*overlap+(overlap>=.20 ? .12 : 0)):0;
   if(inter>=2&&overlap>=.55)score=Math.max(score,.56+.22*overlap);
   if(terms&&!direct){
    const parts=name.replace(/的(?:判定|性质|证明|应用|计算|概念|定义|求法)$/,'').split(/[与及和、的]|(平行|垂直|相交|相似|全等)/).filter(s=>s&&s.length>=2);
    if(new Set(parts).size>=3&&parts.every(s=>terms.includes(s)))score=Math.max(score,.84);
   }
   if(score<(points ? .62 : .55))continue;
   seen.add(row[0]);out.push({row,score,exact:!points&&!m.has_diagram&&score>=.92&&keynums(query)===keynums(name)&&direct})
  }
  return out.sort((a,b)=>b.score-a.score).slice(0,points?3:5)
 }
 function references(p,q){
  const blocks=[];
  if(p.length)blocks.push(fence('reference_exam_points',p.map(({row})=>'- '+row[3]+(row[6]?.length?'（策略：'+[row[6]].flat().join('；')+'）':'')).join('\n')));
  const Q=q.filter(x=>x.score>=.72).slice(0,2);
  if(Q.length)blocks.push(fence('reference_questions',Q.map(({row,exact},i)=>'['+(i+1)+'] 类型：'+(exact?'exact_match（原题锚定）':'variant_fewshot（只借鉴方法，不照抄答案）')+'\n题干：'+row[3].slice(0,400)+(exact?'\n参考标准答案：'+String(row[4]||'').slice(0,240):'')+'\n参考思路：'+String(row[5]||'').slice(0,400)).join('\n\n')));
  return blocks
 }
 // Use normalized LLM1 rectangles for display only. The model always sees the submitted original.
 async function diagrams(src,m,host,persist,id){
  const photos=[];
  if(!host||!src||!Array.isArray(m.boxes)||!m.boxes.length)return;
  try{
   let img=new Image();img.src=src;await img.decode();
   for(let box of m.boxes.slice(0,8)){
    if(!host.isConnected&&!persist)return;
    if(!Array.isArray(box)||box.length!==4||!box.every(x=>Number.isFinite(x)&&x>=0&&x<=1))continue;
    let [x,y,r,b]=box;if(r<=x||b<=y)continue;
    x=Math.max(0,x-.012);r=Math.min(1,r+.012);y=Math.max(0,y-.012);b=Math.min(1,b+.012);
    const w=img.width*(r-x),h=img.height*(b-y),f=Math.min(1,1024/Math.max(w,h));
    if(w<16||h<16)continue;
    let canvas=document.createElement('canvas'),small=document.createElement('canvas');
    const W=canvas.width=Math.ceil(w*f),H=canvas.height=Math.ceil(h*f);
    const g=canvas.getContext('2d'),s=small.getContext('2d');
    g.drawImage(img,img.width*x,img.height*y,w,h,0,0,W,H);
    small.width=Math.max(2,Math.ceil(W/24));small.height=Math.max(2,Math.ceil(H/24));
    s.drawImage(canvas,0,0,small.width,small.height);const orig=g.getImageData(0,0,W,H);
    g.drawImage(small,0,0,W,H);const bg=g.getImageData(0,0,W,H).data;
    for(let i=0;i<bg.length;i+=4){
     const ratio=Math.min(1.55,255/Math.max(1,(bg[i]+bg[i+1]+bg[i+2])/3));
     for(let k=0;k<3;k++)orig.data[i+k]*=ratio
    }
    g.putImageData(orig,0,0);canvas.className='photo';canvas.setAttribute('aria-label','题目配图');if(host.isConnected)host.append(canvas);
    if(persist){
     const file=Phone.savePhoto(id+'000'+photos.length,canvas.toDataURL('image/jpeg',.95).split(',')[1]);
     if(file)photos.push(file)
    }
    await yieldFrame()
   }
   if(persist)persist(photos);
  }catch{}
 }
 function speechParts(text){
  const out=[];
  for(const line of completeSentences(text,true)){
   const plain=toSpeechText(line).trim();
   if(!plain)continue;
   let chars=Array.from(plain);
   while(chars.length){
    let n=Math.min(chars.length,480);
    if(chars.length>480){
     for(let i=479;i>=300;i--)if(/[ ，、，。；：！？\n]/.test(chars[i])){n=i+1;break}
    }
    out.push({display:line,spoken:chars.splice(0,n).join('')})
   }
  }
  return out
 }

 async function exportImage(r,photo){
  if(!window.modernScreenshot){
   await new Promise((done,fail)=>{
    const script=document.createElement('script');script.src='solver-poster.js';script.onload=done;script.onerror=fail;document.head.append(script)
   })
  }
  const stage=document.createElement('div');
  stage.className='sp-poster';
  const cleanImage=photo?source(r):'';
  const caution=draft(r.meta,r);
  stage.innerHTML='<strong>✦ 星奕辅导</strong><h2>题目</h2>'+math(r.meta.stem_md)+(cleanImage?'<img class="photo" src="'+esc(cleanImage)+'">':'')+
   (caution?'<p>'+esc(caution)+'</p>':'')+
   (r.points||[]).map(pill).join('')+(r.idea?'<h2>解题思路</h2>'+math(r.idea):'')+'<h2>详细步骤</h2>'+
   group(r).map(([label,list])=>'<h3>'+esc(label)+'</h3>'+list.map((v,i)=>'<div class="sp-line"><span class="num">'+(i+1)+'</span>'+math(v)+'</div>').join('')).join('')+
   '<h2>最终答案</h2>'+math(r.answer)+(r.pitfalls?.length?'<h2>易错点</h2>'+math([r.pitfalls].flat().join('\n')):'')+
   '<hr><small>本解答由星奕辅导生成，仅供参考学习，请以教材与教师指导为准。</small>';
  const outside=document.createElement('div');outside.style.cssText='position:fixed;top:0;left:-9000px;pointer-events:none';outside.append(stage);document.body.append(outside);
  try{
   await Promise.all([...stage.querySelectorAll('img')].map(i=>i.decode()));
   await document.fonts.ready;
   for(const k of stage.querySelectorAll('.math, .katex-display')){
    if(k.scrollWidth>k.clientWidth+1)stage.style.width=Math.min(1800,stage.offsetWidth+k.scrollWidth-k.clientWidth+10)+'px'
   }
   if([...stage.querySelectorAll('.math,.katex-display')].some(k=>k.scrollWidth>k.clientWidth+2))throw Error('公式太宽，请使用系统打印。');
   if(typeof MobileUI!=='undefined'&&MobileUI.poster&&Phone.sharePng)return await MobileUI.poster(stage);
   if(stage.offsetHeight>8000||stage.offsetHeight*stage.offsetWidth>6000000)throw Error('解答过长，请使用系统打印。');
   const png=await modernScreenshot.domToPng(stage,{scale:2,backgroundColor:'#ffffff',width:stage.offsetWidth,height:stage.offsetHeight});
   if(!png.startsWith('data:image/png;base64,')||png.length<1500)throw Error('未生成有效图片');
   const status=Phone.exportPng(png.split(',')[1]);
   if(status===false)throw Error('请检查存储空间');
  }finally{outside.remove()}
 }
 return {compile,draft,stream,result,group,identity,unlocked,feedback,needsImage,ranked,references,eventLog,tracked,diagrams,speechParts,fence,exportImage}
})();

