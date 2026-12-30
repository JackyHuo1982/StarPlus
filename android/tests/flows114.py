"""Offline regression: actual packaged student scripts, isolated network and Android bridge."""
from solver_contract import sync_playwright,intercept,bridge
import base64
from pathlib import Path
with sync_playwright() as driver:
 b=driver.chromium.launch(channel='msedge',headless=True)
 p=b.new_page(is_mobile=True,has_touch=True,viewport={'width':360,'height':780})
 p.set_default_timeout(6500)
 p.route('**/*',intercept)
 p.add_init_script(bridge+"""
 window.Audio=class{constructor(src){this.src=src;window.lastAudio=this;this.duration=4;this.currentTime=0}
 play(){this.active=true;return Promise.resolve()} pause(){this.active=false}}
 """)
 errors=[]
 p.on('pageerror',lambda e:errors.append(str(e)))
 ev=p.evaluate
 def wait(code):
  for _ in range(120):
   if ev(code):return
   p.wait_for_timeout(35)
  raise AssertionError((code,errors))
 def click(k):p.locator('[data-do="'+k+'"]').first.click()
 p.goto('https://appassets.androidplatform.net/index.html')
 p.wait_for_selector('.hero')
 for w,h in ((320,700),(360,780),(412,820),(780,360),(1024,768)):
  p.set_viewport_size(dict(width=w,height=h))
  assert ev("document.documentElement.scrollWidth<=innerWidth && $('.sp-direct').getBoundingClientRect().bottom<=$('.hero .row').getBoundingClientRect().top"),w
 p.set_viewport_size(dict(width=360,height=780))
 click('mt:direct')
 assert ev("$('#mq').options.length===14")
 click('close')
 assert ev("!!MobileUI.conditionWarning('从条件①、条件②中任选一个证明结论')")
 assert ev("!MobileUI.conditionWarning('从条件①、条件②中任选一个。① a=3；② a=4')")
 assert ev("!MobileUI.conditionWarning('已知条件①：x>1，条件②：y=3，选择正确答案')")
 assert ev("!MobileUI.conditionWarning('（2）① 求范围 ② 证明结论')")
 print('020/025 missing referenced alternatives flagged, complete and nested questions unaffected')
 assert ev("""async()=>{const m={...testMeta,grade:'high_school',stem_md:'求证直线 l ∥ 平面 M'};
 const rows=['直线与平面平行的判定','直线与平面垂直的判定'].map((v,i)=>[String(i),m.subject,m.grade,v]);
 const hits=await Solver.ranked(m,[],rows,true,ticket);
 return hits.length===1&&hits[0].row[0]==='0'&&m.stem_md.includes('∥')}""")
 print('001/007/013 no overlap across five sizes, 14 text types')
 src='data:image/png;base64,'+base64.b64encode(Path('build/253.png').read_bytes()).decode()
 ev("src=>{window.savedImage=src;void MobileUI.detect(src,false,ticket).then(m=>window.autoResult=m)}",src)
 wait("nativeCalls.length===1")
 ev("deliver(0,{questions:[{number:1,regions:[[0,0,950,970]]}]})")
 wait("nativeCalls.length===2")
 ev("deliver(1,{...testMeta,is_question:true})")
 wait("window.autoResult?.question_type==='equation'")
 ev("""jobSave({id:'a',steps:['a'],meta:testMeta},'solving',savedImage);
 jobSave({id:'a',steps:['a','b'],meta:testMeta},'solving','')""")
 assert ev("""async()=>{const db=await new Promise(resolve=>{let r=indexedDB.open('starplus-jobs');r.onsuccess=()=>resolve(r.result)});
 const rows=k=>new Promise(resolve=>{let r=db.transaction(k).objectStore(k).getAll();r.onsuccess=()=>resolve(r.result)});
 const a=(await rows('recent')).find(r=>r.run==='a'),v=await rows('images');
 return a.hasSource&&!a.src&&a.steps.length===2&&v.length===1&&v[0]===savedImage}""")
 print('017/037/070 single-box recovery, one image across step updates')
 ev("window.autoEmbedding=true;void solve(testMeta,'')")
 wait("nativeCalls.length===4")
 ev("deliver(3,reply)")
 wait("own.length===1")
 click('hint:0')
 wait("nativeCalls.length===5")
 ev("deliver(4,'先看等号。再移项。')")
 p.wait_for_selector('#spSpeed')
 click('speak')
 wait("nativeCalls.length===6")
 ev("pauseTutor();deliver(5,'AAAA')")
 wait("!!window.lastAudio")
 assert ev("!lastAudio.active")
 click('speak')
 wait("lastAudio.active")
 ev("pauseTutor()")
 assert ev("!lastAudio.active")
 click('close')
 print('043/044/045 background while fetching and while playing')
 for i in range(3):
  start=ev("nativeCalls.length")
  click('another')
  wait(f"nativeCalls.length==={start+2}")
  assert ev("nativeCalls.at(-1).body.messages[1].content.includes('等式性质')")
  ev("i=>deliver(nativeCalls.length-1,{...reply,method_summary:{method_name:'alternative'+i}})",i)
  wait(f"own.length==={i+2}")
 assert ev("solveFamily(current).length===4")
 click('method:0')
 assert ev("current.method==='等式性质'")
 print('048 original and three alternate solutions retained')
 ev("goHome();autoEmbedding=false;void solve(testMeta,'')")
 ev("deliver(nativeCalls.length-1,reply)")
 wait("own.length===5")
 ev("goHome()")
 assert ev("own[0].recall==='检索已中断'")
 assert not errors,errors
 print('029/032 delayed recall cannot stall solver or persist as pending')
 b.close()
