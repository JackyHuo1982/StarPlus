const call=(path,data,method)=>{
  if(state?.editorial_only&&path!=='state'&&path!=='graph'&&!/^questions(?:$|\/)/.test(path))
    return Promise.reject(Error('此凭据仅限编辑题库。'));
  return api('admin/'+path,data,method);
};
let state, mid=0, oldCode='';
function info(title,line){
  const box=el('div');box.append(el('strong',title),el('small',line));return box;
}
function modelEditor(m){
  mid=m?.id||0;
  $('modelTitle').textContent=m?'编辑模型':'添加模型';
  $('modelName').value=m?.name||'';
  $('url').value=m?.url||'';
  $('modelID').value=m?.model||'';
  $('key').value='';
  $('key').placeholder=m?.has_key?'已设置，留空保留原密钥':'无密钥接口可留空';
  $('clearLabel').hidden=!m?.has_key;
  $('clearKey').checked=false;
  $('temp').value=m?.temperature??0;
  $('timeout').value=m?.timeout??25;
  $('maxTokens').value=m?.max_tokens??'';
  $('maxTokens').placeholder='留空按角色，文字解题 '+state.text_solve_default_tokens+'，其他 4096';
  $('visionFormat').value=m?.vision_format??'auto';
  openDialog('modelDialog');
}
function openDialog(id){
  $(id).querySelector('.error').textContent='';
  $(id).showModal();
}
$('modelDialog').onclose=()=>$('key').value='';
document.querySelectorAll('.close').forEach(b=>b.onclick=()=>b.closest('dialog').close());
function saveDialog(id,fn){
  $(id).onsubmit=async e=>{
    e.preventDefault();
    const b=e.submitter;
    b.disabled=true;
    try{
      await fn(b.value);
      $(id).closest('dialog').close();
      await refresh();toast('已保存');
    }catch(error){$(id).querySelector('.error').textContent=error.message}
    finally{b.disabled=false}
  }
}
saveDialog('modelForm',()=>call('models/'+mid,{name:$('modelName').value.trim(),url:$('url').value,
  model:$('modelID').value.trim(),key:$('key').value.trim(),clear:$('clearKey').checked,
  ...($('maxTokens').value?{max_tokens:Number($('maxTokens').value)}:{}),vision_format:$('visionFormat').value,
  temperature:Number($('temp').value),timeout:Number($('timeout').value)}));
$('newModel').onclick=()=>modelEditor();
const modelRoles=['vision','coach','diagram','embedding','explain_deep','explain_hint'];
$('apply').onclick=task(async()=>{
  await call('assign',Object.fromEntries(modelRoles.map(k=>[k,Number($(k).value)||null])));
  await refresh();toast('任务分配已更新。请刷新学生页。');
});
async function readTestPhoto(file){
  if(!['image/png','image/jpeg','image/webp'].includes(file.type)||file.size>4*1024*1024)
    throw Error('请使用 4 MB 以内的 JPG、PNG 或 WebP 题图。');
  return new Promise((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve(reader.result);
    reader.onerror=()=>reject(Error('题图读取失败。'));
    reader.readAsDataURL(file);
  });
}
function photoTest(model){
  const label=el('label',null,'text test-image'),name=el('span','图文测试'),input=el('input');
  input.type='file';input.accept='image/png,image/jpeg,image/webp';
  input.onchange=task(async()=>{
    const file=input.files[0];
    input.value='';
    if(!file||!confirm('将这张测试题图发送给「'+model.name+'」以验证识别和结构化输出？'))return;
    name.textContent='测试中…';
    try{
      toast((await call('models/'+model.id+'/test',{image:await readTestPhoto(file)})).message);
    }finally{name.textContent='图文测试'}
  });
  label.append(name,input);
  return label;
}
function renderModels(){
  $('judge').replaceChildren(new Option('沿用解题模型',''),...state.models.map(m=>new Option(m.name,m.id)));
  for(const kind of modelRoles){
    const sel=$(kind);
    const defaults={vision:'手动录题',diagram:'沿用文字解题',coach:'题库和本地解题',embedding:'本地检索'};
    sel.replaceChildren(new Option(defaults[kind]||'沿用文字解题',''));
    for(const m of state.models)sel.add(new Option(m.name+' · '+m.model,m.id));
    sel.value=state.roles[kind]?.model_id??'';
  }
  $('modelList').replaceChildren();
  if(!state.models.length)$('modelList').append(el('p','尚未添加模型。可先使用手动录入和本地解题。','sub'));
  for(const m of state.models){
    const row=el('div',null,'record');
    const textRole=state.roles.coach?.model_id===m.id;
    const budget=m.max_tokens!=null?'已配置上限 '+m.max_tokens:
      textRole?'文字解题默认上限 '+state.text_solve_default_tokens:'默认上限 4096';
    row.append(info(m.name,m.model+'　·　'+m.url+'　·　'+budget+' Token'),el('small',m.has_key?'已设密钥':'无密钥'),
      btn('测试连接',task(async e=>{
        e.target.textContent='连接中…';
        try{toast((await call('models/'+m.id+'/test',{})).message)}finally{e.target.textContent='测试连接'}
      })),photoTest(m),btn('编辑',()=>modelEditor(m)),
      btn('删除',task(async()=>{
        if(confirm('删除模型「'+m.name+'」及其密钥？')){await call('models/'+m.id,null,'DELETE');await refresh()}
      }),'text danger'));
    if(state.roles.embedding?.model_id===m.id)row.querySelector('.test-image').remove();
    $('modelList').append(row);
  }
}
for(const subject of ['数学','物理','化学','生物','英语','语文','历史','地理','道德与法治'])$('ruleSubject').add(new Option(subject));
let previewRevision=0;
function resetPreview(){
  previewRevision++;
  $('compiled').replaceChildren();
}
$('ruleTester').oninput=()=>{
  if($('kind').value==='solve')$('testInput').value=$('ruleStem').value;
  if($('testPhoto').files.length)$('ruleDiagram').checked=true;
  resetPreview();
};
$('draft').oninput=resetPreview;
$('testPhoto').onchange=()=>{
  if($('kind').value==='solve'||$('kind').value.startsWith('rule:')){
    $('ruleDiagram').checked=!!$('testPhoto').files.length;
    resetPreview();
  }
};
$('testInput').oninput=()=>{
  if($('kind').value==='solve'){
    $('ruleStem').value=$('testInput').value;
    resetPreview();
  }
};
function previewInputs(){
  return {subject:$('ruleSubject').value,school_stage:$('ruleStage').value,question_type:$('ruleType').value,
    has_diagram:$('ruleDiagram').checked};
}
async function previewRules(draft){
  resetPreview();
  const version=previewRevision;
  const kind=$('kind').value;
  const body={...previewInputs(),stem:$('ruleStem').value.trim(),selected_kind:kind};
  if(draft)Object.assign(body,{draft_kind:kind,draft_text:$('draft').value});
  const preview=await call('rules/preview',body);
  if(previewRevision!==version)return;
  const model=preview.model;
  const output=$('compiled');
  const matched=preview.plugin_versions.some(v=>v.startsWith(kind.replace(/^rule:/,'')+':'));
  const fallback=state.optional_rules.includes(kind)&&!(draft?body.draft_text:state.roles[kind].body).trim();
  const status=matched?(kind.startsWith('rule:retry_')?'重试模板预览，实际重试时补充错误信息或未完成小问':'当前规则已命中'):fallback?'此插件为空，已按其余规则编排':'当前规则未命中，请检查适用范围和复合插件优先级';
  output.append(info((draft?'草稿':'发布版')+' · '+(model||'未绑定'),status),
    info('命中插件',preview.plugin_versions.join('　')));
  const user=preview.user_content;
  for(const [title,content] of [['系统提示词',preview.prompt],['用户消息',Array.isArray(user)?'【题图】\n'+user[1].text:user]]){
    const block=el('p',content);
    block.style.whiteSpace='pre-wrap';
    block.style.overflowWrap='anywhere';
    output.append(el('strong',title),block);
  }
}
$('rulePreview').onclick=task(()=>previewRules(false));
$('draftPreview').onclick=task(()=>previewRules(true));
function renderPrompt(){
  resetPreview();
  const k=$('kind').value, role=state.roles[k];
  const rule=k.startsWith('rule:'),explain=k.startsWith('explain_');
  const scope=state.composite_scopes[k];
  if(scope){
    $('ruleSubject').value=scope.subject;
    $('ruleType').value=scope.question_type;
  }
  $('comparePhoto').hidden=!(rule||k==='solve');
  $('ruleTester').hidden=explain||k==='vision';
  $('ruleTester').open=rule;
  $('publishEvidence').value='';
  $('ver').textContent=role.active?'生效中 · V'+role.active:'基础规则';
  $('draft').maxLength=rule?1000:4000;
  for(const id of ['improve','optimize'])$(id).hidden=rule||explain;
  $('testInput').hidden=rule;
  document.querySelector('label[for="testInput"]').hidden=rule;
  $('advice').textContent=rule?'解题规则发布后，下次解题立即采用新版。保存第一份草稿时会保留原始规则，便于回滚。':'规则优化在本机完成。模型优化会将草稿发送至已分配的解题模型。';
  $('draft').value=role.draft;
  if(k==='solve'&&role.legacy_default){
    $('advice').textContent='原始出厂模板在编译时采用精简版，编辑框显示编译器使用的内容。版本记录保留发布原文。';
  }
  if(scope){
    $('advice').textContent=scope.subject+' · '+scope.question_type+'，发布后替代通用学科与题型插件。普通规则适用各学段，DSPy 示例按标注的学段与图文类型加载。留空发布可恢复通用规则。';
    if(!role.body)$('ver').textContent='使用通用规则';
  }else if(k==='rule:context_solve'){
    $('advice').textContent='首次解题的补充要求。留空发布可省略此段。';
  }
  $('result').replaceChildren();
  $('testPhoto').value='';
  $('assessment').hidden=k!=='solve'&&!explain;
  $('testInput').value=k==='solve'?$('ruleStem').value:'';
  $('testInput').placeholder=k==='solve'?'例如 3(x-2)=12，或选择一张题图':'输入模拟题面或选择题图';
  $('sampleTip').textContent=k==='solve'?'输入题目对比两份完整解答。选图后按图片试跑，评分使用文字题目。试跑数据不写入题库。':'选择题图或输入模拟题面。试跑会向当前任务的模型发送两次测试请求，图片不写入题库。';
  if(rule)$('sampleTip').textContent='使用“预览解题提示词与命中插件”中的题干、学科、学段与题型试跑。请先确认该规则已命中，再比较草稿与发布版。';
  if(explain){
    $('advice').textContent=(k==='explain_deep'?'完全不理解 · 补公式和省略推导，建议 250 字以内。':'不太理解 · 只解释一个关键点，建议 150 字以内。')+'仅影响当前等级的单步讲解，复用文字和图文解题模型。';
    $('testInput').placeholder='例如 3(x-2)=12 | 两边同时除以 3 得 x-2=4。';
    $('sampleTip').textContent='请用竖线 | 分隔题目和当前步骤。试跑将分别用已发布模板和草稿调用单步讲解模型，带图时使用图文解题模型。';
  }
  $('history').replaceChildren();
  for(const v of state.versions.filter(v=>v.kind===k)){
    const div=el('div',null,'version');
    div.append(el('strong','V'+v.id+(v.id===role.active?' · 当前':'')),
      el('small',[v.created+' UTC',v.editor].filter(Boolean).join(' · ')),el('p',v.body||(scope?'使用通用学科与题型规则':'省略此段')));
    if(v.evidence)div.append(el('small','评测说明 · '+v.evidence));
    if(v.id!==role.active)div.append(btn('回滚到此版',task(async()=>{
      if(!confirm('确定回滚并替换当前草稿？'))return;
      await call('restore/'+v.id,{});await refresh();renderPrompt();toast('已回滚');
    })));
    $('history').append(div);
  }
}
$('kind').onchange=renderPrompt;
$('undo').onclick=()=>{resetPreview();$('draft').value=state.roles[$('kind').value].body};
for(const [id,action] of Object.entries({improve:'improve',optimize:'optimize',compare:'compare',assess:'assess',saveDraft:'save',publish:'publish'})){
  $(id).onclick=task(async()=>{
    const k=$('kind').value,original=$('draft').value;
    if(action==='optimize'&&!confirm('将草稿发送至已分配的解题模型进行优化？'))return;
    const data={text:original,sample:$('testInput').value};
    if(action==='publish')data.evidence=$('publishEvidence').value.trim();
    if(['compare','assess'].includes(action)&&k.startsWith('explain_')&&!/^\s*\S.*\|.*\S/.test(data.sample))
      throw Error('请按“题目 | 当前步骤”填写测试材料。');
    if(action==='assess'){
      if(!confirm('解题模型试跑两次，评审模型读取测试材料和两份回复并评分一次。继续？'))return;
      data.judge_id=Number($('judge').value)||null;
    }
    const file=$('testPhoto').files[0];
    if(k==='solve'&&['assess','compare'].includes(action))Object.assign(data,previewInputs());
    if(action==='compare'&&(k.startsWith('rule:')||k==='solve')){
      if(k.startsWith('rule:'))Object.assign(data,previewInputs(),{sample:$('ruleStem').value.trim()});
      if(data.has_diagram&&!file)throw Error('已选择图文试跑，请上传题图。');
      if(file)data.has_diagram=true;
    }
    if(action==='compare'&&file){
      if(!confirm('将这张题图发送给所选模型两次，对比两个版本的效果？'))return;
      data.image=await readTestPhoto(file);
    }
    const endpoint=k.startsWith('rule:')?'rules/'+encodeURIComponent(k.slice(5)):'prompt/'+k;
    const r=await call(endpoint+'/'+action,data);
    if(['save','publish'].includes(action)){
      await refresh();renderPrompt();toast(action==='save'?'草稿已保存':'新版已发布');return;
    }
    if($('kind').value!==k||$('draft').value!==original)return;
    if(action==='compare'||action==='assess'){
      $('result').replaceChildren(info('已发布版本',r.before),info('当前草稿',r.after));
      if(action==='assess')$('result').append(info('已发布版本 '+r.before_score+'/4　当前草稿 '+r.after_score+'/4',r.reason));
    }else{
      resetPreview();$('draft').value=r.text;
      toast(original===r.text?'当前草稿已覆盖基础规则。':'已生成修改建议，请检查草稿再发布。');
    }
  });
}
function renderPoints(){
  const query=$('search').value.trim().toLowerCase();
  const filter=$('chapterFilter'),prev=filter.value;
  const scoped=state.points.filter(p=>!$('pointFilter').value||(p.subject||'数学')===$('pointFilter').value);
  const chapter=p=>[p.grade||7,'年级 / ',p.syllabus||'通用版',' / ',p.chapter??'一元一次方程'].join('');
  filter.replaceChildren(new Option('全部章节',''),...[...new Set(scoped.map(chapter))].sort().map(c=>new Option(c,c)));
  filter.value=prev; if(filter.selectedIndex<0)filter.value='';
  const items=scoped.filter(p=>(!filter.value||chapter(p)===filter.value)&&(p.name+p.code+p.topic).toLowerCase().includes(query));
  $('number').textContent=items.length+' 个考点';
  $('pointList').replaceChildren();
  for(const p of items){
    const row=el('div',null,'record');
    row.append(info(p.name,[p.code,p.topic,p.subject||'数学',chapter(p)].join('　/　')),el('span',p.live?(p.changed?'有修订草稿':'已发布'):'草稿','badge'),
      btn('编辑',()=>pointEditor(p)));
    if(p.live)row.append(btn('版本',()=>showVersions('point',p.code,v=>pointEditor({...v,live:true})),'text'));
    $('pointList').append(row);
  }
}
function pointEditor(p){
  oldCode=p?.code||'';
  $('pointCode').value=oldCode;$('pointCode').readOnly=!!p;
  $('pointTitle').textContent=p?'编辑公共考点':'新增公共考点';
  $('topics').replaceChildren(...[...new Set([...state.topics,...state.points.map(p=>p.topic)])].map(t=>new Option(t,t)));
  $('pointSubject').value=p?.subject||'数学';
  $('pointGrade').value=p?.grade||7;
  $('pointSubject').disabled=$('pointGrade').disabled=!!p?.live;
  $('syllabus').value=p?.syllabus||'通用版';
  $('chapter').value=p?.chapter??(p?'一元一次方程':'');
  $('topic').value=p?.topic||state.topics[0];
  $('pointName').value=p?.name||'';
  $('tip').value=p?.tip||'';
  $('pitfall').value=p?.pitfall||'';
  openDialog('pointDialog');
}
saveDialog('pointForm',action=>{
  const code=$('pointCode').value;
  if(!oldCode&&state.points.some(p=>p.code.toLowerCase()===code.toLowerCase()))throw Error('编码已存在，请换一个或直接编辑该考点。');
  return call('point/'+action,{code,create:!oldCode,name:$('pointName').value.trim(),topic:$('topic').value,
    subject:$('pointSubject').value,grade:Number($('pointGrade').value),syllabus:$('syllabus').value.trim(),chapter:$('chapter').value.trim(),
    tip:$('tip').value.trim(),pitfall:$('pitfall').value.trim()});
});
$('newPoint').onclick=()=>pointEditor();
$('search').oninput=renderPoints;
async function refresh(){
  state=await call('state');
  if(state.editorial_only)return;
  const currentType=$('ruleType').value||'计算题';
  $('ruleType').replaceChildren(...state.question_types.map(t=>new Option(t)));
  $('ruleType').value=currentType;
  renderModels();renderPoints();
  const selected=$('kind').value;
  $('kind').querySelectorAll('optgroup').forEach(g=>g.remove());
  const group=document.createElement('optgroup');
  group.label='底座、学段、学科、题型与模态规则';
  const labels={base_kernel:'通用底座',primary:'小学通用',stage_unknown:'学段待定',
    primary_math:'小学数学边界',junior_high_math:'初中数学边界',text_only:'纯文字',diagram_guardrail:'图文纠偏',
    context_solve:'直接解题',context_alternative:'换种解法',context_followup:'整题追问',
    propositions:'多命题判断',part_focus:'单问追问与换解法',part_context:'多小问',part_ancestors:'嵌套小问',
    retry_length:'截断重试',retry_interrupt:'中断重试',retry_format:'格式重试',retry_review:'一致性纠错',
    retry_verify:'本地验算纠错',retry_conflict:'结论冲突',retry_repeated:'解法重复',
    retry_multi:'多问续解',retry_multi_verify:'多问验算纠错',
    partial_question:'题面不完整',exact_answer:'精确值'};
  for(const k of Object.keys(state.roles).filter(k=>k.startsWith('rule:'))){
    const name=k.slice(5);
    if(!state.composite_scopes[k])group.append(new Option(labels[name]||name,k));
  }
  $('kind').append(group);
  const groups=new Map();
  for(const [key,scope] of Object.entries(state.composite_scopes)){
    const subject=scope.subject;
    if(!groups.has(subject)){
      const g=document.createElement('optgroup');
      g.label=subject+' · 复合插件';
      groups.set(subject,g);
      $('kind').append(g);
    }
    const r=state.roles[key];
    const marker=r.body?'':r.draft?'（草稿）':'（新增）';
    groups.get(subject).append(new Option(subject+' · '+scope.question_type+marker,key));
  }
  $('kind').value=state.roles[selected]?selected:'solve';
}
$('login').onsubmit=task(async()=>{
  adminCode=$('code').value.trim();
  try{await refresh()}catch(error){adminCode='';throw error}
  $('reviewInbox').hidden=!!state.editorial_only;
  if(state.editorial_only){
    document.querySelector('header .user').textContent='题库编辑';
    for(const item of document.querySelectorAll('#tabs button:not([data-tab="bank"])')){
      item.hidden=item.disabled=true;
      $(item.dataset.tab).hidden=true;
      $(item.dataset.tab).inert=true;
    }
    $('chooseMedia').parentElement.hidden=true;
    $('chooseMedia').disabled=$('qImages').disabled=true;
    document.querySelector('#tabs [data-tab="bank"]').click();
  }else renderPrompt();
  $('code').value='';$('login').hidden=true;
  $('dashboard').hidden=$('tabs').hidden=$('exit').hidden=false;
});
$('exit').onclick=()=>location.reload();
for(const b of document.querySelectorAll('#tabs button'))b.onclick=()=>{
  if(state?.editorial_only&&b.dataset.tab!=='bank')return;
  for(const item of document.querySelectorAll('#tabs button')){
    item.classList.toggle('active',b===item);
    if(b===item)item.setAttribute('aria-current','page');
    else item.removeAttribute('aria-current');
    $(item.dataset.tab).hidden=b!==item;
  }
};

