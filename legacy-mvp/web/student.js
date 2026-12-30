(()=>{
'use strict';
const {render}=Science;
const subjects=['数学','物理','化学','语文','英语','生物','地理','历史','道德与法治'];
const grades=['一年级','二年级','三年级','四年级','五年级','六年级','七年级','八年级','九年级','高一','高二','高三'];
let options={},data={items:[]},mode='home',generation=0;
let samples=[],sample=0,sampleRequest=0;
let image='',upload=0,asset=null,question=null,session=null,active=null,loading=0;
let reading=false,manual=false,reviewFirst=false,owner=null;
let correction=null;
let readRequest=null,assetRequest=null;
const stages={primary:'小学',junior_high:'初中',high_school:'高中'};
const scope=()=>({subject:$('subject').value,grade:+$('grade').value||null});
const schoolStage=grade=>grade?(grade<7?'primary':grade<10?'junior_high':'high_school'):null;
const localMedia=url=>/^\/api\/illustrations\/[a-f0-9]{40}$/.test(url);
const hasImage=()=>!!(image||question?.media_urls?.some(localMedia));
const directPhoto=()=>!!(options.vision&&image.startsWith('data:')&&!asset&&!$('stem').value.trim());
const label=q=>[stages[q.school_stage],grades[q.grade-1],q.subject,q.question_type].filter(Boolean).join(' · ');
const query=(path,params)=>api(path+'?'+new URLSearchParams(params));
function setup(){
  for(const id of ['subject','bankSubject','graphSubject']){
    if(id!=='subject')$(id).add(new Option('全部学科',''));
    for(const name of subjects)$(id).add(new Option(name,name));
  }
  $('bankGrade').add(new Option('全部年级','0'));
  for(const id of ['grade','bankGrade','starGrade'])grades.forEach((name,i)=>$(id).add(new Option(name,i+1)));
  $('grade').add(new Option('未指定年级',''));
  $('subject').add(new Option('未确定学科',''));
  $('grade').value='11';
}
function select(q){
  const before=scope();
  $('subject').value=subjects.includes(q.subject)?q.subject:'';
  $('grade').value=grades[q.grade-1]?q.grade:'';
  if(mode==='home'&&(before.subject!==$('subject').value||before.grade!==+$('grade').value))refreshSamples();
}
function show(tab,randomExample=false){
  resetBankView();
  if(mode==='practice'){
    session?.cancel?.();
    StepFeedback.clear();
    pointStatus('');
    $('log').replaceChildren();
  }
  mode=tab;generation++;
  if(tab==='home')refreshSamples(randomExample);
  active?.abort();
  for(const id of ['home','practice','bank','stars','graph','library']){
    $(id).hidden=id==='library'?tab!=='book':id!==tab;
  }
  document.querySelectorAll('nav button').forEach(b=>{
    const current=b.dataset.tab===(tab==='practice'?'home':tab);
    b.classList.toggle('active',current);
    if(current)b.setAttribute('aria-current','page');
    else b.removeAttribute('aria-current');
  });
  window.scrollTo(0,0);
}
function updateEntry(){
  const auto=options.vision,canRead=auto&&image.startsWith('data:');
  $('dropHelp').textContent=reviewFirst?'选图后可裁剪或校对':auto?'拖放、粘贴或选图后自动解题':'也可以拖放或粘贴题图';
  $('uploadInfo').textContent=auto?'每次上传一道题':'题库原图可直接匹配，其他图片请手动录题。';
  $('pickTools').hidden=!!image;
  $('reviewFirst').setAttribute('aria-pressed',String(reviewFirst));
  $('reviewFirst').textContent=reviewFirst?'取消预览':'先裁剪或校对';
  $('recognize').hidden=!canRead||!!asset||!!question;
  const empty=!image&&!question&&!$('stem').value.trim();
  $('entry').hidden=!manual&&(empty||!!canRead&&directPhoto());
  $('manual').hidden=!$('entry').hidden;
  $('photoNote').textContent=!auto?'请手动输入题目，或使用匹配的题库题干。':'';
}
$('reviewFirst').onclick=()=>{reviewFirst=!reviewFirst;updateEntry()};
$('manual').onclick=()=>{manual=true;updateEntry();$('stem').focus()};
function savedQuestion(q){
  return data.items.find(i=>i.grade===q.grade&&(q.grade||i.school_stage===q.school_stage)&&i.subject===q.subject&&i.stem===q.stem);
}
function savedState(){
  if(!session)return;
  const q=session.body;
  const found=savedQuestion({...q,stem:session.bookStem||q.stem});
  $('save').textContent=found?($('diagnosis').value!==found.diagnosis?'更新笔记':'已加入错题本'):'＋ 加入错题本';
}
async function load(){
  const n=++loading;
  const results=await Promise.all([api('book'),api('options'),api('me')]);
  if(n!==loading)return;
  [data,options]=results;
  owner=results[2].user?.id||null;
  $('recognize').disabled=reading||!options.vision;
  updateEntry();savedState();
  if(!$('library').hidden)library();
}
function library(){
  const filter=$('filter').value.trim().toLowerCase();
  const items=data.items.filter(r=>[label(r),r.stem,r.diagnosis].join(' ').toLowerCase().includes(filter));
  $('list').replaceChildren();
  if(!items.length) $('list').append(el('p',filter?'未找到对应的错题。':'还没有错题。查看解答时可以加入错题本。','sub'));
  for(const item of items){
    const row=el('div',null,'record'), info=el('div');
    info.append(el('small',label(item)),render(el('strong',null,'math'),item.stem));
    if(item.diagnosis)info.append(el('p',item.diagnosis,'note'));
    if(item.asset_id)info.append(el('small','题图暂存中 · 最长 24 小时'));
    if(item.asset_expired)info.append(el('small','原题图已过期，含图题请重新上传。'));
    row.append(info,btn('查看解答',()=>practice(item),'primary'),
      btn('移除',task(async()=>{
        if(!confirm('移除这道错题并删除相关记录？'))return;
        await api('book/remove',item);await load();
      }),'text'));
    $('list').append(row);
  }
}
$('filter').oninput=library;
$('diagnosis').oninput=savedState;
$('useAdvice').onclick=()=>{
  const note=$('diagnosis'),addition=session?.advice;
  if(!addition||note.value.includes(addition))return;
  const combined=[note.value.trim(),addition].filter(Boolean).join('\n');
  if(combined.length>note.maxLength){toast('笔记空间不足，请精简后再添加。');return}
  note.value=combined;savedState();$('diagnosisAdvice').hidden=true;
};
for(const b of document.querySelectorAll('nav button')) b.onclick=task(async()=>{
  const tab=b.dataset.tab;
  if(tab==='home')return newQuestion();
  if(tab==='bank')return bank();
  if(tab==='stars')return stars();
  if(tab==='graph')return graph();
  show(tab);$('filter').value='';await load();
});
$('add').onclick=newQuestion;
$('retake').onclick=newQuestion;
function newQuestion(){
  // Only the new-question entry discards the draft. Back/proofread keep it.
  show('home',true);
  session=active=correction=null;
  $('stop').onclick=null;
  reviewFirst=false;
  resetImage();
  for(const id of ['stem','questionInput','diagnosis','note'])$(id).value='';
  for(const id of ['original','problem','typeset','log','topic','points','variants',
                    'posterSolution','adviceText','disclaimer'])$(id).replaceChildren();
  for(const id of ['busy','stages','askArea','related','diagnosisAdvice','proofread','toast'])$(id).hidden=true;
  $('original').classList.remove('hasCrops');
  $('posterImage').checked=false;
  $('start').disabled=false;
  edit();
}
function revise(){
  const parent=session?.running||session;
  if(parent?.id)correction={id:parent.id,revision:parent.revision,body:session.body};
  show('home');
  manual=true;updateEntry();
  $('stem').focus();
}
$('back').onclick=$('proofread').onclick=revise;
function showSample(){
  const item=samples[sample];
  if(!item)return;
  if(challengeMode){
    $('grade').value=String(item.grade);
    $('subject').value=item.subject;
    try{localStorage.setItem('starplus.lastExample',item.id)}catch{}
  }
  $('sampleLabel').textContent=label(item);
  const preview=challengeMode
    ? item.stem.replace(/\b([AB])1([BC])\b/g,(_,a,b)=>`$${a}_{1}${b}$`)
    : item.stem;
  render($('example'),preview);
  $('example').scrollTop=0;
  $('sampleMedia').replaceChildren();
  mediaLinks($('sampleMedia'),item);
  $('change').hidden=samples.length<2;
  $('samplePanel').hidden=false;
}
let challengeMode=false;
async function refreshSamples(initial=false){
  const request=++sampleRequest,filter=scope();
  $('samplePanel').hidden=true;
  $('sampleLabel').textContent='';
  $('example').replaceChildren();
  $('sampleMedia').replaceChildren();
  samples=[];sample=0;challengeMode=false;
  try{
    if(initial){
      const items=await api('home-samples').catch(()=>[]);
      if(request!==sampleRequest||mode!=='home')return;
      if(items.length){
        let last;
        try{last=localStorage.getItem('starplus.lastExample')}catch{}
        if(items.length>1&&items[0].id===last)items.push(items.shift());
        samples=items;
        challengeMode=true;
        return showSample();
      }
    }
    if(!filter.grade||!filter.subject)return;
    const result=await query('questions',{...filter,page:1});
    if(request!==sampleRequest||mode!=='home')return;
    if(initial&&filter.grade===11&&filter.subject==='数学'&&!result.items.length){
      $('grade').value='7';
      return refreshSamples();
    }
    samples=result.items.filter(q=>q.id&&q.stem?.trim()&&q.subject===filter.subject&&q.grade===filter.grade);
    showSample();
  }catch{/* The optional example must not block uploads when the catalog is unavailable. */}
}
$('change').onclick=()=>{
  if(!samples.length)return;
  sample=(sample+1)%samples.length;
  showSample();
};
$('use').onclick=()=>{if(samples[sample])return practice(samples[sample])};
$('explore').onclick=task(()=>bank({subject:scope().subject}));

function resetImage(){
  assetRequest?.abort();assetRequest=null;
  readRequest?.abort();readRequest=null;reading=false;
  $('recognize').textContent='识别并校对题目';
  $('recognize').disabled=!options.vision;
  crop.width=crop.height=0;origin=rect=null;
  image='';upload++;asset=null;manual=false;
  $('usePhotoMatch').hidden=true;$('usePhotoMatch').onclick=null;
  $('preview').hidden=$('photoTools').hidden=true;
  $('preview').removeAttribute('src');
  $('photoLabel').hidden=false;$('camera').value=$('photo').value='';
  $('figures').replaceChildren();$('readNote').textContent='';
  updateEntry();
}
let photoPrepare;
function setImage(src){
  photoPrepare=undefined;
  correction=null;resetImage();image=src;
  $('preview').src=src;
  $('preview').hidden=$('photoTools').hidden=false;$('photoLabel').hidden=true;
  $('crop').hidden=!src.startsWith('data:');
  updateEntry();
}
$('removePhoto').onclick=resetImage;
function edit(){
  question=null;
  $('bankMedia').replaceChildren();updateEntry();
  const raw=$('stem').value;
  $('typeset').hidden=!/[$\x60]|\\ce\{|\\\(/.test(raw);
  if(!$('typeset').hidden)render($('typeset'),raw);
}
$('stem').oninput=edit;
$('grade').onchange=$('subject').onchange=()=>{edit();refreshSamples()};
$('clear').onclick=()=>{correction=null;resetImage();$('stem').value='';edit();$('photo').focus()};
// Limit the encoded JPEG, before the JSON transport adds Base64 overhead.
const photoBudget=480*1024;
async function encodePhoto(source,valid,originalBytes=Infinity){
  const width=source.naturalWidth||source.width,height=source.naturalHeight||source.height;
  const longest=Math.max(width,height);
  const canvas=el('canvas');
  const ctx=canvas.getContext('2d');
  if(!ctx||!width||!height)throw Error('无法处理图片，请裁剪后重试。');
  try{
    const sizes=[...new Set([1800,1500,1280].map(limit=>Math.min(limit,longest)))];
    for(const [i,limit] of sizes.entries()){
      const scale=limit/longest;
      const w=Math.max(1,Math.round(width*scale)),h=Math.max(1,Math.round(height*scale));
      canvas.width=w;canvas.height=h;
      ctx.imageSmoothingQuality='high';
      ctx.fillStyle='white';ctx.fillRect(0,0,w,h);
      ctx.drawImage(source,0,0,w,h);
      for(const quality of i===0?[.88,.8,.72]:[.78,.72]){
        const jpeg=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',quality));
        if(!valid())return null;
        if(!jpeg)throw Error('图片压缩失败，请裁剪后重试。');
        // A compact screenshot may grow when converted. Retry at the same
        // resolution, without sacrificing small print just to beat the input.
        if(jpeg.size>originalBytes&&quality>.72)continue;
        if(jpeg.size<=photoBudget||(i===sizes.length-1&&quality===.72)){
          return await new Promise((resolve,reject)=>{
            const reader=new FileReader();
            reader.onload=()=>resolve(reader.result);
            reader.onerror=()=>reject(Error('图片读取失败，请重新选择。'));
            reader.readAsDataURL(jpeg);
          });
        }
      }
    }
  }finally{canvas.width=canvas.height=0}
}
async function pick(file){
  if(!file)return;
  if(!['image/png','image/jpeg','image/webp'].includes(file.type)||file.size>32*1024*1024)throw Error('请选择 32 MB 内的 JPG、PNG 或 WebP 图片。');
  const stamp=++upload,preview=reviewFirst,screen=generation;
  await ready;
  if(stamp!==upload||mode!=='home'||screen!==generation)return;
  const prepareStart=performance.now();
  let img;
  try{
    img=await createImageBitmap(file);
  }catch{
    // Some mobile WebViews only expose the image element decoder.
    const url=URL.createObjectURL(file);
    img=el('img');img.src=url;
    try{await img.decode()}catch{throw Error('无法读取图片，请改用 JPG 或 PNG 格式。')}
    finally{URL.revokeObjectURL(url)}
  }
  const current=()=>stamp===upload&&mode==='home'&&screen===generation;
  let src;
  try{
    if(!current())return;
    src=await encodePhoto(img,current,file.size);
  }finally{img.close?.()}
  if(!current()||!src)return;
  reviewFirst=false;
  setImage(src);photoPrepare=performance.now()-prepareStart;$('stem').value='';edit();
  const token=upload;
  const valid=()=>token===upload&&mode==='home'&&screen===generation;
  let matched=null;
  try{
    const hash=await fileFingerprint(file);
    const id=valid()&&hash&&(await api('photo-index'))[hash];
    if(id&&valid())matched=await api('questions/'+encodeURIComponent(id));
  }catch{/* Missing or stale photo index: continue with recognition. */}
  if(!valid()||$('photoDialog').open||reading||$('stem').value.trim()||manual||asset)return;
  if(matched){
    const useMatch=()=>{
      if(token!==upload||mode!=='home')return;
      if($('stem').value.trim()&&!confirm('用题库题干替换已输入的文字？'))return;
      asset=null;$('figures').replaceChildren();$('readNote').textContent='已匹配题库原图。';
      select(matched);$('stem').value=matched.stem;edit();question=matched;updateEntry();
      $('usePhotoMatch').hidden=true;
    };
    if(preview){
      $('usePhotoMatch').hidden=false;$('usePhotoMatch').onclick=useMatch;
      return;
    }
    useMatch();
  }
  if(preview||(!matched&&!options.vision))return;
  await start();
}
$('camera').onchange=$('photo').onchange=e=>task(()=>pick(e.target.files[0]))();
$('drop').ondragover=e=>e.preventDefault();
$('drop').ondrop=task(e=>pick(e.dataTransfer.files[0]));
document.onpaste=e=>{if(mode==='home'&&e.clipboardData.files.length)task(()=>pick(e.clipboardData.files[0]))(e)};
const crop=$('cropCanvas');
let origin,rect;
$('crop').onclick=()=>{
  const img=$('preview');crop.width=img.naturalWidth;crop.height=img.naturalHeight;
  crop.getContext('2d').drawImage(img,0,0);
  origin=rect=null;$('applyCrop').disabled=true;$('photoDialog').showModal();
};
function position(e){
  const bounds=crop.getBoundingClientRect();
  return [Math.max(0,Math.min(crop.width,(e.clientX-bounds.left)*crop.width/bounds.width)),
    Math.max(0,Math.min(crop.height,(e.clientY-bounds.top)*crop.height/bounds.height))];
}
crop.onpointerdown=e=>{crop.setPointerCapture(e.pointerId);origin=position(e)};
crop.onpointermove=e=>{
  if(!origin)return;
  const [u,v]=position(e),[x,y]=origin,c=crop.getContext('2d');
  rect=[Math.min(x,u),Math.min(y,v),Math.abs(x-u),Math.abs(y-v)].map(Math.round);
  c.drawImage($('preview'),0,0);c.fillStyle='#103d3590';c.fillRect(0,0,crop.width,crop.height);
  c.drawImage($('preview'),...rect,...rect);
  $('applyCrop').disabled=rect[2]<24||rect[3]<24;
};
crop.onlostpointercapture=()=>{origin=null};
$('closePhoto').onclick=()=>$('photoDialog').close();
$('applyCrop').onclick=task(async()=>{
  const stamp=upload,valid=()=>stamp===upload&&$('photoDialog').open;
  const out=el('canvas');out.width=rect[2];out.height=rect[3];
  out.getContext('2d').drawImage($('preview'),...rect,0,0,out.width,out.height);
  const src=await encodePhoto(out,valid);
  if(!valid()||!src)return;
  if(asset?.stem||question)$('stem').value='';
  setImage(src);edit();$('photoDialog').close();
});
function photoNode(src){
  const node=el('img');node.alt='题目配图';node.src=src;node.className='diagram';
  node.onerror=()=>node.replaceWith(el('small','图片已过期或无法显示，请重新上传。'));
  return node;
}
function recognitionIssue(res){
  if(res.is_question===false)return '图片中没有试题，请重新拍摄题目。';
  if(res.is_question===null)return '未能辨认完整试题，请重新拍照、裁剪或补充题干。';
  return '';
}
function showIssue(message){
  manual=true;asset=null;correction=null;
  $('readNote').textContent=message;
  $('figures').replaceChildren();
  updateEntry();toast(message);
}
function perceive(res){
  const stem=res.stem||res.stem_md;
  if(!stem)throw Error('题干不完整，请对照图片补充条件。');
  select(res);$('stem').value=stem;asset=res;
  edit();
  $('usePhotoMatch').hidden=true;
  const crops=(res.cropped_diagrams||[]).filter(u=>/^\/api\/assets\/[\w-]+$/.test(u));
  $('figures').replaceChildren(...crops.map(photoNode));
  $('readNote').textContent=[label(res),'AI 识别，请核对题干与配图。',...(res.uncertain||[])].join('　');
  return crops;
}
$('recognize').onclick=task(async()=>{
  if(reading||$('start').disabled)return;
  if(!options.vision)return;
  const stamp=upload,version=generation,before=$('stem').value;
  const request=readRequest=new AbortController();
  reading=true;$('recognize').textContent='识别中…';
  try{
    const res=await api('read',{image,model_id:options.vision},'POST',request.signal);
    if(stamp!==upload||version!==generation||before!==$('stem').value)return;
    if(recognitionIssue(res))return showIssue(recognitionIssue(res));
    correction=null;
    perceive(res);$('stem').focus();
  }finally{
    if(readRequest===request){
      readRequest=null;reading=false;$('recognize').textContent='识别并校对题目';
    }
  }
});

function pointCard(target,p,showGraph){
  const section=el('section',null,'point');
  section.append(el('h3',p.name),render(el('p'),p.tip));
  if(p.pitfall)section.append(render(el('p',null,'note'),'易错点 · '+p.pitfall));
  if(p.syllabus)section.append(el('small',p.syllabus));
  const actions=el('div',null,'row');
  if(p.code){
    if(showGraph)actions.append(btn('知识星河',task(()=>openConcept(p.code)),'text'));
    else actions.append(btn('考点星空',task(()=>stars([p.code])),'text'));
    actions.append(btn('同考点题目',task(()=>bank(p)),'text'),
      btn('变式推荐',task(async()=>{
        const context=mode==='practice'&&showGraph?session?.body:null;
        const result=await query('variants',{code:p.code,...(context?.school_stage?{school_stage:context.school_stage}:{})});
        const items=result.items.filter(i=>i.stem!==session?.body.stem);
        section.querySelector('.choices')?.remove();
        const list=el('div',null,'choices');
        displayChoices(list,items);section.append(list);
      }),'text'));
  }
  section.append(actions);target.append(section);
}
function displayChoices(target,items){
  target.replaceChildren();
  if(!items.length)target.append(el('p','暂时没有其他推荐题。','sub'));
  for(const [index,item] of items.slice(0,5).entries()){
    const choice=btn('',()=>practice(item),'choice');
    if(target.id==='variants'){
      const number=el('span',String(index+1),'variant-number');
      number.setAttribute('aria-hidden','true');
      choice.append(number,render(el('span',null,'variant-stem'),item.stem));
    }else render(choice,item.stem);
    target.append(choice);
  }
}
function pointStatus(message,pending=false){
  $('pointMessage').textContent=message;
  $('pointStatus').classList.toggle('pending',pending);
  $('pointStatus').hidden=!message;
  $('knowledge').hidden=!$('points').childElementCount;
}
function points(items){
  session.points=items;
  $('points').replaceChildren();
  for(const p of items)pointCard($('points'),p,true);
  pointStatus('');
}
function lock(busy){
  $('busy').hidden=!busy;
  updateBankButtons();
  document.querySelectorAll('#askArea button,#askArea textarea,#partSelect,#log .part-actions button').forEach(b=>b.disabled=busy);
  $('poster').disabled=busy||!session.logs.length;
  $('feedback').disabled=busy||!session.id;
  $('save').disabled=busy;
}
function busyStatus(message,generating=false){
  $('busy').classList.toggle('generating',generating);
  if($('busyLabel').textContent!==message)$('busyLabel').textContent=message;
}
function stage(index,message,generating=false){
  if(message)busyStatus(message,generating);
  const item=$('stages').children[index];
  if(item)item.classList.add('complete');
}
function confirmPerception(s,p){
  const attached=!!p.has_diagram;
  const crops=perceive(p);
  Object.assign(s.body,scope(),{school_stage:p.school_stage||schoolStage(p.grade),
    stem:$('stem').value,question_type:p.question_type||'综合题',
    asset_id:attached?p.asset_id:null,has_diagram:attached
  });
  if(!attached){s.tutor=s.textTutor;s.diagram=null}
  s.textOnly=!attached;
  if(!$('diagnosis').value)$('diagnosis').value=savedQuestion(s.body)?.diagnosis||'';
  $('topic').textContent=label(s.body)+'　·　AI 识别';
  $('proofread').hidden=false;
  $('original').querySelector('small').textContent=attached?'已附题图 · 暂存最多 24 小时':'图片已用于识别 · 解题仅使用文字';
  showCrops(crops);
}
function showCrops(crops){
  $('original').querySelector('.crops')?.remove();
  $('original').classList.toggle('hasCrops',!!crops.length);
  if(crops.length){
    const row=el('div',null,'crops');
    row.append(el('small','从原图提取的配图'),...crops.map(photoNode));
    $('original').append(row);
  }
}
function completeSolution(value){
  if(value?.parts?.length)return value.parts.some(p=>p.status!=='missing')&&
    value.parts.every(p=>p.status==='missing'||completeSolution(p));
  const text=v=>typeof v==='string'&&v.trim().length>0;
  const list=v=>Array.isArray(v)&&v.length>0&&v.every(text);
  return value&&text(value.idea)&&list(value.steps)&&text(value.answer)&&list(value.pitfalls);
}
function verificationLabel(report){
  if(report?.result==='partial')return '已检查部分条件';
  if(report?.result!=='passed')return '未自动验算';
  const scope={parts:'各问答案',arithmetic:'算式',derivative:'导数',domain:'定义域',inequality:'解集',linear:'一次方程',quadratic:'二次方程实根'}[report.scope]||'';
  return scope+(report.corrected?'已更正并验算':'已验算');
}
async function turn(action,photo=null){
  const s=session,initial=action==='solve';
  const target=!initial&&s.questions?.find(q=>q.id===$('partSelect').value);
  const prefix=target?Science.partLabel(target,s.questions.indexOf(target))+' · ':'';
  const startTime=s.startTime||performance.now(),timing={request_id:requestId()};
  s.startTime=null;
  const input=action==='alternative'?'请换一种解法':initial?'':$('questionInput').value.trim();
  if(!initial&&!input){$('questionInput').focus();toast('请写下想追问的问题。');return}
  const stamp=++generation;
  active?.abort();active=new AbortController();
  lock(true);
  busyStatus(photo?'正在识别题图…':'正在生成解答…',!photo);
  let result,warning='',done=null,verification,sid,uncertain=false,issue='',concern='';
  let draft,sections,revision=1,lastSeq=0,cursor='',firstContent=false;
  const controller=active,signal=controller.signal;
  function resetDraft(){
    StepFeedback.dispose(draft?.root);
    draft?.root.remove();
    draft=initial&&s.tree?.length?Science.multiView(s.tree,(id,kind)=>{
      if(session!==s||!$('busy').hidden)return;
      $('partSelect').value=id;
      if(kind==='followup')$('questionInput').focus();
      else task(()=>turn(kind))();
    }):Science.solutionView();
    if(draft.event){
      for(const [part_id,points] of Object.entries(s.partPoints||{}))
        draft.event('part_exam_points',{part_id,points});
      draft.root.querySelectorAll('button:not(.part-nav button)').forEach(b=>b.disabled=true);
    }
    sections={idea:'',steps:[],answer:'',pitfalls:[]};
    draft.root.hidden=!draft.event;$('log').append(draft.root);
    result=verification=null;
  }
  function startTree(tree,common){
    s.tree=tree;
    const {nodes,leaves}=Science.questionIndex(tree);
    s.nodes=nodes;s.questions=leaves;s.common=common||('共 '+leaves.length+' 小问');
    s.partPoints={};s.parents=new Map();
    resetDraft();Object.assign(draft.root.dataset,{solveId:sid,revision});
  }
  function appendPart({section:key,index=0,delta='',phase,step_id}){
    if(!Object.hasOwn(sections,key)||typeof delta!=='string'||!Number.isInteger(index)||index<0||index>200)return;
    if(key==='steps'&&phase==='done'){
      if(!sid||!step_id)return;
      const row=draft.freeze(index,sections.steps[index]);
      if(row)StepFeedback.attach(draft.root,row,{solve_id:sid,revision,step_id,...(target?{part_id:target.id}:{})},index);
      return;
    }
    if(!delta)return;
    const section=sections[key];
    const value=Array.isArray(section)?(section[index]=(section[index]||'')+delta):(sections[key]+=delta);
    draft.root.hidden=false;draft.write(key,index,value,true);
    if(!firstContent&&draft.root.querySelector('.science')?.textContent.trim()){
      firstContent=true;
      visibleTiming('solve.first_content',startTime,timing);
    }
  }
  resetDraft();
  s.cancel=$('stop').onclick=()=>{
    if(done||signal.aborted)return;
    StepFeedback.dispose(draft?.root);
    controller.abort();
    if(sid)task(()=>api('v2/solves/'+encodeURIComponent(sid)+'/cancel',{}))();
  };
  try{
    const payload={...s.body,action:'solve',
      request_id:timing.request_id,
      model_id:s.tutor,diagram_id:s.diagram,embedding_id:s.embedding};
    const parent=initial?s.parent:target?s.parents.get(target.id):s;
    if(parent?.id)Object.assign(payload,{parent_solve_id:parent.id,source_revision:parent.revision,
      intent:initial?'edit':action});
    if(photo)Object.assign(payload,photo);
    if(!initial){
      payload.attempt=input;
      if(target){payload.part_id=target.id;payload.stem=''}
      const history=target?s.logs.filter(l=>l.partId===target.id):s.logs;
      payload.history=history.slice(-6).map(l=>(l.title+'：'+l.text).slice(0,800));
      if(action==='alternative')payload.exclude_methods=[...new Set([
        target&&s.logs[0].solution.parts.find(p=>p.id===target.id)?.idea,
        ...history.filter(l=>l.solution&&!l.followup).map(l=>l.summary)
      ].filter(Boolean).map(x=>x.slice(0,120)))].slice(-8);
    }
    const receive=(ev,p,id)=>{
      if(stamp!==generation||signal.aborted||done)return;
      if(id){
        const frame=id.match(/^([^:]+):(?:(\d+):)?(\d+)$/);
        if(!frame||sid&&frame[1]!==sid)return;
        const seq=Number(frame[3]),version=Number(frame[2]||revision);
        if(!Number.isSafeInteger(seq)||seq<=lastSeq||version<revision)return;
        if(lastSeq&&seq!==lastSeq+1)throw new TypeError('解题内容未接收完整。');
        if(version!==revision&&ev!=='llm_reset'&&ev!=='solve_started')return;
        if(ev==='solve_started'&&frame[1]!==p.solve_id)return;
        lastSeq=seq;cursor=id;
      }
      switch(ev){
      case 'solve_queued':
        busyStatus('已排队，当前第 '+p.position+' 位，请稍候…');
        break;
      case 'solve_admitted':
        busyStatus(photo?'正在识别题图…':'正在生成解答…',!photo);
        break;
      case 'solve_started':
        sid=p.solve_id;revision=p.revision||1;
        s.running={id:sid,revision};
        visibleTiming('solve.first_event',startTime,timing);
        Object.assign(draft.root.dataset,{solveId:sid,revision});
        break;
      case 'perception_done':
        issue=recognitionIssue(p);
        if(issue)break;
        if(photo)confirmPerception(s,p);
        if(initial&&(p.sub_questions?.length>1||p.sub_questions?.[0]?.children?.length)){
          startTree(p.sub_questions,p.common_stem);
        }
        if(initial&&(p.stem_md||p.stem))render($('problem'),s.common||p.stem_md||p.stem);
        visibleTiming('solve.perception',startTime,timing);
        if(initial&&!s.points.length)pointStatus('正在匹配考点…',true);
        stage(0,'正在生成解答…',true);break;
      case 'diagram_ready':{
        const crops=(p.cropped_diagrams||[]).filter(u=>/^\/api\/assets\/[\w-]+$/.test(u));
        if(!crops.length)break;
        $('figures').replaceChildren(...crops.map(photoNode));
        if(asset)asset.cropped_diagrams=crops;
        showCrops(crops);break;
      }
      case 'needs_confirmation':
        issue=issue||recognitionIssue(p);
        concern=Array.isArray(p.uncertain)?p.uncertain.join('　'):'';
        if(photo&&!issue&&(p.stem||p.stem_md))confirmPerception(s,p);
        uncertain=true;break;
      case 'warning':warning=p.message||String(p);break;
      case 'exam_points_ready':
        if(p.length)points(p);
        else if(!s.points.length)pointStatus('暂未匹配到合适的考点');
        stage(1);break;
      case 'related_questions':$('related').hidden=!p.length;displayChoices($('variants'),p);break;
      case 'verification_done':
      case 'verify_done':verification=p;break;
      case 'llm_reset':
        if(p.revision&&p.revision<=revision)break;
        revision=p.revision||revision+1;
        s.running={id:sid,revision};
        resetDraft();Object.assign(draft.root.dataset,{solveId:sid,revision});
        busyStatus('正在重新核对解答…');break;
      case 'part_exam_points':
        if(initial&&s.nodes?.has(p.part_id)){
          s.partPoints[p.part_id]=p.points;
          draft.event(ev,p);
        }
        break;
      case 'part_reset':
        draft.event?.(ev,p,StepFeedback.dispose);
        break;
      case 'part_start':case 'part_idea':case 'part_step':case 'part_answer':case 'part_pitfalls':case 'part_done':
        if(!draft.event||uncertain||issue)break;
        draft.event(ev,p,(row,part)=>StepFeedback.attach(row.closest('.solution'),row,{
          solve_id:sid,revision,step_id:part.step_id,part_id:part.part_id
        },part.index));
        if(!firstContent&&ev!=='part_start'){
          firstContent=true;visibleTiming('solve.first_content',startTime,timing);
        }
        if(ev==='part_start'&&s.nodes?.has(p.part_id))stage(2,'正在解答'+s.nodes.get(p.part_id).pathLabel+'…',true);
        break;
      case 'llm_chunk':
        if(uncertain||issue||p.revision&&p.revision!==revision)break;
        // A saved solution may arrive without a preceding tree in perception_done.
        if(initial&&!draft.event&&p.solution?.parts?.length){
          const tree=p.solution.sub_questions;
          startTree(tree?.length?tree:p.solution.parts,p.common_stem||p.solution.common_stem);
        }
        // Published legacy entries can still return a single flat explanation.
        if(draft.event&&p.solution&&!p.solution.parts?.length){
          s.tree=s.nodes=s.questions=s.common=undefined;
          resetDraft();Object.assign(draft.root.dataset,{solveId:sid,revision});
        }
        if(!draft.event)appendPart(p);
        if(p.solution||p.status||p.message)result=p;
        if(p.status==='solved'&&verification?.result!=='failed'&&completeSolution(p.solution)){
          draft.finish(p.solution,'');
          draft.root.hidden=false;
          if(!firstContent){
            firstContent=true;
            visibleTiming('solve.first_content',startTime,timing);
          }
          visibleTiming('solve.complete_answer',startTime,timing);
          stage(2,'正在完成本题…');
          break;
        }
        if(p.delta)stage(2,'正在生成解答…',true);
        else stage(2,'正在核对解答…');
        break;
      case 'solve_done':
        done={...p,status:p.status||p.state};
        if(!s.points.length){
          const incomplete=['timeout','cancelled','unavailable'].includes(p.retrieval_status);
          pointStatus(incomplete?'考点匹配未完成':'暂未匹配到合适的考点');
        }
        break;
      }
    };
    const endpoint=s.textOnly?'v2/solve/text/stream':'v2/solve/stream';
    const postStart=performance.now();
    timing.postStart=postStart;
    for(let i=0;i<2&&!done;i++){
      try{
        const res=await api(endpoint,payload,'POST',signal,cursor);
        await readEvents(res,receive);
      }catch(err){
        if(signal.aborted||i||!(err instanceof TypeError))throw err;
      }
      if(stamp!==generation)return;
      if(!done&&!i){
        if(!cursor){resetDraft();revision=1}
        busyStatus('连接中断，正在恢复本次解答…');
        await new Promise(resolve=>setTimeout(resolve,500));
      }
    }
    if(stamp!==generation)return;
    if(signal.aborted)throw signal.reason;
    if(done&&sid){
      const {first_event,perception,first_content,complete_answer}=timing;
      api('v2/solves/'+encodeURIComponent(sid)+'/timings',{
        photo_prepare:photo?photoPrepare:undefined,first_event,perception,first_content,complete_answer,
        stream_end:performance.now()-postStart
      }).catch(()=>{});
    }
    const state=done?.state||done?.status;
    if(issue||state==='non_question'){
      show('home');showIssue(issue||recognitionIssue({is_question:false}));return;
    }
    if(uncertain||state==='needs_confirmation'){
      if(sid)correction={id:sid,revision,body:s.body};
      show('home');$('stem').focus();
      if(concern)$('readNote').textContent=concern;
      toast(concern||'请对照原图核对标记的疑点，再开始解题。');
      return;
    }
    if(!done||['cancelled','failed','invalid'].includes(done.status))throw Error(warning||'解题中断，请重试。');
    stage(2);$('stages').hidden=true;
    if(warning)toast(warning);
    const solution=result?.solution;
    const failed=verification?.result==='failed';
    if(failed||done.status!=='solved'||result?.status==='unavailable'||!completeSolution(solution)){
      const message=failed?'答案未通过验算，请核对原题条件。':
        result?.status==='unavailable'&&result.message||warning||'暂时无法得到完整解答，请核对题目后重试。';
      if(!initial){toast(message);return}
      const error=el('div',message,'note');error.id='unavailable';
      error.append(btn('修改题目',()=>$('back').click(),'text'),btn('再试一次',task(start),'text'));
      $('log').append(error);
      return;
    }
    const verified=verificationLabel(verification);
    const method=result.method||solution.method;
    const summary=([method?.name,method?.basis,method?.transformation].filter(Boolean).join(' · ')||solution.idea).slice(0,120);
    const number=s.logs.filter(l=>l.solution&&!l.followup).length+1;
    const heading=prefix+(action==='followup'?'追问解答':'解法 '+number+(method?.name?' · '+method.name:''));
    const title=[heading,result.source,verified].filter(Boolean).join(' · ');
    draft.finish(solution,title);
    s.id=done.solve_id||sid;s.revision=revision;
    if(initial&&s.questions){
      const options=[];
      for(const [n,q] of s.questions.entries()){
        if(solution.parts.find(x=>x.id===q.id)?.status!=='solved')continue;
        s.parents.set(q.id,{id:s.id,revision});
        options.push(new Option(Science.partLabel(q,n),q.id));
      }
      $('partSelect').replaceChildren(...options);
      $('partTarget').hidden=false;
    }else if(target)s.parents.set(target.id,{id:s.id,revision});
    if(initial&&!s.body.question_id&&!result.partial&&!solution.parts?.some(p=>p.status==='missing'))s.bankSolve=s.id;
    if(!target)s.body.stem=result?.stem||s.body.stem;
    if(!target)s.bookStem=result?.book_stem||s.body.stem;
    if(!$('diagnosis').value)$('diagnosis').value=savedQuestion({...s.body,stem:s.bookStem})?.diagnosis||'';
    render($('problem'),s.common||s.body.stem);
    if(!initial){
      const prior=$('solution');
      if(prior){
        prior.removeAttribute('id');
        for(const child of prior.querySelectorAll('#idea,#steps,#finalAnswer,#pitfalls'))child.removeAttribute('id');
      }
      const mine=render(el('div',null,'entry mine'),input);
      $('log').insertBefore(mine,draft.root);
      s.logs.push({title:'我的追问',text:input,partId:target?.id});
      if(action==='followup')$('questionInput').value='';
    }
    draft.root.prepend(el('div',heading,'solution-method'));
    draft.activate();draft.root.hidden=false;
    s.logs.push({title,solution,summary,points:s.points,followup:action==='followup',
      partId:target?.id,questions:s.tree,partPoints:s.partPoints,
      text:[solution.idea,...solution.steps,solution.answer,...solution.pitfalls].join('\n')});
    $('posterSolution').add(new Option(heading,s.logs.length-1));
    $('posterSolution').value=String(s.logs.length-1);
    $('posterMethod').hidden=$('posterSolution').length<2;
    $('askArea').hidden=false;
    const advice=solution.pitfalls[0];
    if(advice){
      s.advice=advice.slice(0,180);
      render($('adviceText'),'易错点 · '+s.advice);
      $('diagnosisAdvice').hidden=false;
    }
    if(!initial)draft.root.scrollIntoView({block:'start'});
    draft=null;
  }catch(e){
    if(stamp!==generation)return;
    if(initial)show('home');
    if(e.name==='AbortError')toast('已停止解题。');
    else throw e;
  }finally{
    s.cancel=null;s.running=null;
    StepFeedback.dispose(draft?.root);
    draft?.root.remove();
    if(s===session){lock(false);$('stop').disabled=false;savedState()}
  }
}
function needsPicture(stem){
  if(!hasImage())return false;
  if(typeof asset?.has_diagram==='boolean'&&stem===(asset.stem||asset.stem_md))return asset.has_diagram;
  return !!(asset?.has_diagram||asset?.cropped_diagrams?.length||
    (asset?.asset_id&&asset.has_diagram==null)||question?.media_urls?.some(localMedia)||
    /如图|见图|下图|上图|右图|左图|图中|图示|图所示|图[甲乙丙丁\d]|下表|如表|表中|电路图|受力图/.test(stem));
}
async function start(){
  const startTime=performance.now();
  await ready;
  if(reading&&mode==='home'&&image)throw Error('正在识别，请先核对识别结果。');
  const stem=$('stem').value.trim();
  const direct=directPhoto();
  if(!stem&&!direct)throw Error('请先录入题干。');
  const stamp=generation,version=upload;
  const attach=direct||needsPicture(stem);
  const diagram=attach?options.diagram||null:null;
  const coach=options.coach||null;
  const tutor=diagram||coach,embedding=options.embedding||null;
  const photo=direct?{image,vision_id:options.vision,model_id:coach}:null;
  const parent=!direct&&correction?correction:null;
  const selected=scope();
  const body=direct?{}:{...selected,stem,question_id:question?.id||question?.question_id||null,
    school_stage:schoolStage(selected.grade)||asset?.school_stage||question?.school_stage||parent?.body.school_stage||null,
    question_type:question?.question_type||asset?.question_type||parent?.body.question_type||'综合题',
    asset_id:attach?(asset?.asset_id??null):null,has_diagram:attach};
  if(!direct&&attach&&tutor&&image&&!body.asset_id&&!question?.media_urls?.some(localMedia)){
    assetRequest?.abort();
    assetRequest=new AbortController();
    const uploaded=await api('v2/assets',{image},'POST',assetRequest.signal);
    if(stamp!==generation||version!==upload||stem!==$('stem').value.trim())return;
    asset=uploaded;body.asset_id=asset.asset_id;
  }
  show('practice');
  session={body,tutor,diagram,textTutor:coach,embedding,id:null,logs:[],points:[],parent,startTime,
    textOnly:!attach&&!!(asset||parent)};
  $('topic').textContent=label(body);
  $('questionInput').value='';$('diagnosis').value=question?.diagnosis||savedQuestion(body)?.diagnosis||'';
  $('diagnosisAdvice').hidden=true;
  $('log').replaceChildren();$('original').replaceChildren();$('related').hidden=true;
  $('original').classList.remove('hasCrops');
  $('stages').hidden=!direct;
  for(const step of $('stages').children)step.classList.remove('complete');
  $('partTarget').hidden=true;$('partSelect').replaceChildren();
  $('posterOption').hidden=!hasImage();$('posterImage').checked=false;
  $('posterSolution').replaceChildren();$('posterMethod').hidden=true;
  $('proofread').hidden=!asset?.stem;
  if(image){
    $('original').append(photoNode(image),el('small',attach?'已附题图 · 暂存最多 24 小时':'仅供对照 · 解题使用文字'));
  }
  if(!image)mediaLinks($('original'),question);
  $('disclaimer').textContent=tutor?'AI 解答可能有误，请结合原题核对。':'';
  $('askArea').hidden=true;points([]);
  render($('problem'),stem);await turn('solve',photo);
}
async function practice(item){
  correction=null;
  const id=item.question_id||item.id;
  if(id&&!item.media_urls){
    const stamp=++generation;
    try{
      const q=await api('questions/'+encodeURIComponent(id));
      if(q.stem===item.stem&&q.subject===item.subject&&q.grade===item.grade)item={...q,...item};
    }catch{toast('题库配图不可用，请核对题干是否完整。')}
    if(stamp!==generation)return;
  }
  resetImage();select(item);
  if(item.asset_id){setImage('/api/assets/'+encodeURIComponent(item.asset_id));asset=item}
  $('stem').value=item.stem;edit();question=item;
  mediaLinks($('bankMedia'),item);updateEntry();
  return task(start)();
}
$('start').onclick=task(()=>{
  if(!image&&$('entry').hidden)return $('photo').click();
  return start();
});
$('questionInput').onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing&&!e.shiftKey){e.preventDefault();$('followup').click()}};
$('stem').onkeydown=e=>{if(e.key==='Enter'&&e.ctrlKey&&!e.isComposing)$('start').click()};
for(const action of ['followup','alternative'])$(action).onclick=()=>task(()=>turn(action))();
$('save').onclick=task(async()=>{
  const s=session;
  const saved=await api('book/save',{...s.body,diagnosis:$('diagnosis').value});
  s.bookStem=saved.stem||s.bookStem;
  await load();toast('已保存至我的错题。');
});
$('feedback').onclick=()=>{$('note').value='';$('feedbackDialog').showModal()};
$('cancel').onclick=()=>$('feedbackDialog').close();
$('send').onclick=task(async()=>{
  $('feedbackDialog').close();
  await api('v2/solves/'+encodeURIComponent(session.id)+'/feedback',{category:$('category').value,note:$('note').value});
  toast('已提交反馈。');
});
$('poster').onclick=task(()=>{
  const images=$('posterImage').checked?(image?[image]:(question?.media_urls||[]).filter(localMedia)):[];
  const selected=session.logs[Number($('posterSolution').value)];
  if(selected?.solution)return Science.poster(selected.solution.parts&&session.common||session.body.stem,selected.points,[selected],images);
});


function mediaLinks(target,item){
  for(const [i,url] of (item?.media_urls||[]).entries()){
    if(localMedia(url)){
      target.append(photoNode(url));
      continue;
    }
    if(!/^https:\/\//i.test(url))continue;
    const link=el('a','查看配图 '+(i+1)+'（外部网站）↗','text');
    link.href=url;link.rel='noreferrer noopener';link.target='_blank';target.append(link);
  }
}
// A private snapshot always uses the initial solution, never a later conversation.
const myPath='v2/my-questions';
const stateText={private:'仅自己可见',pending:'审核中',published:'已发布',linked:'已关联公共题库',rejected:'已退回'};
let myPage=1, myItem=null, submitTarget=null;
function resetBankView(){
  if($('submitDialog').open)$('submitDialog').close();
  myItem=submitTarget=null;
  $('myContent').replaceChildren();
  $('myResults').replaceChildren();
  $('myKeyword').value='';
  $('publicShelf').hidden=false;
  $('myShelf').hidden=true;
  $('publicTab').setAttribute('aria-pressed','true');
  $('personalTab').setAttribute('aria-pressed','false');
}
function submissionState(node,item){
  const status=item?.status||'private';
  node.disabled=!['private','rejected'].includes(status);
  node.textContent=node.disabled?stateText[status]||'已投稿':status==='rejected'?'重新投稿':'投稿公共题库';
}
function updateBankButtons(){
  const s=session,save=$('savePersonal'),submit=$('submitPublic');
  save.hidden=submit.hidden=mode!=='practice'||!s?.bankSolve;
  if(save.hidden)return;
  const busy=!$('busy').hidden||s.saving;
  save.disabled=!!busy;
  save.title=owner?'按账号保存':'本机访客共用题库，登录后按账号保存';
  save.textContent=s.savedItem?'查看我的题目':s.saving?'保存中…':'＋ 加入我的题库';
  submissionState(submit,s.savedItem);
  if(busy)submit.disabled=true;
}
async function saveSnapshot(s){
  if(!s.savedItem)s.savedItem=await api(myPath+'/'+encodeURIComponent(s.bankSolve),{});
  return s.savedItem;
}
$('savePersonal').onclick=async()=>{
  const s=session;
  if(!s?.bankSolve||s.saving)return;
  if(s.savedItem)return openMyShelf(s.savedItem.id);
  s.saving=true;updateBankButtons();
  try{
    await saveSnapshot(s);
    if(session===s&&mode==='practice')toast(owner?'已保存到我的题库。':'已保存到我的题库，本机访客共用。');
  }catch(e){toast(e.message)}
  finally{s.saving=false;updateBankButtons()}
};
function askSubmission(s,item){
  submitTarget={s,item};
  $('submitNote').textContent=(item?'提交后由管理员审核。':'将先保存到我的题库，再提交原题和首份解答供管理员审核。')+
    (owner?'':'本机访客共用此题库。');
  $('submitDialog').showModal();
}
$('submitPublic').onclick=()=>askSubmission(session,session.savedItem);
$('detailSubmit').onclick=()=>askSubmission(null,myItem);
$('cancelSubmit').onclick=()=>$('submitDialog').close();
$('confirmSubmit').onclick=async()=>{
  if(!submitTarget)return;
  const {s,item}=submitTarget,stamp=generation;
  submitTarget=null;
  $('submitDialog').close();
  if(s){s.saving=true;updateBankButtons()}
  else $('detailSubmit').disabled=true;
  try{
    const saved=item||await saveSnapshot(s);
    if(stamp!==generation)return;
    // A submission id is not a personal question id.
    const reply=await api(myPath+'/'+encodeURIComponent(saved.id)+'/submit',{});
    Object.assign(saved,{status:reply.status,question_id:reply.question_id,reason:reply.reason});
    if(stamp!==generation)return;
    if(myItem===saved)showMyItem(saved);
    toast(stateText[reply.status]||'已提交审核');
  }catch(e){
    if(stamp===generation)toast((!item&&s?.savedItem?'个人题库已保存。':'')+e.message);
  }finally{
    if(s){s.saving=false;updateBankButtons()}
    else if(myItem===item)submissionState($('detailSubmit'),item);
  }
};
function showMyItem(item){
  myItem=item;
  $('myList').hidden=true;
  $('myDetail').hidden=false;
  submissionState($('detailSubmit'),item);
  const body=$('myContent');
  body.replaceChildren(el('small',[label(item),!owner&&item.status==='private'?'本机访客可见':stateText[item.status]].filter(Boolean).join(' · ')));
  if(item.reason&&item.status==='rejected')body.append(el('p','退回原因：'+item.reason,'note'));
  const intro=item.solution.parts?.length?item.common_stem||('共 '+item.solution.parts.length+' 小问'):item.stem;
  body.append(render(el('div',null,'equation'),intro));
  for(const src of item.media_urls||[]){
    if(typeof src!=='string'||!src.startsWith('/api/')||new URL(src,location.href).origin!==location.origin)continue;
    const image=el('img');
    image.alt='已保存的题图';image.src=src;
    image.onerror=()=>image.replaceWith(el('small','题图暂时无法显示。'));
    body.append(image);
  }
  if(item.points?.length){
    body.append(el('h3','相关考点'));
    for(const p of item.points)pointCard(body,p,false);
  }
  const tree=item.solution.sub_questions?.length?item.solution.sub_questions:item.sub_questions;
  const view=item.solution.parts?.length?Science.multiView(tree?.length?tree:item.solution.parts):Science.solutionView();
  for(const [part_id,points] of Object.entries(item.part_points||{}))
    view.event?.('part_exam_points',{part_id,points});
  body.append(view.finish(item.solution,'已保存的解答'));
  window.scrollTo(0,0);
}
async function myDetail(id){
  const stamp=++generation;
  try{
    const item=await api(myPath+'/'+encodeURIComponent(id));
    if(stamp===generation)showMyItem(item);
  }catch(e){if(stamp===generation){toast(e.message);await searchMine(myPage)}}
}
async function searchMine(n){
  const stamp=++generation,rows=$('myResults');
  myItem=null;
  $('myContent').replaceChildren();
  $('myDetail').hidden=true;
  $('myList').hidden=false;
  $('myPrev').disabled=$('myNext').disabled=true;
  $('myPage').textContent='';
  rows.textContent='正在查询…';
  const q=$('myKeyword').value.trim();
  try{
    const r=await query(myPath,{page:n,q});
    if(stamp!==generation)return;
    rows.replaceChildren();
    myPage=n;
    for(const item of r.items){
      const row=el('div',null,'record'),desc=el('div');
      desc.append(el('small',[label(item),!owner&&item.status==='private'?'本机访客可见':stateText[item.status]].filter(Boolean).join(' · ')),render(el('p'),item.stem));
      row.append(desc,btn('查看解答',()=>myDetail(item.id),'quiet'));
      rows.append(row);
    }
    if(!r.items.length)rows.textContent=q?'没有匹配的题目。':'拍照解题后，点击「加入我的题库」即可在这里查看。';
    $('myPage').textContent='第 '+n+' 页　共 '+r.total+' 题';
    $('myPrev').disabled=n===1;
    $('myNext').disabled=n*20>=r.total;
  }catch(e){if(stamp===generation)rows.textContent=e.message}
}
function openMyShelf(id){
  show('bank');
  $('guestBank').hidden=!!owner;
  $('publicShelf').hidden=true;
  $('myShelf').hidden=false;
  $('publicTab').setAttribute('aria-pressed','false');
  $('personalTab').setAttribute('aria-pressed','true');
  myPage=1;
  return id?myDetail(id):searchMine(1);
}
$('publicTab').onclick=task(()=>bank());
$('personalTab').onclick=()=>openMyShelf();
$('mySearch').onsubmit=task(()=>searchMine(1));
$('myPrev').onclick=()=>searchMine(myPage-1);
$('myNext').onclick=()=>searchMine(myPage+1);
$('myBack').onclick=()=>searchMine(myPage);
let code='',page=1;
async function bank(p={}){
  show('bank');code=p.code||'';
  $('bankSubject').value=p.subject||'';$('bankGrade').value=p.grade||0;$('keyword').value='';
  $('scope').hidden=!code;$('scope').textContent=(p.name||code)+'　× 清除考点';
  await search(1);
}
async function search(n){
  const stamp=++generation;
  $('results').textContent='正在查询…';
  const r=await query('questions',{subject:$('bankSubject').value,grade:$('bankGrade').value,code,q:$('keyword').value.trim(),page:n});
  if(stamp!==generation)return;
  page=n;$('results').replaceChildren();
  for(const item of r.items){
    const row=el('div',null,'record'),desc=el('div');
    desc.append(el('small',label(item)+'　难度 '+item.difficulty),render(el('p'),item.stem));
    mediaLinks(desc,item);
    row.append(desc);
    if(item.codes?.length)row.append(btn('关联考点',task(()=>stars(item.codes)),'text'));
    row.append(btn('查看解答',()=>practice(item),'primary'));$('results').append(row);
  }
  if(!r.items.length)$('results').append(el('p','没有匹配的题目，试试其他年级或学科。','sub'),btn('查看全部题目',task(()=>bank())));
  $('page').textContent='第 '+page+' 页　共 '+r.total+' 题';
  $('prev').disabled=page===1;$('nextPage').disabled=page*20>=r.total;
}
$('prev').onclick=()=>task(()=>search(page-1))();
$('nextPage').onclick=()=>task(()=>search(page+1))();
$('query').onsubmit=task(()=>search(1));
$('bankGrade').onchange=$('bankSubject').onchange=()=>task(()=>search(1))();
$('scope').onclick=task(()=>bank());
function openConcept(code){
  $('findNode').value='';
  return graph(code);
}

// Subject icons are decorative. Only the knowledge view draws actual relationships.
const constellations=[
  '5,32 21,12 37,24 48,6 62,30 37,24','6,12 16,34 32,16 49,25 62,7',
  '7,30 24,6 36,29 53,12 60,33','5,14 20,30 35,8 53,32 63,20',
  '4,28 17,12 37,17 51,6 60,26 37,17','5,9 21,26 38,11 47,31 62,18',
  '7,29 21,7 34,23 49,16 60,32','7,8 18,28 30,17 47,31 58,9 30,17',
  '5,30 17,15 34,27 46,8 61,22'
];
let starItems=[],starSubject='',starPage=1,linkedPoints=null;
const starLimit=12,starOrder=new Intl.Collator('zh-CN',{numeric:true});
function drawStars(){
  const word=$('starQuery').value.trim().toLowerCase(),grade=Number($('starGrade').value);
  const filtered=starItems.filter(p=>(!grade||p.grade===grade)&&
    (!word||[p.name,p.topic,p.chapter].join(' ').toLowerCase().includes(word)));
  const counts=new Map();
  for(const p of filtered)counts.set(p.subject,(counts.get(p.subject)||0)+1);
  for(const b of $('starSky').children){
    b.setAttribute('aria-pressed',String(starSubject===b.dataset.subject));
    b.querySelector('small').textContent=(counts.get(b.dataset.subject)||0)+' 个';
  }
  const items=linkedPoints?filtered.filter(p=>linkedPoints.has(p.code)):
    starSubject?filtered.filter(p=>p.subject===starSubject):filtered;
  const pages=Math.ceil(items.length/starLimit);
  starPage=Math.max(1,Math.min(starPage,pages));
  $('starTitle').textContent=linkedPoints?'关联考点':[grade?grades[grade-1]:'',starSubject||'全部考点'].filter(Boolean).join(' · ');
  $('starCount').textContent='共 '+items.length+' 个考点';
  $('starPager').hidden=pages<2;
  $('starPage').textContent=starPage+' / '+pages;
  $('starPrev').disabled=starPage===1;
  $('starNext').disabled=starPage>=pages;
  const list=$('starList');
  list.replaceChildren();
  if(!items.length)list.append(el('p','没有找到考点，试试其他学科、年级或关键词。','card'));
  for(const p of items.slice((starPage-1)*starLimit,starPage*starLimit)){
    const card=el('article',null,'card');
    card.append(el('small',[p.subject,grades[p.grade-1],p.chapter||p.topic].filter(Boolean).join(' · ')));
    pointCard(card,p,true);
    list.append(card);
  }
}
function filterStars(){
  linkedPoints=null;
  starPage=1;
  drawStars();
}
subjects.forEach((name,i)=>{
  const b=btn('',()=>{
    starSubject=starSubject===name?'':name;
    filterStars();
  },'constellation');
  b.dataset.subject=name;
  const coords=constellations[i];
  b.innerHTML='<svg aria-hidden="true" viewBox="0 0 68 40"><polyline points="'+coords+'"/>'+
    [...new Set(coords.split(' '))].map((pair,j)=>{
      const [x,y]=pair.split(',');
      return '<circle cx="'+x+'" cy="'+y+'" r="'+(j===2?3.1:1.8)+'"/>';
    }).join('')+'</svg>';
  b.append(el('span',name),el('small',''));
  $('starSky').append(b);
});
$('starQuery').oninput=filterStars;
$('starGrade').onchange=filterStars;
$('starReset').onclick=()=>{
  starSubject='';$('starGrade').value='';$('starQuery').value='';
  filterStars();
};
for(const [id,step] of [['starPrev',-1],['starNext',1]]){
  $(id).onclick=()=>{
    starPage+=step;
    drawStars();
    $('starTitle').scrollIntoView({block:'start'});
  };
}
async function stars(codes=null){
  if(codes?.length){
    linkedPoints=new Set(codes);
    starSubject='';starPage=1;
    $('starGrade').value='';$('starQuery').value='';
  }else if(linkedPoints){
    linkedPoints=null;starPage=1;
  }
  show('stars');
  const stamp=generation;
  $('starCount').textContent='正在读取考点…';
  $('starList').replaceChildren();
  $('starPager').hidden=true;
  try{
    const r=await api('graph');
    if(stamp!==generation)return;
    starItems=r.points.sort((a,b)=>a.grade-b.grade||subjects.indexOf(a.subject)-subjects.indexOf(b.subject)||
      starOrder.compare(a.chapter||'',b.chapter||'')||a.name.localeCompare(b.name,'zh-CN'));
    drawStars();
  }catch(error){
    if(stamp===generation)$('starCount').textContent='读取失败，请重新打开考点星空。';
    throw error;
  }
}
async function graph(code=''){
  show('graph');const stamp=generation;
  $('nodes').replaceChildren();$('concepts').replaceChildren();$('path').textContent='正在读取图谱…';
  let r=await query('graph',{code});
  if(stamp!==generation)return;
  const nodes=[...r.nodes];
  const mapped=new Set(nodes.flatMap(n=>n.codes));
  for(const p of r.points)if(!mapped.has(p.code))nodes.push({...p,codes:[p.code]});
  const linked=code?nodes.filter(n=>n.codes.includes(code)):[];
  const selected=nodes.find(n=>n.code===code)||linked[0];
  // A shared exam point can lead to several distinct prerequisite paths.
  if(linked.length>1&&selected.code!==code){
    r=await query('graph',{code:selected.code});
    if(stamp!==generation)return;
  }
  if(selected)$('graphSubject').value=selected.subject;
  const visible=nodes.filter(n=>!$('graphSubject').value||n.subject===$('graphSubject').value);
  const current=selected||visible[0];
  $('path').replaceChildren();
  if(!current){$('path').textContent='这个学科暂时没有已发布的知识点。';return}
  if(!code)return graph(current.code);
  function index(){
    $('nodes').replaceChildren();
    const word=$('findNode').value.trim().toLowerCase();
    const matches=visible.filter(n=>n.name.toLowerCase().includes(word));
    if(matches.includes(current))matches.unshift(...matches.splice(matches.indexOf(current),1));
    function more(start){
      for(const n of matches.slice(start,start+80)){
        $('nodes').append(btn(n.name+' · '+grades[n.grade-1],task(()=>graph(n.code)),n===current?'primary':'quiet'));
      }
      if(matches.length>start+80){
        const next=btn('查看更多知识点',()=>{next.remove();more(start+80)},'text');
        $('nodes').append(next);
      }
    }
    more(0);
    if(!$('nodes').children.length)$('nodes').append(el('small','未找到相关知识点。'));
  }
  $('findNode').oninput=index;index();
  function branch(title,items){
    if(!items.length)return;
    const row=el('div',null,'row');
    for(const item of items)row.append(btn(item.name,task(()=>graph(item.code))));
    $('path').append(el('small',title),row);
  }
  if(linked.length>1)branch('同一考点还关联',linked.filter(n=>n!==current));
  for(let d=3;d>0;--d)branch('前置知识 · 第 '+d+' 层 ↓',r.prerequisites.filter(p=>p.depth===d));
  $('path').append(el('small',label(current)+' · 当前知识点'),el('h2',current.name));
  const next=[],peers=[];
  for(const edge of r.edges){
    const adjacent=edge.source===current.code?edge.target:edge.target===current.code?edge.source:null;
    const node=nodes.find(n=>n.code===adjacent);
    if(!node)continue;
    if(edge.relation==='related')peers.push(node);
    else if(edge.source===current.code)next.push(node);
  }
  branch('↓ 后续知识',next);branch('关联知识',peers);
  const cards=r.points.filter(p=>current.codes.includes(p.code));
  cards.sort((a,b)=>Number(b.code===code)-Number(a.code===code));
  for(const p of cards)pointCard($('concepts'),p,false);
}
$('graphSubject').onchange=()=>{$('findNode').value='';task(()=>graph())()};
setup();
const ready=task(load)();
ready.then(()=>refreshSamples(true));
})();
