function partEditor(container,q,graph,scope){
  const answer=q.structured_solution||q.solution;
  const parts=answer?.parts;
  container.replaceChildren();
  if(!parts?.length){container.hidden=true;return null}
  container.hidden=false;
  function field(parent,label,val){
    const line=el('label',label),control=el('textarea');
    control.rows=3;control.value=val||'';
    line.append(control);parent.append(line);return control;
  }
  const common=field(container,'公共题干',q.common_stem);
  const stage=g=>g<=6?1:g<=9?2:3;
  const answers=new Map(parts.map(p=>[p.id,p]));
  const editors=new Map();
  function mount(meta,path){
    const box=el('fieldset'),group=!!meta.children?.length;
    const label=[...path,meta.number].join(' › ');
    box.dataset.partId=meta.id;
    box.append(el('legend',label+' · '+(group?'共用条件':meta.type)));
    container.append(box);
    const content=field(box,group?'下列小问共用的条件':'本问题干',meta.content);
    const p=answers.get(meta.id);
    let readSolution;
    if(!group){
      const idea=field(box,'思路',p.idea),
        steps=field(box,'步骤（空行分隔）',p.steps.join('\n\n')),result=field(box,'答案或证明结论',p.answer),
        pitfalls=field(box,'易错点（空行分隔）',p.pitfalls.join('\n\n'));
      readSolution=()=>({...p,idea:idea.value.trim(),steps:split(steps,p.steps),
        answer:result.value.trim(),pitfalls:split(pitfalls,p.pitfalls)});
    }
    const points=el('details'),choices=el('div',null,'choices'),filter=el('input');
    const selected=new Set(q.part_codes?.[meta.id]||[]);
    filter.type='search';filter.placeholder='按名称或编码搜索';
    const summary=el('summary');points.append(summary,filter,choices);box.append(points);
    function update(){
      const {subject,grade}=scope();
      const available=graph.points.filter(x=>x.subject===subject&&(!grade||stage(x.grade)===stage(grade)));
      const active=available.filter(x=>selected.has(x.code));
      summary.textContent='本问考点 · '+(active.map(x=>x.name).join('、')||'未选择');
      choices.replaceChildren();
      if(points.open){
        for(const x of available){
          if(!(x.name+' '+x.code).includes(filter.value.trim()))continue;
          const line=el('label',null,'check'),cb=el('input');cb.type='checkbox';cb.checked=selected.has(x.code);
          cb.onchange=()=>{if(cb.checked)selected.add(x.code);else selected.delete(x.code);update()};
          line.append(cb,el('span',x.name+' · '+x.code));choices.append(line);
        }
      }
      return active.map(x=>x.code);
    }
    points.ontoggle=filter.oninput=update;update();
    const split=(ctrl,old)=>ctrl.value===old.join('\n\n')?old:ctrl.value.trim().split(/\n\s*\n/);
    editors.set(meta.id,{update,content,readSolution});
    for(const child of meta.children||[])mount(child,[...path,meta.number]);
  }
  for(const root of q.sub_questions)mount(root,[]);
  return {update:()=>editors.forEach(e=>e.update()),read(){
    const common_stem=common.value.trim(),lines=[common_stem],parts=[],part_codes={};
    let changed=common_stem!==(q.common_stem||'');
    function readNode(meta,ancestors){
      const e=editors.get(meta.id),content=e.content.value.trim();
      const node={...meta,content};
      changed ||= content!==meta.content;
      lines.push(meta.number+' '+content);
      part_codes[meta.id]=e.update();
      if(meta.children?.length){
        const {id,number,type}=meta;
        node.children=meta.children.map(child=>readNode(child,[...ancestors,{id,number,type,content}]));
      }else{
        const part={...e.readSolution(),...node};
        if(ancestors.length)part.ancestors=ancestors;
        parts.push(part);
      }
      return node;
    }
    const sub_questions=q.sub_questions.map(root=>readNode(root,[]));
    const stem=changed?lines.filter(Boolean).join('\n'):q.stem;
    const join=key=>parts.map(x=>[...(x.ancestors||[]),x].map(n=>n.number).join('')+' '+x[key]).join('\n');
    const structured_solution={parts,sub_questions,idea:join('idea'),steps:parts.flatMap(x=>x.steps),
      answer:join('answer'),pitfalls:parts.flatMap(x=>x.pitfalls)};
    return {stem,common_stem,sub_questions,part_codes,structured_solution,
      answer:structured_solution.answer,solution:structured_solution.steps.join('\n')};
  }};
}

async function showVersions(kind,key,edit){
    try{
      const {items}=await call('history/'+kind+'/'+encodeURIComponent(key));
      $('published').replaceChildren();
      for(const v of items){
        const r=el('div',null,'version'),b=v.body;
        r.append(info('V'+v.version+' · '+b.subject+' / '+b.grade+' 年级',new Date(v.created).toLocaleString()),
          el('p',kind==='question'?[b.stem,b.answer,b.solution,b.codes.join(' · '),b.source].join('\n'):
            [b.name,b.topic,b.tip,b.pitfall,b.syllabus,b.chapter].join('\n')),
          btn('载入编辑器',()=>{$('versionDialog').close();edit(b)}));
        $('published').append(r);
      }
      $('versionDialog').showModal();
    }catch(e){toast(e.message)}
}

(()=>{
  const subjects=['数学','物理','化学','语文','英语','生物','地理','历史','道德与法治'];
  for(const id of ['pointFilter','pointSubject','bankSubject','graphSubject','nodeSubject','qSubject']){
    if(['pointFilter','bankSubject'].includes(id))$(id).add(new Option('全部学科',''));
    subjects.forEach(s=>$(id).add(new Option(s,s)));
  }
  for(const id of ['pointGrade','bankGrade','nodeGrade','qGrade']){
    if(id==='bankGrade')$(id).add(new Option('全部年级',''));
    for(let i=1;i<=12;i++)$(id).add(new Option(i+' 年级',i));
  }
  $('pointFilter').onchange=$('chapterFilter').onchange=renderPoints;

  let graph={nodes:[],edges:[],points:[]},items=[],filtered=[],page=0,editing;
  const value=id=>$(id).value.trim();
  const checked=prefix=>[...$(prefix+'Codes').querySelectorAll('input:checked')].map(x=>x.value);
  const scope=prefix=>({subject:value(prefix+'Subject'),grade:Number(value(prefix+'Grade'))});
  const stage=grade=>grade<=6?1:grade<=9?2:3;
  let recommendation=null,revision=0;
  function discardSuggestion(){
    recommendation=null;
    revision++;
    $('suggestions').replaceChildren();
  }
  function choices(prefix,chosen=[]){
    if(prefix==='q')multipart?.update();
    const {subject,grade}=scope(prefix),list=$(prefix+'Codes');
    list.replaceChildren();
    for(const p of graph.points.filter(x=>x.subject===subject&&(prefix==='q'?stage(x.grade)===stage(grade):x.grade===grade))){
      const label=el('label',null,'check'),box=el('input');
      box.type='checkbox';box.value=p.code;box.checked=chosen.includes(p.code);
      label.append(box,el('span',p.name+' · '+p.code+' · '+p.grade+' 年级'));list.append(label);
    }
    if(!list.children.length)list.append(el('small','暂无匹配，请先发布本学科和'+(prefix==='q'?'学段':'年级')+'的考点。'));
    if(prefix==='q')discardSuggestion();
  }
  for(const prefix of ['q','node']){
    $(prefix+'Subject').onchange=$(prefix+'Grade').onchange=()=>choices(prefix);
  }
  const localImage=url=>/^\/api\/illustrations\/[a-f0-9]{40}$/.test(url);
  const external=()=>value('qMedia').split('\n').map(s=>s.trim()).filter(Boolean);
  const imageError=message=>$('questionForm').querySelector('.error').textContent=message;
  let photos=[],busy=false;
  function clearPhotos(){
    for(const photo of photos)if(photo.blob)URL.revokeObjectURL(photo.blob);
    photos=[];
    $('qPreview').replaceChildren();
  }
  async function preview(photo,img){
    if(photo.data||photo.blob){img.src=photo.data||photo.blob;return}
    try{
      const r=await fetch(photo.url.replace('/api/','/api/admin/'),{
        headers:{'X-Admin':adminCode,'X-StarPlus':'1'},redirect:'error'
      });
      if(!r.ok||!r.headers.get('content-type')?.startsWith('image/'))throw Error();
      const data=await r.blob();
      if(!img.isConnected)return;
      img.src=photo.blob=URL.createObjectURL(data);
    }catch{img.alt='无法预览配图'}
  }
  function drawPhotos(){
    $('qPreview').replaceChildren();
    if(state.editorial_only){
      if(photos.length)$('qPreview').append(el('small','保留已有的 '+photos.length+' 张本机配图。仅管理员可查看或更换本机配图。'));
      return;
    }
    photos.forEach((photo,i)=>{
      const box=el('figure'),img=el('img');
      img.alt='题目配图 '+(i+1);
      box.append(img,btn('移除第 '+(i+1)+' 张',()=>{
        if(photo.blob)URL.revokeObjectURL(photo.blob);
        photos.splice(i,1);drawPhotos();discardSuggestion();
      },'text danger'));
      $('qPreview').append(box);
      preview(photo,img);
    });
  }
  async function compress(file){
    if(file.size>25000000||!['image/jpeg','image/png','image/webp'].includes(file.type))
      throw Error('请选择 25 MB 以内的 JPG、PNG 或 WebP 图片。');
    const image=await createImageBitmap(file);
    try{
      const ratio=Math.min(1,2200/Math.max(image.width,image.height)),canvas=el('canvas');
      canvas.width=Math.max(1,Math.round(image.width*ratio));
      canvas.height=Math.max(1,Math.round(image.height*ratio));
      const ctx=canvas.getContext('2d');
      ctx.fillStyle='white';ctx.fillRect(0,0,canvas.width,canvas.height);
      ctx.drawImage(image,0,0,canvas.width,canvas.height);
      for(const quality of [.92,.83,.72]){
        const data=canvas.toDataURL('image/jpeg',quality);
          if(data.length<5700000)return {data,fingerprint:await fileFingerprint(file)};
      }
      throw Error('压缩后图像仍过大，请裁剪后重试。');
    }finally{image.close()}
  }
  $('chooseMedia').onclick=()=>$('qImages').click();
  $('qImages').onchange=async()=>{
    const files=Array.from($('qImages').files),saved=photos;
    $('qImages').value='';
    if(state.editorial_only)return;
    if(external().length+photos.length+files.length>5)return imageError('本机图片与外链合计不能超过 5 张。');
    busy=true;$('chooseMedia').disabled=true;
    try{
      const added=[];
      for(const file of files)added.push(await compress(file));
      if(photos!==saved)return;
      photos.push(...added);drawPhotos();imageError('');discardSuggestion();
    }catch(e){imageError(e.message)}
    finally{busy=false;$('chooseMedia').disabled=false}
  };
  $('questionDialog').onclose=clearPhotos;
  const processing={pending:'等待查重',running:'正在处理',needs_review:'待人工复核',
    proposed:'有考点建议',failed:'处理失败',done:'查重已完成'};
  let multipart=null;
  function questionEditor(item={}){
    editing=item;
    $('questionTitle').textContent=item.id?'编辑题目':'新增题目';
    $('qSubject').value=item.subject||value('bankSubject')||'数学';
    $('qGrade').value=item.grade||value('bankGrade')||7;
    $('qType').value=item.question_type||'解答题';
    $('difficulty').value=item.difficulty||3;
    $('qStem').value=item.stem||'';
    $('qAnswer').value=item.answer||'';
    const detail=item.structured_solution;
    multipart=partEditor($('qParts'),item,graph,()=>scope('q'));
    for(const id of ['qAnswer','qSolution','qStem'])$(id).closest('label').hidden=!!multipart;
    $('qIdeaLabel').hidden=$('qPitfallsLabel').hidden=!detail||!!multipart;
    $('qIdea').value=detail?.idea||'';
    $('qSolutionTitle').textContent=detail?'详细步骤（空行分隔）':'解析';
    $('qSolution').maxLength=detail?6050:6000;
    $('qSolution').value=detail?detail.steps.join('\n\n'):item.solution||'';
    $('qPitfalls').value=detail?detail.pitfalls.join('\n\n'):'';
    $('qSource').value=item.source||'';
    clearPhotos();
    photos=(item.media_urls||[]).filter(localImage).map(url=>({url}));
    $('qMedia').value=(item.media_urls||[]).filter(url=>!localImage(url)).join('\n');
    drawPhotos();
    choices('q',item.codes);
    const job=item.preprocessing;
    if(job?.status){
      if(['proposed','needs_review','done'].includes(job.status))showSuggestion(job,job.status==='proposed',revision);
      else $('suggestions').textContent=job.error||processing[job.status]||'';
    }
    openDialog('questionDialog');
    $('questionDialog').scrollTop=0;
  }
  function detailedAnswer(){
    if(multipart)return multipart.read();
    const old=editing.structured_solution;
    if(!old)return {};
    const parts=(id,original)=>value(id)===original.join('\n\n')?original:value(id).split(/\n\s*\n/);
    const steps=parts('qSolution',old.steps);
    return {solution:steps.join('\n'),structured_solution:{idea:value('qIdea'),steps,
      answer:value('qAnswer'),pitfalls:parts('qPitfalls',old.pitfalls)}};
  }
  const question=()=>({
    ...scope('q'),id:editing.id||'',revision:editing.revision||0,question_type:value('qType'),
    difficulty:Number(value('difficulty')),stem:value('qStem'),answer:value('qAnswer'),solution:value('qSolution'),
    ...detailedAnswer(),source:value('qSource'),media_urls:[...photos.map(p=>p.url).filter(Boolean),...external()],codes:checked('q')
  });
  $('newQuestion').onclick=()=>questionEditor();
  function submit(form,fn){
    $(form).onsubmit=async e=>{
      e.preventDefault();
      const controls=$(form).querySelectorAll('button');
      controls.forEach(b=>b.disabled=true);
      try{
        await fn(e.submitter.value);
        $(form).closest('dialog').close();
        toast('已保存');
      }catch(error){$(form).querySelector('.error').textContent=error.message}
      finally{controls.forEach(b=>b.disabled=false)}
    };
  }
  async function withIllustrations(body){
    if(busy)throw Error('图片正在压缩，请稍后再保存。');
    if(photos.length+external().length>5)throw Error('本机图片与外链合计不能超过 5 张。');
    const urls=external(),snapshot=photos.slice();
    for(const photo of snapshot){
      if(photo.url)continue;
      photo.uploading??=call('illustrations',{image:photo.data,fingerprint:photo.fingerprint});
      try{photo.url=(await photo.uploading).url}finally{delete photo.uploading}
    }
    body.media_urls=[...snapshot.map(p=>p.url),...urls];
    function remapImages(nodes){
      for(const node of nodes){
        if(node.images)node.images=node.images.map(i=>body.media_urls.indexOf(editing.media_urls[i])).filter(i=>i>=0);
        if(node.children)remapImages(node.children);
      }
    }
    if(body.sub_questions)remapImages(body.sub_questions);
  }
  submit('questionForm',async action=>{
    const body=question();
    if(action==='publish'&&recommendation)body.recommendation_id=recommendation;
    if(action==='publish'&&(!body.answer||!body.solution||!body.source||!body.codes.length))
      throw Error('发布前请核对答案、解析、素材来源和考点。');
    await withIllustrations(body);
    await call('questions/'+action,body);
    await loadBank();
  });
  function showSuggestion(data,ai,stamp){
    const out=$('suggestions'),similar=data.similar||[];
    out.replaceChildren(el('p',similar.length?'请核对相似题的数字、符号与配图。':'未找到相似题。','sub'));
    for(const s of similar){
      const method=s.exact?'重复题':s.method==='semantic'?'语义相似':'文字相似';
      const score=Number.isFinite(s.score)?' '+Math.round(s.score*100)+'%':'';
      out.append(el('small',method+score+(s.media_differs?' · 配图不同':'')+' · '+s.stem));
    }
    const picks=ai?data.codes||[]:(data.points||[]).map(p=>p.code);
    if(picks.length){
      out.append(el('p',(ai?'模型建议':'召回候选')+' · '+picks.join('、')));
      for(const code of picks){
        if(data.reasons?.[code])out.append(el('small',code+' · '+data.reasons[code]));
      }
      out.append(btn('勾选建议考点',()=>{
        if(stamp!==revision)return;
        choices('q',[...checked('q'),...picks]);
        recommendation=data.recommendation_id||null;
      },'text'));
    }
    if(data.needs_review||data.status==='needs_review'||(!picks.length&&!data.status))
      out.append(el('small','建议待复核，请核对题目并手动确认考点。'));
  }
  for(const id of ['aiTags','findTags']){
    const ai=id==='aiTags';
    $(id).onclick=async()=>{
      if(ai&&!confirm('向解题模型发送题干和候选考点，并在已绑定时向向量模型发送题干做语义查重？精选结果需人工审核后发布。'))return;
      const out=$('suggestions'),body=question(),origin=editing,stamp=++revision;
      if(!body.stem){out.textContent='请先填写题干。';return}
      $(id).disabled=true;out.textContent='正在查找…';
      try{
        await withIllustrations(body);
        if(editing!==origin||stamp!==revision)return;
        const data=await call('questions/suggest?use_model='+ai+'&semantic='+ai,body);
        if(editing!==origin||stamp!==revision)return;
        if(JSON.stringify(question())!==JSON.stringify(body)){out.textContent='内容已变更，请重新查找。';return}
        showSuggestion(data,ai,stamp);
      }catch(e){if(stamp===revision)out.textContent=e.message}
      finally{$(id).disabled=false}
    };
  }
  $('qStem').oninput=$('qMedia').oninput=$('qType').oninput=discardSuggestion;
  const status=q=>!q.live?'草稿':q.changed?'有修订草稿':'已发布';
  function renderBank(){
    const search=value('bankSearch').toLowerCase();
    filtered=items.filter(q=>(!value('bankSubject')||q.subject===value('bankSubject'))&&
      (!value('bankGrade')||q.grade===Number(value('bankGrade')))&&
      (!value('bankStatus')||status(q)===value('bankStatus'))&&
      (q.stem+q.question_type+(q.source||'')+q.codes.join(' ')).toLowerCase().includes(search));
    const list=$('questionList'),pages=Math.max(1,Math.ceil(filtered.length/15));
    page=Math.min(page,pages-1);
    $('questionCount').textContent=filtered.length+' 道题目';list.replaceChildren();
    for(const q of filtered.slice(page*15,page*15+15)){
      const row=el('div',null,'record');
      const meta=[q.subject,q.grade+' 年级',q.question_type,'难度 '+q.difficulty,q.codes.join(' / ')];
      if(q.preprocessing)meta.push(processing[q.preprocessing.status]);
      if(q.live)meta.push('V'+q.version,{pending:'待同步',synced:'已同步',failed:'同步失败'}[q.vector_sync_status]);
      row.append(info(q.stem,meta.filter(Boolean).join('　·　')),el('span',status(q),'badge'),btn('编辑',()=>questionEditor(q)));
      if(q.version&&!state.editorial_only)row.append(btn('版本',()=>showVersions('question',q.id,v=>questionEditor({...v,revision:q.revision})),'text'));
      row.append(btn(q.live?'撤回':'删除',task(async()=>{
        if(!confirm(q.live?'撤回已发布题目并保留草稿？':'确定删除该草稿？'))return;
        await call('questions/'+q.id+'?revision='+q.revision,null,'DELETE');await loadBank();
      }),'text danger'));
      list.append(row);
    }
    if(!filtered.length)list.append(el('p','没有符合筛选条件的题目。','sub'));
    const nav=$('paging');nav.replaceChildren();
    if(page>0)nav.append(btn('上一页',()=>{page--;renderBank()}));
    if(pages>1)nav.append(el('small',(page+1)+' / '+pages));
    if(page+1<pages)nav.append(btn('下一页',()=>{page++;renderBank()}));
  }
  for(const id of ['bankSubject','bankGrade','bankStatus','bankSearch'])$(id).oninput=()=>{page=0;renderBank()};
  async function loadBank(){
    const [bank,g]=await Promise.all([call('questions'),call('graph')]);
    graph=g;items=bank.items;renderBank();
  }
  document.querySelector('[data-tab="bank"]').addEventListener('click',task(loadBank));
  $('refreshBank').onclick=task(loadBank);
  $('importBtn').onclick=()=>$('importFile').click();
  $('importFile').onchange=task(async()=>{
    const file=$('importFile').files[0];$('importFile').value='';
    if(!file)return;
    if(file.size>2000000)throw Error('单次导入须在 2 MB 内。');
    let rows;
    try{const obj=JSON.parse(await file.text());rows=obj.items||obj}catch{throw Error('请使用有效的 JSON 文件。')}
    if(!Array.isArray(rows)||!rows.length||rows.length>500)throw Error('请选择含 1 到 500 道题的 JSON 数组。');
    if(!confirm('将 '+rows.length+' 道题作为新草稿导入？'))return;
    const auto_tag=confirm('对本批题目调用模型做语义查重和考点打标，交由人工审核？确定后发送题干和候选考点，可能产生费用。取消则仅做本地文字查重。');
    const result=await call('questions/import',{items:rows,auto_tag});
    await loadBank();toast('已导入 '+result.count+' 题，刷新题库可查看处理结果。');
  });
  function download(data,filename){
    const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
    const link=el('a');link.href=url;link.download=filename;link.click();
    setTimeout(()=>URL.revokeObjectURL(url),3000);
  }
  $('exampleBtn').onclick=task(async()=>download(await call('questions/example'),'星奕解题-导入示例.json'));
  $('exportBtn').onclick=()=>{
    if(!filtered.length)return toast('当前没有可导出的题目。');
    const data=filtered.map(({id,revision,live,changed,version,vector_sync_status,preprocessing,...q})=>q);
    download(data,'星奕解题-题库.json');
  };

  function nodeEditor(n={}){
    $('nodeCode').value=n.code||'';
    $('nodeName').value=n.name||'';
    $('nodeSubject').value=n.subject||value('graphSubject');
    $('nodeGrade').value=n.grade||7;
    $('nodeCode').readOnly=$('nodeSubject').disabled=$('nodeGrade').disabled=!!n.code;
    choices('node',n.codes);
    openDialog('nodeDialog');
  }
  $('newNode').onclick=()=>nodeEditor();
  submit('nodeForm',async()=>{
    await call('nodes',{...scope('node'),code:value('nodeCode'),name:value('nodeName'),codes:checked('node')});
    $('graphSubject').value=value('nodeSubject');await loadGraph(value('nodeCode'));
  });
  $('edgeForm').onsubmit=task(async()=>{
    await call('edges/save',{source:value('fromNode'),target:value('toNode'),relation:value('edgeType')});
    await loadGraph(value('toNode'));
  });
  function pathView(){
    const nodes=new Map(graph.nodes.map(n=>[n.code,n]));
    const view=$('pathView'),key=value('focusNode'),node=nodes.get(key);
    view.replaceChildren();
    if(!node){view.append(el('p','该学科还没有知识点。','sub'));return}
    const tagNames=new Map(graph.points.map(p=>[p.code,p.name]));
    function card(n,focus=false){
      const box=el('div',null,focus?'concept active':'concept');
      box.append(el('small',n.code+' · '+n.grade+' 年级'),
        focus?el('strong',n.name):btn(n.name,()=>{$('focusNode').value=n.code;pathView()},'text'),
        el('p',n.codes.map(code=>tagNames.get(code)).join('、')||'暂未关联考点'));
      return box;
    }
    function level(label,ids){
      if(!ids.length)return;
      view.append(el('small',label,'level'));
      const group=el('div',null,'cluster');
      for(const id of ids)group.append(card(nodes.get(id)));
      view.append(group);
    }
    const before=graph.edges.filter(e=>e.relation==='prerequisite');
    const seen=new Set([key]),layers=[];
    let current=[key];
    for(let i=0;i<3;i++){
      current=[...new Set(before.filter(e=>current.includes(e.target)&&!seen.has(e.source)).map(e=>e.source))];
      if(!current.length)break;
      layers.push(current);current.forEach(k=>seen.add(k));
    }
    for(let i=layers.length-1;i>=0;i--)level('前置 '+(i+1)+' 层 ↓',layers[i]);
    const focus=card(node,true);
    focus.append(btn('编辑',()=>nodeEditor(node),'text'),btn('删除知识点',task(async()=>{
      if(!confirm('确认删除该知识点及其考点关联？公共考点会保留。'))return;
      await call('nodes/'+node.code,null,'DELETE');await loadGraph();
    }),'text danger'));
    view.append(focus);
    level('↓ 后续知识点',before.filter(e=>e.source===key).map(e=>e.target));
    level('↔ 双向关联',graph.edges.filter(e=>e.relation==='related'&&(e.source===key||e.target===key))
      .map(e=>e.source===key?e.target:e.source));
  }
  function renderGraph(focus){
    const nodes=graph.nodes.filter(n=>n.subject===value('graphSubject'));
    const names=new Map(nodes.map(n=>[n.code,n.name]));
    for(const id of ['focusNode','fromNode','toNode']){
      const sel=$(id);
      sel.replaceChildren(...nodes.map(n=>new Option(n.name+' · '+n.code,n.code)));
      if(focus&&names.has(focus))sel.value=focus;
      if(id==='toNode')sel.selectedIndex=nodes.findIndex(n=>n.code!==value('fromNode'));
      sel.disabled=!nodes.length;
    }
    $('edgeForm').querySelector('button').disabled=nodes.length<2;
    $('edgeList').replaceChildren();
    for(const edge of graph.edges.filter(e=>names.has(e.source))){
      const row=el('div',null,'record');
      row.append(el('div',names.get(edge.source)+(edge.relation==='related'?' ↔ ':' → ')+names.get(edge.target)),
        btn('移除',task(async()=>{
          if(!confirm('移除这条关系？'))return;
          await call('edges/remove',edge);await loadGraph(value('focusNode'));
        }),'text danger'));
      $('edgeList').append(row);
    }
    pathView();
  }
  async function loadGraph(focus){graph=await call('graph');renderGraph(focus)}
  $('focusNode').onchange=pathView;
  $('graphSubject').onchange=()=>{$('proposals').replaceChildren();renderGraph()};
  $('passage').oninput=()=>$('proposals').replaceChildren();
  $('extractEdges').onclick=task(async()=>{
    const subject=value('graphSubject'),text=value('passage'),out=$('proposals');
    if(!text)throw Error('请先粘贴教材片段。');
    if(!confirm('将片段及本学科知识点名称和年级发送给解题模型？'))return;
    out.replaceChildren();
    const result=await call('extract-edges',{subject,text});
    if(text!==value('passage')||subject!==value('graphSubject'))return;
    if(!result.items.length)out.append(el('p','未找到有原文依据的候选关系。','sub'));
    for(const {source,target,relation,evidence} of result.items){
      const row=el('div',null,'record');
      const name=code=>graph.nodes.find(n=>n.code===code)?.name||code;
      row.append(info(name(source)+(relation==='related'?' ↔ ':' → ')+name(target),evidence),
        btn('确认添加',task(async()=>{
          await call('edges/save',{source,target,relation});
          await loadGraph(target);row.replaceChildren(el('small','关系已保存。'));
        })),btn('忽略',()=>row.remove(),'text'));
      out.append(row);
    }
  });
  document.querySelector('[data-tab="knowledge"]').addEventListener('click',task(()=>loadGraph()));
})();
