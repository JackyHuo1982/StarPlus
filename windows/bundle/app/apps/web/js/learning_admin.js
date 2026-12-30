const subjects={math:'数学',physics:'物理',chemistry:'化学',chinese:'语文',english:'英语',biology:'生物',history:'历史',geography:'地理',politics:'道法/政治',science:'科学'};
const esc=v=>String(v??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
const name=v=>esc(subjects[v]||v||'未分类');
const num=v=>Number(v)||0;
const pct=v=>v==null?'暂无记录':num(v)+'%';
const rate=t=>t.attempts?pct(Math.round(t.correct/t.attempts*100)):'暂无记录';
const empty='<p class="lr-hint">暂无记录</p>';
function panel(title,body) {return `<section class="lr-card"><h3>${title}</h3>${body||empty}</section>`;}
function bars(pairs) {
  const max=Math.max(1,...pairs.map(([_,n])=>num(n)));
  return pairs.map(([label,n])=>`<div class="lr-bar"><span>${esc(label)}</span><progress max="${max}" value="${num(n)}"></progress><b>${num(n)}</b></div>`).join('');
}
function table(headers,rows) {
  if(!rows.length)return empty;
  return `<div class="lr-scroll"><table><thead><tr>${headers.map(t=>`<th>${t}</th>`).join('')}</tr></thead>
  <tbody>${rows.map(cols=>`<tr>${cols.map(c=>`<td>${c}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
}
function report(data) {
  const {summary:s,weak}=data, f=s.understanding||{};
  const metrics=[['辅导次数',num(s.solves)],['新增错题',num(s.mistakes)],['练习次数',num(s.attempts)],['练习正确率',rate(s)],['追问次数',num(s.followups)],['已掌握',num(s.mastered)],['到期复习',num(s.due)]];
  return `<div class="lr-metrics">${metrics.map(([t,n])=>`<div><span>${t}</span><b>${n}</b></div>`).join('')}</div>
  <p class="lr-hint">已掌握和到期复习显示当前题数。正确率包含提示后做对的练习。掌握度从 30% 起算，原估算占 70%，本次表现占 30%。基础、中等、提升题独立答对分别按 85%、95%、100% 计，答错按 10% 计。提示后做对和理解反馈不影响估算。趋势显示截至当日已独立练习的整题或小问的平均掌握度，达到 80% 视为已掌握。</p>
  <div class="lr-columns">
  ${panel('分科练习',table(['学科','错题','答对','答错','正确率','掌握度'],s.subjects.map(x=>[name(x.subject),num(x.count),num(x.correct),num(x.wrong),rate(x),pct(x.mastery)])))}
  ${panel('每日练习趋势',table(['日期','练习','答对','答错','正确率','掌握度'],s.trend.map(t=>[esc(t.date),num(t.attempts),num(t.correct),num(t.wrong),rate(t),pct(t.mastery)])))}
  ${panel('错因分布',bars(Object.entries(s.causes).sort((a,b)=>b[1]-a[1])))}
  ${panel('理解反馈',bars([['完全不理解',f.completely_lost],['不太理解',f.slightly_confused],['理解了',f.understood],['完全理解',f.mastered]])+'<p class="lr-hint">反馈记录孩子听讲时的感受。请结合独立练习结果判断掌握情况。</p>')}
  ${panel('薄弱考点 · 累计',table(['考点','学科','错题','答错','不理解','掌握度'],weak.map(w=>[esc(w.name),name(w.subject),num(w.count),num(w.wrong),num(w.confused),pct(w.mastery)])))}
  ${panel('容易卡住的步骤',s.hard_steps.map(t=>`<details><summary>${name(t.subject)} · 第 ${esc(t.step)} 步 · 不理解 ${num(t.count)} 次</summary><p>${esc(t.stem)}</p><div class="lr-inset">${esc(t.text)}</div></details>`).join(''))}
  </div>`;
}
export function showReport(adminFetch,signal) {
  const el=document.getElementById('tab-learning');
  if(signal?.aborted)return;
  el.innerHTML=`<div class="lr"><div class="lr-flex lr-tools"><h2>学习分析</h2><select aria-label="统计周期"><option value="7">近 7 天</option><option value="30">近 30 天</option><option value="90">近 90 天</option></select><button type="button">刷新</button></div><div class="lr-report" aria-live="polite"></div></div>`;
  const select=el.querySelector('select'), reportEl=el.querySelector('.lr-report');
  let gen=0;
  async function load() {
    const stamp=++gen;
    reportEl.textContent='正在读取学习记录…';
    try{
      const data=await adminFetch('/api/admin/learning?days='+select.value,{signal});
      if(stamp===gen&&!signal?.aborted)reportEl.innerHTML=report(data);
    }catch(e){if(stamp===gen&&!signal?.aborted)reportEl.textContent='读取失败，请刷新重试。'+e.message;}
  }
  select.onchange=load;
  el.querySelector('button').onclick=load;
  return load();
}
