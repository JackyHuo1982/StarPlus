"""Exercise Android pages offline. No phone credentials, network requests or TTS."""
from solver_contract import bridge, intercept, sync_playwright
with sync_playwright() as pw:
 b=pw.chromium.launch(channel='msedge',headless=True)
 p=b.new_page(viewport={'width':360,'height':800})
 p.set_default_timeout(4500)
 p.route('**/*',intercept)
 p.add_init_script(bridge+"""
 window.Audio=class{constructor(){window.testPlayer=this;this.currentTime=0;this.duration=4}
 play(){this.active=true;return Promise.resolve()} pause(){this.active=false}}
 """)
 errors=[]
 p.on("pageerror",lambda e:errors.append(str(e)))
 p.goto('https://appassets.androidplatform.net/index.html')
 p.wait_for_selector('.hero')
 ev=p.evaluate
 def wait(s):
  for _ in range(150):
   if ev("Boolean("+s+")"):return
   p.wait_for_timeout(25)
  raise AssertionError((s,p.locator('body').inner_text()[:220],errors))
 def click(k):p.locator('[data-do="'+k+'"]').first.click()
 def call_count(n):wait(f"nativeCalls.length==={n}")
 for k,meta,state in [('empty',{},None),('notq',{'is_question':False,'subject':''},False),('occluded',{'quality_flags':['occluded']},None),('incomplete',{'subject':''},None),('valid',{'is_question':True},True)]:
  i=ev('nativeCalls.length')
  ev("k=>{window.detected=null;MobileUI.detect(k,false,ticket).then(v=>window.detected=v)}",k)
  call_count(i+1)
  ev("([i,m])=>deliver(i,{...testMeta,is_question:true,...m})",[i,meta if k!='empty' else {'is_question':None}])
  wait('detected')
  assert ev('detected.is_question')==state
 assert ev("nativeCalls.every(a=>a.role==='vision'&&a.body.response_format.type==='json_object')")
 ev("void MobileUI.detect('bad',false,ticket).catch(()=>window.failed=true)")
 call_count(6);ev("deliver(5,'{bad')");call_count(7);ev("deliver(6,'{bad')");wait('window.failed')
 print('25 detection, non-question, cutoff, incomplete, malformed retry passed')
 assert ev("""async()=>{const data=[['a','physics','junior_high','方程'],['b','math','primary','方程'],['c','math','junior_high','方程'],['c','math','junior_high','方程']];
 const p=await Solver.ranked(testMeta,[['a',1],['b',1],['zzz',1]],data,true,ticket);
 const q=await Solver.ranked({...testMeta,stem_md:'短'},[],data,true,ticket);
 return p.length===1&&p[0].row[0]==='c'&&!q.length}""")
 assert ev(r"""()=>{let t=JSON.stringify({idea:'先算',steps:['$\\sqrt{9}=3$','下一步"符号"']});for(let i=0;i<=t.length;i++){let s=Solver.stream(t.slice(0,i));if(s.steps.some((x,j)=>x!==JSON.parse(t).steps[j]))return false}return Solver.stream(t).steps.length===2}""")
 assert ev(r"""()=>{const s=('长根式 $\\sqrt{x_1^2+x_2^2}$。化学式 $\\ce{H2 + O2 -> H2O}$。').repeat(32);let out=Solver.speechParts(s);return out.length>=32&&out.every(x=>Array.from(x.spoken).length<=500)&&out.map(x=>x.spoken).join('')===completeSentences(s,true).map(x=>toSpeechText(x).trim()).join('')}""")
 assert ev(r"""()=>{const e=document.createElement('div');e.innerHTML=math('$\\sqrt{x_1^2+x_2^2}$\n\n$$\\ce{2H2 + O2 -> 2H2O}$$\n<script>x()</script>');return !e.querySelector('script,.katex-error')&&e.querySelectorAll('.katex').length>=2}""")
 print('31 36 44 55 ranking, fragments, speech, formula passed')
 assert ev("""()=>{let html=math(String.fromCharCode(96).repeat(3)+'svg'+String.fromCharCode(10)+'<svg viewBox="0 0 20 20"><circle cx="4" cy="3" r="1" onclick="noop()"/><script>noop()</script></svg>'+String.fromCharCode(10)+String.fromCharCode(96).repeat(3));return html.includes('circle')&&!html.includes('onclick')&&!html.includes('script>')}""")
 for subject,text in [('physics','水平面上的物体受重力和支持力'),('chemistry','2H2 + O2 → 2H2O')]:
  ev("""([subject,text])=>{modal('板书','<div id="tools"></div><div id="scene"></div>');voiceControls(dialogTicket,{meta:{subject,stem_md:text}},text,text)}""",[subject,text])
  click('board');p.wait_for_selector('#spToggle');p.click('#spNext')
  assert ev("document.querySelector('#scene svg').children.length>0"),subject
  p.click('#spPrev');p.click('#spRepeat');click('board');click('close')
 print('physics and chemistry frame controls and SVG filtering passed')
 ev("nativeCalls.length=0;void solve(testMeta,'')")
 call_count(2);ev("deliver(1,reply)");wait("window.runs?.length===1")
 ev("deliver(0,{points:[['pid',.98]],related:[['bid',.97]]})")
 p.wait_for_selector('[data-do="point:0"]')
 click('point:0');p.wait_for_selector('dialog[open]');click('close')
 click('deep:0');call_count(3);click('close');click('hint:0');call_count(4)
 ev("deliver(2,'过期讲解');deliver(3,'有效讲解。')")
 p.wait_for_selector('#spSpeed')
 assert '过期' not in p.locator('#voiceText').inner_text()
 click('speak');call_count(5);ev("deliver(4,'AA==')")
 wait('window.testPlayer?.active')
 p.select_option('#spSpeed','1.5');assert ev("testPlayer.playbackRate===1.5")
 click('board');p.wait_for_selector('#spToggle')
 ev('testPlayer.currentTime=2');wait("document.querySelector('#scene input').value==='10'")
 click('speak');assert not ev('testPlayer.active')
 p.click('#spRepeat');wait('testPlayer.active');call_count(5)
 click('board');click('close');wait('!testPlayer.active')
 click('hint:0');p.wait_for_selector('#spSpeed');call_count(5);click('close')
 print('32 43 45 46 50 late points, stale teacher, cache, playback clock, replay passed')
 click('master:0');click('master:1');click('related');click('spPractice:0')
 p.fill('#lr-answer','x=5')
 p.get_by_text('提交并核对',exact=True).click()
 wait("document.querySelector('#lr-verdict').textContent")
 p.get_by_text('② 查看参考答案与解析',exact=True).click()
 wait("document.querySelector('#lr-key').textContent")
 p.get_by_text('③ AI 流式精讲',exact=True).click()
 call_count(6);ev("deliver(5,'两边同减',true)");wait("document.querySelector('#lr-stream').textContent.includes('两边')")
 ev("deliver(5,'两边同减三。')");p.wait_for_selector('#lr-more')
 p.fill('#lr-more','为何要减？');p.locator('[data-lr=ask]').click()
 call_count(7);assert '两边同减三' in ev("JSON.stringify(nativeCalls[6])")
 p.locator('[data-lr=stop]').click();wait("document.querySelector('#lr-coach').textContent.includes('已停止')")
 assert not errors,errors
 print("51 practice answer and reference passed")
 b.close()

