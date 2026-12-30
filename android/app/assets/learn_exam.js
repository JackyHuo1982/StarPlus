import {marker,detect,crop} from './learn_scan.js'
const e=window.Learn.escape, renderStemHtml=window.Learn.render
const types={choice:'选择题',fill:'填空题',calculation:'计算题',proof:'证明题',general:'解答题'}
const opt=(pairs)=>Object.entries(pairs).map(([k,t])=>`<option value="${e(k)}">${e(t)}</option>`).join('')
const field=(key,label,items)=>`<label>${label}<select name="${key}">${opt(items)}</select></label>`
const gradeOptions={'':'待核对',yes:'正确',no:'错误'}
const labels={mistake:'我的错题',variant:'变式题',bank:'公共题库',mix:'混合组卷'}
const rich=s=>renderStemHtml(s||'')
const media=q=>{const src=Learn.media(q);return src?'<img src="'+e(src)+'" alt="题图" class="xp-image">':''}
const call=(path='',data)=>Learn.examCall(path,data)
let active
window.openExamScan=file=>active?active(file):window.openExamPaper({file})
window.openExamPaper=async ({mistakeIds=[],point='',pointId='',file}={})=>{
 if(active)return active(file)
 const d=document.createElement('dialog')
 d.className='xp'
 document.body.append(d)
 d.innerHTML=`<header><strong>练习卷</strong><button data-go="start">组卷与记录</button><button data-go="scan">扫描批改</button><input type="file" accept="image/*" hidden><button data-go="close">关闭</button></header><div role="status"></div><section></section>`
 const get=(s,node=d)=>node.querySelector(s),body=get('section'),notice=s=>get('[role=status]').textContent=s
 d.showModal()
 let paper,source,rects=[],drafts={},busy=false,frame
 const allowDiscard=()=>!Object.keys(drafts).length||confirm('离开将清除未确认的作答，继续吗？')
 function requestClose(){if(allowDiscard())d.close()}
 d.requestExit=requestClose
 d.oncancel=ev=>{if(!allowDiscard())ev.preventDefault()}
 d.onclose=()=>{active=null;d.remove();frame?.remove();document.getElementById("lrPageCss")?.remove();window.dispatchEvent(new Event('exam-closed'))}
 async function run(fn){
  if(busy)return notice('正在处理，请稍候…')
  busy=true
  try{notice('');await fn()}catch(err){notice(err.message)}finally{busy=false}
 }
 active=async f=>{if(!f)return;if(busy)throw Error('请稍后再传入试卷');await run(()=>scan(f))}
 async function start(){
  const hist=await call()
  body.innerHTML=`<form class="xp-build">
  <h3>定制练习${mistakeIds.length?' · 已选 '+mistakeIds.length+' 道错题':''}</h3>
  <div class="xp-grid"><label>试卷标题<input name="title" value="专项练习" maxlength="70"></label>
  ${field('source','题目来源',mistakeIds.length?{mistake:'所选错题',variant:'所选错题的变式',mix:'错题与变式'}:labels)}
  ${field('grade','学段',{'':'全部',primary:'小学',junior_high:'初中',high_school:'高中'})}
  ${field('subject','学科',{'':'全部',math:'数学',physics:'物理',chemistry:'化学',chinese:'语文',english:'英语',biology:'生物',history:'历史',geography:'地理',politics:'道法 / 政治',science:'科学'})}
  <label>考点<input name="point" value="${e(point)}" maxlength="100" placeholder="名称或编码"></label>
  ${field('difficulty','难度',{0:'不限',1:'一星',2:'二星',3:'三星',4:'四星',5:'五星'})}
  ${field('mastery','掌握度上限（限个人题）',{100:'不限',80:'80%',60:'60%',40:'40%'})}
  ${field('kind','题型',{'':'全部',...types})}
  <label>题量<input name="count" type="number" min="1" max="40" required value="${Math.min(40,mistakeIds.length||10)}"></label></div>
  <details><summary>按题型分配题量（填写后替代题型与总题量，合计最多 40 题）</summary>
   <div class="xp-grid">${Object.entries(types).map(([k,t])=>`<label>${t}<input name="n-${k}" type="number" min="0" max="40"></label>`).join('')}</div>
  </details><button class="xp-primary">生成练习卷</button></form>
  <h3>历史试卷</h3>${hist.map(h=>`<button class="xp-history" data-id="${e(h.id)}">${e(h.title)} · 已批 ${h.marked}/${h.count} 题 · ${new Date(h.created_at).toLocaleString()}</button>`).join('')||'暂无试卷'}`
  const mastery=get('[name=mastery]')
  mastery.value='100'
  get('[name=source]').onchange=ev=>{mastery.disabled=ev.target.value==='bank'}
  get('form').onsubmit=ev=>{
   ev.preventDefault()
   const data=Object.fromEntries(new FormData(ev.target));data.quotas={};data.mistake_ids=mistakeIds;if(pointId&&data.point===point)data.point_id=pointId
   for(const k of Object.keys(types)){if(+data['n-'+k]){data.quotas[k]=+data['n-'+k];data.kind=''}delete data['n-'+k]}
   run(async()=>{if(!allowDiscard())return;const next=await call('',data);source=null;await show(next);if(paper.items.length<paper.requested)notice('符合条件的题目不足，已去重并选取 '+paper.items.length+' 题。')})
  }
 }
 function show(p){
  if(paper?.id!==p.id){drafts={};rects=[]}
  paper=p
  body.innerHTML=`<h3>${e(p.title)} · ${p.items.length} 题</h3><div class="xp-tools">
  ${field('size','纸张',{A4:'A4',A3:'A3'})}${field('direction','方向',{portrait:'纵向',landscape:'横向'})}
  ${field('columns','布局',{1:'单栏',2:'双栏'})}
  <label>答题区<select name="space"><option value="50">标准</option><option value="28">紧凑</option><option value="85">加大</option></select></label>
  <button class="xp-primary" data-go="print">打印 / 保存 PDF</button><button data-go="key">打印答案解析</button></div>
  <p>拍下整页，保留二维码和完整答题区。识别及 AI 批改会调用已配置模型。请逐题核对作答与判定，点击「确认并记录」后才会保存成绩，错题将加入错题本。</p>
  <div class="xp-scanner"></div><div class="xp-report"></div>${p.items.map((q,i)=>`<article data-n="${i+1}"><b>第 ${i+1} 题 · ${labels[q.source]}</b><div>${rich(q.stem)}${media(q)}</div><div class="xp-grade"></div></article>`).join('')}`
  p.items.forEach((_,i)=>grade(i+1))
  if(source)scanner()
  d.scrollTop=0
 }
 function grade(n){
  const q=paper.items[n-1],box=get(`[data-n="${n}"] .xp-grade`),g=paper.grades[n],v=g||drafts[n]||{}
  const results=Object.values(paper.grades)
  get('.xp-report').textContent='已确认 '+results.length+' / '+paper.items.length+' 题 · 正确 '+results.filter(i=>i.correct).length+' 题'
  box.innerHTML=`<details><summary>参考答案与解析</summary>${rich(q.answer||'暂无答案')}${rich(q.solution)}</details>`+(g?
   `<strong>已确认 · ${g.correct?'正确':'错误'}${g.score!=null?' · '+g.score+' 分':''}</strong><div>${rich(g.answer)}${rich(g.comment)}${Object.entries(g.parts||{}).map(([k,v])=>e(k)+(v?' ✓':' ×')).join(' ')}</div>`:
   `${v.crop?`<img class="xp-crop" src="${v.crop}" alt="第 ${n} 题作答"><button data-go="clear">移除裁图</button><button data-go="read">识别作答并比对</button>`:''}
   <textarea name="answer" aria-label="学生作答" maxlength="4000" placeholder="填写作答，或扫描纸质试卷">${e(v.answer||'')}</textarea>
   <div class="xp-tools"><button data-go="local">本地比对</button><button data-go="ai">AI 批改建议</button>
   ${field('correct','判定',gradeOptions)}<label>得分（选填）<input name="score" type="number" min="0" max="100" value="${v.score??''}"></label></div>
   ${q.parts?.length?`<details><summary>分小问评定（填写时须评全，按小问记录）</summary>${q.parts.map(p=>field('part-'+e(p.path),'第 '+e(p.path)+' 问',gradeOptions)).join('')}</details>`:''}
   <textarea name="comment" maxlength="1200" aria-label="批注" placeholder="可补充或修改批注">${e(v.comment||'')}</textarea><button class="xp-primary" data-go="confirm">确认并记录</button>`)
  if(!g){
   const val=x=>x==null?'':x?'yes':'no'
   get('[name=correct]',box).value=val(v.correct)
   for(const s of box.querySelectorAll('[name^=part-]'))s.value=val(v.parts?.[s.name.slice(5)])
  }
 }
 d.oninput=({target:t})=>{
  const n=t.closest('article')?.dataset.n
  if(!n||paper.grades[n])return
  const v=drafts[n]??={},b=t.value===''?null:t.value==='yes'
  if(t.name.startsWith('part-')){v.parts??={};if(b===null)delete v.parts[t.name.slice(5)];else v.parts[t.name.slice(5)]=b}
  else if(t.name==='answer'){
   v.answer=t.value;v.correct=null;v.parts={};v.score=null
   const article=t.closest('article')
   for(const s of article.querySelectorAll('select,[name=score]'))s.value=''
   if(v.autoComment&&v.autoComment===v.comment){v.comment='';get('[name=comment]',article).value=''}
  }
  else v[t.name]=t.name==='correct'?b:t.name==='score'?(t.value?Number(t.value):null):t.value
 }
 async function act(n,go){
  const v=drafts[n]??={},url='/'+paper.id
  if(go==='clear'){drafts[n]={}}
  else if(go==='confirm'){
   const parts=v.parts||{},k=Object.keys(parts).length
   if(k&&k!==paper.items[n-1].parts.length)throw Error('请完成所有小问评定。')
   if(!k&&v.correct==null)throw Error('请先核对并选择正确或错误。')
   if(v.score!=null&&(!Number.isInteger(v.score)||v.score<0||v.score>100))throw Error('得分须为 0 到 100 的整数。')
   const {crop:_,autoComment:__,...payload}=v
   paper.grades[n]=await call(url+'/confirm',{...payload,number:n,correct:k?Object.values(parts).every(Boolean):v.correct})
   delete drafts[n]
  }else{
   notice('正在核对第 '+n+' 题…')
   const payload={number:n,answer:v.answer||'',crop:go==='local'?'':v.crop||'',mode:go}
   const result=await call(url+'/check',payload)
   if(!d.open||v!==drafts[n]||(v.answer||'')!==payload.answer||go!=='local'&&(v.crop||'')!==payload.crop)throw Error('作答已修改，请重新核对。')
   Object.assign(v,result,{autoComment:result.comment,parts:{}})
   notice('请核对第 '+n+' 题的作答和判定后再确认。')
  }
  grade(n)
 }

 async function scan(file){
  notice('正在定位二维码与作答区…')
  const img=await createImageBitmap(file),s=Math.min(1,3600/Math.max(img.width,img.height))
  const page=document.createElement('canvas')
  page.width=Math.round(img.width*s);page.height=Math.round(img.height*s)
  page.getContext('2d',{willReadFrequently:true}).drawImage(img,0,0,page.width,page.height);img.close()
  const found=await detect(page)
  if(new Set(found.map(x=>x.paper)).size>1)throw Error('照片中有多份试卷，请每次上传一页。')
  if(!found.length&&!get('.xp-scanner')){source=page;rects=[];await start();return notice('未定位二维码，请从记录中打开对应试卷，再手动框选。')}
  const p=found.length?await call('/'+found[0].paper):paper
  if(p.id!==paper?.id&&Object.keys(drafts).length&&!confirm('打开另一份试卷将清除未确认的作答，继续吗？'))return notice('')
  source=page;show(p)
  rects=found.filter(x=>x.n<=paper.items.length)
  for(const r of rects)if(!paper.grades[r.n]&&!drafts[r.n]){
    try{drafts[r.n]={crop:crop(source,r.quad)};grade(r.n)}catch{rects=rects.filter(x=>x!==r)}
  }
  scanner()
  notice('已定位 '+rects.length+' 个作答区。请核对裁图，遗漏或偏移时可重新框选。')
 }
 function scanner(){
  const c=get('.xp-scanner')
  c.innerHTML=`<details open><summary>检查答题区</summary><p>选好题号，在图片中拖动框选。重新框选将替换该题未确认的作答。</p>
   <select aria-label="框选题号">${paper.items.map((_,i)=>`<option value="${i+1}" ${paper.grades[i+1]?'disabled':''}>第 ${i+1} 题</option>`).join('')}</select>
   <button data-go="batch">逐题识别裁图并比对</button><canvas></canvas></details>`
  const canvas=get('canvas',c),ctx=canvas.getContext('2d')
  canvas.width=source.width;canvas.height=source.height
  const draw=(boxes=rects)=>{
   ctx.drawImage(source,0,0)
   ctx.lineWidth=canvas.width*.003;ctx.strokeStyle='#1965ff'
   ctx.fillStyle='#1450cc';ctx.font='bold '+canvas.width*.025+'px sans-serif'
   for(const {n,quad} of boxes){
    ctx.beginPath();quad.forEach(([x,y])=>ctx.lineTo(x,y));ctx.closePath();ctx.stroke()
    ctx.fillText(String(n),quad[0][0]+5,quad[0][1]+canvas.width*.03)
   }
  }
  draw()
  let origin
  const pos=ev=>{const b=canvas.getBoundingClientRect();return [Math.max(0,Math.min(1,(ev.clientX-b.left)/b.width))*canvas.width,Math.max(0,Math.min(1,(ev.clientY-b.top)/b.height))*canvas.height]}
  const box=ev=>{const [x,y]=pos(ev),[a,b]=origin,L=Math.min(x,a),R=Math.max(x,a),T=Math.min(y,b),B=Math.max(y,b)
    return {n:+get('select',c).value,quad:[[L,T],[R,T],[R,B],[L,B]]}}
  canvas.onpointerdown=ev=>{if(!busy&&!origin){origin=pos(ev);canvas.setPointerCapture(ev.pointerId)}}
  canvas.onpointercancel=()=>{origin=null;draw()}
  canvas.onpointermove=ev=>{if(origin)draw([...rects,box(ev)])}
  canvas.onpointerup=ev=>{
   if(!origin)return
   const r=box(ev);origin=null;draw()
   if(!r.n||paper.grades[r.n])return notice('请选择尚未确认的题号。')
   try{drafts[r.n]={crop:crop(source,r.quad)};rects=rects.filter(x=>x.n!==r.n).concat(r);draw();grade(r.n);notice('已更新第 '+r.n+' 题作答区。')}catch(err){notice(err.message)}
  }
 }
 async function printPaper(key){
  frame?.remove();document.getElementById("lrPageCss")?.remove()
  const value=k=>get('[name='+k+']').value

  frame=document.createElement('div')
  frame.id='lrPage'
  document.body.append(frame)
  const doc=frame
  const a3=value('size')==='A3',land=value('direction')==='landscape',w=land?(a3?420:297):(a3?297:210)
  const css=document.createElement('style')
  css.id='lrPageCss';document.head.append(css)
  css.textContent=`@page{size:${value('size')} ${value('direction')};margin:10mm}
   #lrPage{margin:0;color:black;width:${w-22}mm;font:11pt/1.65 "Microsoft YaHei",sans-serif;overflow-wrap:anywhere}
   #lrPage section{column-count:${value('columns')};column-gap:8mm;column-fill:auto}
   #lrPage article{break-inside:avoid;display:flow-root;padding-bottom:6mm}
   #lrPage canvas{float:right;width:22mm;height:22mm}
   #lrPage aside{clear:both;box-sizing:border-box;border:1px solid #999;height:${value('space')}mm}
   #lrPage img,#lrPage svg{display:block;max-width:100%;max-height:60mm;object-fit:contain}
   #lrPage .katex-display{white-space:normal} #lrPage .katex{font-size:1.05em} #lrPage p{margin:1mm 0} #lrPage h2{text-align:center}`
  doc.innerHTML=`<h2>${e(paper.title)}${key?' · 参考答案与解析':''}</h2>${key?'':'姓名 ____________　日期 ____________　请在框内作答'}<hr><section>${paper.items.map((q,i)=>`<article>${key?'':'<canvas></canvas>'}<b>${i+1}. </b>${key?rich(q.answer||'暂无答案')+rich(q.solution):rich(q.stem)+media(q)+'<aside></aside>'}</article>`).join('')}</section>`
  if(!key&&!globalThis.qrcode)await import("./learn_qrcode.js").then(m=>globalThis.qrcode=m.default)
  await Promise.all([...doc.querySelectorAll('img')].map(img=>img.decode().catch(()=>{throw Error('题图加载失败，请检查后重试。')})))
  void doc.offsetHeight;await document.fonts.ready
  doc.querySelectorAll('article').forEach((el,i)=>{
   for(const f of el.querySelectorAll('.katex-display,.katex-html'))if(f.scrollWidth>el.clientWidth)f.style.fontSize=el.clientWidth/f.scrollWidth*.97+'em'
   if(!key)marker(get('canvas',el),paper.id,i+1,get('aside',el))
  })
  Phone.printPage()
 }
 d.onclick=ev=>{
  const t=ev.target.closest('button');if(!t)return
  const go=t.dataset.go,n=Number(t.closest('article')?.dataset.n)
  if(go==='close')return requestClose()
  if(go==='scan')return get('[type=file]').click()
  if(!t.type||t.type==='submit'&&!go&&!t.dataset.id)return
  run(async()=>{
   if(go==='start')return start()
   if(t.dataset.id && t.dataset.id!==paper?.id && Object.keys(drafts).length&&!confirm('切换试卷会清除未确认的作答，继续吗？'))return
   if(t.dataset.id){const next=await call('/'+t.dataset.id);if(paper&&next.id!==paper.id)source=null;return show(next)}
   if(go==='print'||go==='key')return printPaper(go==='key')
   if(go==='batch'){
    const failed=[],nums=Object.keys(drafts).filter(k=>drafts[k].crop&&!drafts[k].answer&&!paper.grades[k])
    for(const k of nums){if(!d.open)break;try{await act(+k,'read')}catch{failed.push(k)}}
    return notice('完成 '+(nums.length-failed.length)+' 题识别。'+(failed.length?'第 '+failed.join('、')+' 题需重试。':'请核对后逐题确认。'))
   }
   if(n)await act(n,go)
  })
 }
 get('[type=file]').onchange=ev=>{const f=ev.target.files[0];ev.target.value='';if(f)active(f)}
 await run(()=>file?scan(file):start())
}

