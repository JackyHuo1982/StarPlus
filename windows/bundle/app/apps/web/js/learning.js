import { renderStemHtml, escapeHtml as esc } from './render.js?v=20261221i';

const labels={math:'数学',physics:'物理',chemistry:'化学',chinese:'语文',english:'英语',biology:'生物',history:'历史',geography:'地理',politics:'道法/政治',science:'科学',primary:'小学',junior_high:'初中',high_school:'高中',choice:'选择题',multiple_choice:'多选题',fill:'填空题',fill_blank:'填空题',equation:'方程题',proof:'证明题',calculation:'计算题',calc:'计算题',application:'应用题',solution:'解答题',short_answer:'简答题',essay:'论述/作文题',reading:'阅读理解',experiment:'实验题',judge:'判断题',true_false:'判断题',comprehensive:'综合题',general:'解答题'};
const label = v=>labels[v]||levels[v]||v;
const causes = ['概念理解错误','知识点缺失','审题错误','公式使用错误','方法选择错误','计算错误','逻辑推理错误','图形理解错误','表达不规范','解题思路缺失','其他'];
const feedback = {completely_lost:'完全不理解',slightly_confused:'不太理解',understood:'理解了',mastered:'完全理解'};
const levels = {easy:'基础',medium:'同类',hard:'提升'};
const day = value => value ? new Date(value).toLocaleDateString('sv-SE') : '';
const btn = (action, title, value='', cls='') => `<button type="button" class="${cls}" data-act="${action}" data-val="${esc(value)}">${esc(title)}</button>`;
const options = (pairs, current) => pairs.map(([v,t])=>`<option value="${esc(v)}" ${v===current?'selected':''}>${esc(t)}</option>`).join('');
const score = m => m==null ? '暂无记录' : `${Number(m)}%`;
const rich = s => `<div class="lr-math">${renderStemHtml(s||'暂无题干')}</div>`;
const dates = row => row.next_review_at ? `下次复习 ${esc(day(row.next_review_at))}` : '尚未排期';
const allParts = row => [row,...(row.parts||[])];
const stateOf = row => row.mastery==null?'待练习':row.mastery>=80?'已掌握':row.mastery>=50?'巩固中':'未掌握';
const privateMedia = item => ({original_media_key:item.image,diagram_refs:item.diagram_refs||[]});

let current;
export async function showLearning(opts) {
  const host = document.getElementById('mistakesList');
  current?.abort();
  const ctrl = current = new AbortController();
  const root = document.createElement('section');
  root.className='lr';
  root.textContent='正在读取错题…';
  host.replaceChildren(root);
  host.scrollTop=0;
  const today=opts.tab==='today';
  const endpoint='/api/v2/learning';
  async function call(route='', payload) {
    const r=await fetch(endpoint+route,{signal:ctrl.signal,headers:{...opts.getAuthHeaders(),...(payload?{'Content-Type':'application/json'}:{})},method:payload?'POST':'GET',body:payload?JSON.stringify(payload):undefined});
    const data=await r.json();
    if (!r.ok) throw Error(data.detail?.message|| (typeof data.detail==='string'?data.detail:'请求未完成，请重试'));
    return data;
  }
  let data;
  try {data=await call();} catch(e){ if(ctrl.signal.aborted)return; throw e; }
  if (!Array.isArray(data.items)) throw Error('错题加载失败');
  const byId=id=>data.items.find(i=>i.id===id);
  const q=(sel,scope=root)=>scope.querySelector(sel);
  const checked=new Set(), paths=new Map(), drafts=new Map(), practice=new Map();
  const key=(id,path)=>id+'/'+path;
  const getPath=id=>paths.get(id)||'';
  const part=item=>(item.parts||[]).find(p=>p.path===getPath(item.id))||item;
  const media=item=>opts.buildMistakeMediaHtml(privateMedia(item),{compact:true});
  const hide=()=>document.getElementById('mistakesDrawer').classList.add('hidden');
  const jump=(obj,isNode)=>{ hide(); opts.atlasCtrl[isNode?'openGalaxyByNode':'openStarfieldByExamPoint'](obj.code,obj.subject,obj.grade_level||obj.grade); };
  let page=0, mode='list', rows=[], revision=0;
  const size=10;
  const pending=window.spLearningFilter;
  delete window.spLearningFilter;
  const filter=(key,title,values)=>`<select aria-label="${title}" name="${key}">${options([['',title],...Array.from(new Set(values.filter(Boolean))).map(v=>[v,label(v)])],pending?.[key])}</select>`;
  const items=data.items;
  root.innerHTML=`
    <div class="lr-flex lr-tools">
      ${btn('list','错题列表')}${btn('weak','薄弱考点')}${btn('history','变式记录')}
      ${btn('paper','组卷打印','','lr-primary')}
    </div>
    <form class="lr-filters" autocomplete="off">
      <div class="lr-flex"><input name="search" type="search" placeholder="搜索题干、笔记或考点" aria-label="关键词">
      ${filter('state','全部掌握状态',['待练习','未掌握','巩固中','已掌握','反复出错'])}${btn('reset','重置')}</div>
      <details ${pending?'open':''}><summary>更多筛选</summary><div class="lr-grid">
        ${filter('subject','全部学科',items.map(x=>x.subject))}
        ${filter('grade','全部学段',items.map(x=>x.grade))}
        ${filter('question_type','全部题型',items.map(x=>x.question_type))}
        ${filter('difficulty','全部难度',items.map(x=>x.difficulty))}
        ${filter('structure','小问结构',['含小问','单题'])}
        ${filter('point','全部考点',items.flatMap(x=>x.points.map(p=>p.name)))}
        ${filter('node','全部知识点',items.flatMap(x=>x.nodes.map(n=>n.name)))}
        ${filter('cause','全部错因',items.flatMap(x=>allParts(x).map(p=>p.cause)))}
        ${filter('feedback','理解反馈',Object.values(feedback))}
        ${filter('due','复习计划',['已到期','未到期'])}
        <label>至少错 <input type="number" name="wrong" min="0" aria-label="最少错误次数"> 次</label>
        <label>收藏自 <input name="from" type="date"></label><label>截至 <input name="to" type="date"></label>
      </div></details>
    </form>
    <details><summary>掌握度与复习间隔怎么算？</summary><p class="lr-hint">掌握度从 30% 起算，每次保留原估算的 70%，本次表现占 30%。独立答对基础、中等、提升题分别按 85%、95%、100% 计，难度未知按中等计，答错按 10% 计。提示后做对与理解反馈不影响估算。没有独立练习记录时显示暂无记录。分问全部练过后，整题按最低一问计算。达到 80% 视为已掌握。</p><p class="lr-hint">复习等级单独计算。独立做对升一级，答错降一级，提示后做对保持原级。0 至 5 级对应 1、1、3、7、14、30 天，答错或用过提示则隔天再练。</p></details>
    <div class="lr-total lr-flex"></div><div class="lr-list"></div>
    <div class="lr-flex lr-pages"></div>`;
  const form=q('form'), list=q('.lr-list');
  form.onsubmit=e=>e.preventDefault();
  function fits(item,f) {
    if ((today&&!item.due) || (f.due&&item.due!==(f.due==='已到期')))return false;
    if (['subject','grade','question_type'].some(k=>f[k]&&item[k]!==f[k]))return false;
    if(f.difficulty&&String(item.difficulty)!==f.difficulty)return false;
    if(f.structure&&(f.structure==='含小问')!==!!item.parts?.length)return false;
    if (f.point&&!item.points.some(p=>p.name===f.point))return false;
    if (f.node&&!item.nodes.some(p=>p.name===f.node))return false;
    if ((f.from&&day(item.created_at)<f.from)||(f.to&&day(item.created_at)>f.to))return false;
    const text=[...item.points,...item.nodes].map(p=>p.name).join(' ')+allParts(item).map(p=>[p.stem,p.note,p.cause].join(' ')).join(' ');
    if (f.search&&!text.toLowerCase().includes(f.search.trim().toLowerCase())) return false;
    return allParts(item).some(p=>(!f.cause||p.cause===f.cause)&&(!f.feedback||Object.keys(feedback).some(k=>f.feedback===feedback[k]&&p.understanding?.[k]>0))
      &&(!f.state||(f.state==='反复出错'?p.wrong>=2:stateOf(p)===f.state))&&(!f.wrong||p.wrong>=Number(f.wrong)));
  }
  function insights(item) {
    const p=part(item), path=getPath(item.id), k=key(item.id,path), draft=drafts.get(k)||p;
    const counts=Object.entries(feedback).map(([id,name])=>p.understanding?.[id]?name+' '+Number(p.understanding[id])+' 次':'').filter(Boolean);
    return `
      ${item.parts?.length?`<select class="lr-path" aria-label="整题或小问">${options([['','整题'],...item.parts.map(t=>[t.path,'第 '+t.path+' 问'])],path)}</select>`:''}
      ${path?rich([p.context,p.stem].filter(Boolean).join('\n')):''}
      ${p.answer?`<details><summary>查看参考答案</summary>${rich(p.answer)}</details>`:''}
      <div class="lr-inset">
        <div class="lr-flex"><b>独立掌握度 · ${score(p.mastery)}</b><span>Lv.${Number(p.level||0)} · ${p.due?'已到期':dates(p)}</span></div>
        <div>答对 ${Number(p.correct||0)} 次 · 错误 ${Number(p.wrong||0)} 次</div>
        <div>理解反馈 · ${counts.join(' / ')||'尚无反馈'}</div>
      </div>
      <details ${drafts.has(k)?'open':''}><summary>错因与笔记${draft.cause?' · '+esc(draft.cause):draft.note?' · 已记录':''}</summary>
        <select aria-label="错因" name="cause">${options([['','请选择错因'],...Array.from(new Set([...causes,draft.cause].filter(Boolean))).map(c=>[c,c])],draft.cause)}</select>
        <textarea name="note" maxlength="1000" rows="3" aria-label="复习笔记" placeholder="下次做到这里，我要注意…">${esc(draft.note)}</textarea>
        ${btn('save','保存笔记')}
      </details>
      <div class="lr-flex">${btn('correct','独立做对','','lr-primary')}${btn('hint','提示后做对')}${btn('wrong','仍需巩固')}${btn('practice','举一反三')}</div>
      <div class="lr-practice" ${practice.has(k)?'':'hidden'}>${exercise(k)}</div>`;
  }
  function exercise(k) {
    return `<div class="lr-flex">${btn('bank','同类推荐','similar')}${btn('bank','基础练习','easy')}${btn('bank','提升练习','hard')}</div>
      <div class="lr-flex"><select aria-label="AI 变式难度" name="difficulty">${options(Object.entries(levels),'medium')}</select>${btn('generate','生成 AI 变式')}</div>
      <div class="lr-hint">仅主动生成时调用模型，可能产生费用。</div>
      <div class="lr-results">${practice.has(k)?variants(practice.get(k)):''}</div>`;
  }
  function variants(xs) {
    return xs.map(v=>`<div class="lr-sample" data-variant="${esc(v.id)}">
      <b>${v.source==='ai'?'AI 变式':'题库推荐'} · ${esc(levels[v.difficulty]||(v.difficulty?'难度 '+v.difficulty:'练习'))} ${esc(day(v.created_at))}</b>
      ${rich(v.stem)}
      ${v.answer?`<details><summary>查看参考答案</summary>${rich(v.answer)}</details>`:''}
      <div class="lr-flex">${btn('correct','独立做对')}${btn('hint','提示后做对')}${btn('wrong','仍需巩固')}${v.source==='bank'?btn('solve','查看辅导',v.id):''}</div>
    </div>`).join('')||'<p>没有匹配的练习，可换个难度试试。</p>';
  }
  function card(item) {
    return `<article class="lr-card" data-item="${esc(item.id)}">
      <div class="lr-flex">
        <label><input type="checkbox" name="pick" ${checked.has(item.id)?'checked':''}> 选题</label>
        <span class="lr-hint">${esc([label(item.grade),label(item.subject),label(item.question_type),day(item.created_at)].filter(Boolean).join(' · '))}</span>
      </div>
      ${rich(item.stem)}${media(item)}
      <div class="lr-flex">${item.points.map((p,i)=>btn('point',p.name,i,'lr-tag')).join('')}${item.nodes.filter(n=>n.code).map(n=>btn('node',n.name,n.code,'lr-tag')).join('')}</div>
      <div class="lr-part">${insights(item)}</div>
      ${item.similar?.length?`<details><summary>核对相似错题 · ${item.similar.length} 道</summary>
        <p>请对照题干和条件，记录分开保留。</p>
        ${item.similar.map(x=>`<div class="lr-sample">${rich(x.stem)}${byId(x.id)?media(byId(x.id)):''}<div class="lr-flex">${x.confirmed?'已确认相似':btn('same','确认相似',x.id)}${btn('different','不同题',x.id)}</div></div>`).join('')}</details>`:''}
    </article>`;
  }

  function weakCard(w,i) {
    const related=data.nodes.filter(n=>n.ids.some(id=>w.ids.includes(id))&&n.prerequisites?.length);
    const linked=[...new Map(related.flatMap(n=>n.prerequisites).filter(p=>p.code).map(p=>[p.code,p])).values()];
    return `<article class="lr-card">
      <h4>${page*size+i+1}. ${esc(w.name)} · ${esc(label(w.subject))}</h4>
      <p>掌握度 ${score(w.mastery)} · ${Number(w.count)} 道错题 · 错 ${Number(w.wrong)} 次 · 不理解 ${Number(w.confused)} 次</p>
      <div class="lr-flex">${btn('focus','回看错题',w.name)}${btn('star','考点星空',w.code)}${btn('print','按考点组卷',w.code)}</div>
      ${linked.length?`<div class="lr-flex">先修知识 ${linked.map(p=>btn('pre',p.name+' · '+score(p.mastery),p.code,'lr-tag')).join('')}</div>`:''}
    </article>`;
  }
  function history(v) {
    const item=byId(v.mistake_id);
    return `<article class="lr-card" data-item="${esc(v.mistake_id)}" data-path="${esc(v.path)}">
      <details><summary>查看原题${v.path?' · 第 '+esc(v.path)+' 问':''}</summary>${rich(item?.stem)}${item?media(item):''}</details>
      ${variants([v])}
    </article>`;
  }
  function updateCount() {
    q('.lr-total').innerHTML=`<span>${today?'今日到期 · ':''}${rows.length} ${mode==='weak'?'个考点':'道题'}</span>${mode==='list'?btn('pickPage','选择本页'):''}${checked.size?btn('clear','清空所选 '+checked.size+' 题'):''}`;
    q('[data-act=paper]').textContent=checked.size?'选中组卷 ('+checked.size+')':'组卷打印';
  }
  function draw(start=false) {
    if (start){page=0;host.scrollTop=0;}
    const f=Object.fromEntries(new FormData(form));
    const matches=data.items.filter(x=>fits(x,f));
    const ids=new Set(matches.map(x=>x.id));
    const renderer={list:card,weak:weakCard,history}[mode];
    rows= mode==='list'?matches:mode==='weak'?data.weak.filter(w=>w.ids.some(id=>ids.has(id))&&(!f.point||f.point===w.name)):data.variants.filter(v=>ids.has(v.mistake_id));
    page=Math.min(page,Math.max(0,Math.ceil(rows.length/size)-1));
    root.querySelectorAll('.lr-tools button').forEach(b=>{if(b.dataset.act!=='paper')b.setAttribute('aria-pressed',String(mode===b.dataset.act));});
    updateCount();
    const empty={list:today?'今天没有到期的错题':'未找到符合条件的错题',weak:'还没有匹配的薄弱考点',history:'在错题中点击「举一反三」生成变式，练习会保存在这里。'};
    list.innerHTML=rows.slice(page*size,(page+1)*size).map(renderer).join('')||`<div class="lr-empty">${empty[mode]}</div>`;
    q('.lr-pages').innerHTML=rows.length>size?`${page?btn('prev','上一页'):''} ${page+1} / ${Math.ceil(rows.length/size)} ${rows.length>(page+1)*size?btn('next','下一页'):''}`:'';
    opts.hydrateAuthImages(list);
  }
  async function refresh() {
    const stamp=++revision;
    window.dispatchEvent(new Event('sp-learning-change'));
    opts.loadDailyReview?.();
    const next=await call();
    if(stamp!==revision)return;
    data=next;
    const cause=q('[name=cause]',form);
    const value=cause.value;
    cause.innerHTML=options([['','全部错因'],...Array.from(new Set(data.items.flatMap(x=>allParts(x).map(p=>p.cause)).filter(Boolean))).map(c=>[c,c])],value);
    cause.value=value;
    draw();
  }
  let timer;
  form.addEventListener('input',e=>{
    clearTimeout(timer);
    if(e.target.type==='search')timer=setTimeout(()=>draw(true),180); else draw(true);
  });
  list.addEventListener('input',e=>{
    const el=e.target, box=el.closest('[data-item]');
    if(!box)return;
    const id=box.dataset.item;
    if (el.name==='pick'){el.checked?checked.add(id):checked.delete(id);updateCount();}
    if (el.matches('.lr-path')) {paths.set(id,el.value);q('.lr-part',box).innerHTML=insights(byId(id));}
    if (['cause','note'].includes(el.name))drafts.set(key(id,getPath(id)),{cause:q('[name=cause]',box).value,note:q('[name=note]',box).value});
  });
  root.addEventListener('click',async e=>{
    const button=e.target.closest('button[data-act]');
    if (!button||button.disabled)return;
    const {act,val}=button.dataset, box=button.closest('[data-item]'), id=box?.dataset.item;
    const item=byId(id), path=box?.dataset.path??getPath(id), k=key(id,path);
    const route='/'+encodeURIComponent(id);
    const before=button.textContent;
    try{
      if(['list','weak','history'].includes(act)){mode=act;draw(true);return;}
      if(act==='prev'||act==='next'){page+=act==='next'?1:-1;draw();host.scrollTop=0;return;}
      if(act==='reset'||act==='focus'){
        for (const field of form.elements)if(field.name)field.value='';
        if(act==='focus'){form.elements.point.value=val;q('details',form).open=true;mode='list';}
        draw(true);return;
      }
      if(act==='clear'){checked.clear();draw();return;}
      if(act==='pickPage'){rows.slice(page*size,(page+1)*size).forEach(x=>checked.add(x.id));draw();return;}
      if(act==='paper'||act==='print'){
        if(typeof window.openExamPaper!=='function')throw Error('组卷功能未加载，请刷新后再试');
        hide();await window.openExamPaper(act==='print'?{point:val}:{mistakeIds:[...checked]});return;
      }
      if(act==='star')return jump(data.weak.find(w=>w.code===val));
      if(act==='pre')return jump(data.nodes.flatMap(n=>n.prerequisites).find(n=>n.code===val),true);
      if(act==='point')return jump({...item,...item.points[Number(val)]});
      if(act==='node')return jump({...item,code:val},true);
      if(act==='solve'){hide();await opts.onSolve(val);return;}
      if(act==='practice'){const area=q('.lr-practice',box);area.hidden=!area.hidden;return;}
      if(!item)throw Error('未找到原题，请刷新错题本');
      button.disabled=true;button.textContent='请稍候…';
      if(act==='bank'||act==='generate'){
        const results=q('.lr-results',box);
        const xs=act==='bank'?(await call(route+'/practice?'+new URLSearchParams({mode:val,path}))).items:
          [await call(route+'/generate',{path,difficulty:q('[name=difficulty]',box).value})];
        if (act==='generate')data.variants.unshift(xs[0]);
        practice.set(k,xs);
        if(results.isConnected)results.innerHTML=variants(xs);
        return;
      }
      if(act==='same'||act==='different'){
        await call(route+'/similar',{other_id:val,confirmed:act==='same'});
        opts.showToast('已记录核对结果，两题均已保留','success');
      }else if(act==='save'){
        const value=drafts.get(k)||part(item);
        await call(route+'/notes',{path,cause:value.cause||'',note:value.note||''});
        if(value===drafts.get(k))drafts.delete(k);
        opts.showToast('已保存错因和笔记','success');
      }else if(act==='correct'||act==='wrong'||act==='hint'){
        const variant_id=button.closest('[data-variant]')?.dataset.variant;
        const group=button.closest('.lr-flex');
        group.querySelectorAll('button').forEach(b=>b.disabled=true);
        try{await call(route+'/attempts',{path,is_correct:act!=='wrong',used_hint:act==='hint',variant_id});}
        finally{group.querySelectorAll('button').forEach(b=>b.disabled=false);}
        opts.showToast('复习结果已记录','success');
      }else return;
      await refresh();
    }catch(error){if(!ctrl.signal.aborted)opts.showToast(error.message,'error');}
    finally{button.disabled=false;button.textContent=before;}
  });
  draw(true);
}
