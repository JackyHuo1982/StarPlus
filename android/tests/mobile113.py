"""Read isolated student screens with local Edge and a simulated Android bridge."""
from solver_contract import sync_playwright,intercept,bridge
from pathlib import Path
import base64
with sync_playwright() as driver:
 b=driver.chromium.launch(channel='msedge',headless=True)
 p=b.new_page(is_mobile=True,has_touch=True,viewport={'width':360,'height':800})
 p.set_default_timeout(5500);p.route('**/*',intercept);p.add_init_script(bridge)
 errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
 ev=p.evaluate
 def wait(code):
  for _ in range(120):
   if ev(code):return
   p.wait_for_timeout(30)
  raise AssertionError((code,errors))
 def click(k):p.locator('[data-do="'+k+'"]').first.click()
 def start():
  p.goto("https://appassets.androidplatform.net/index.html")
  p.wait_for_selector(".hero")
 start()
 src="data:image/png;base64,"+base64.b64encode(Path("build/253.png").read_bytes()).decode()
 ev("src=>MobileUI.photo(src)",src)
 ev("""async()=>{original=shot;sheetList=[{name:'1',rects:[[0,0,1,0.45]]},{name:'2',rects:[[0,.51,1,1]]}];await sheetView()}""")
 ev("""()=>{MobileUI.selectSheet(1);let r={...reply,id:'run-t',meta:testMeta};own.unshift(r);localStorage.runs=JSON.stringify(own);jobSave(r,'done');}""")
 assert ev("!MobileUI.sheetLabel(0)&&!!MobileUI.sheetLabel(1)")
 p.wait_for_timeout(140)
 start();click('mt:tools');click('mt:recent')
 p.locator('dialog .card').filter(has_text='整卷进度').locator('[data-do^="continue:"]').click()
 p.wait_for_selector('#paperEditor canvas')
 assert ev("!!MobileUI.sheetLabel(1)&&!MobileUI.sheetLabel(0)")
 p.locator('[data-act=solve]').click()
 assert ev('screenName==="solution"&&current.id==="run-t"&&!nativeCalls.length')
 print('019 restored original sheet + selected item + solved marker + no repeat billing')
 ev("goHome();void MobileUI.detect('badType',false,ticket).then(m=>window.checked=m)")
 wait('nativeCalls.length===1')
 ev("deliver(0,{...testMeta,question_type:['proof'],subject:'constructor',boxes:[[5,10,12,13]],is_question:true})")
 wait('!!window.checked')
 assert ev("checked.subject===null&&checked.question_type===null&&!checked.boxes.length&&checked.is_question===null&&checked.diagram_required==='unknown'")
 ev("void MobileUI.detect('data:image/jpeg;base64,broken',false,ticket).catch(()=>{})")
 wait('nativeCalls.length===2')
 ev("receive(nativeCalls[1].id,'error','timeout')")
 wait("traces.some(t=>t.status==='error'&&t.role==='vision')")
 assert ev("!JSON.stringify(traces).includes('base64,broken')")
 click('mt:tools');click('mt:recent')
 wait("dlg.innerText.includes('请求失败')")
 print('025/070/097 invalid types, ambiguous review, vision failure, no image trace')
 ev("dlg.close()")
 ev("""async()=>{await MobileUI.script('solver-poster.js');window.saved=[];Phone.sharePng=x=>window.shared=x;Phone.exportPng=x=>saved.push(x);
 const body=document.createElement('div');document.body.append(body);const stage=document.createElement('div');body.append(stage);stage.className='sp-poster';
 stage.innerHTML='<h2>题目</h2>'+Array.from({length:135},(_,i)=>'<div style="height:65px">'+(i+1)+'解题步骤</div>').join('')+'<h2>最终答案</h2>';
 await MobileUI.poster(stage);body.remove()}""")
 assert ev("$('#spPage').textContent==='1 / 3'")
 p.locator('#spNext').click();p.locator('#spShare').click();p.locator('#spSave').click()
 assert ev("saved.length===3&&new Set(saved).size===3&&shared===saved[1]")
 assert ev("""async()=>{for(let s of saved){let im=new Image();im.src='data:image/png;base64,'+s;await im.decode();let c=document.createElement('canvas');c.width=im.width;c.height=im.height;let g=c.getContext('2d');g.drawImage(im,0,0);let count=g.getImageData(0,0,c.width,c.height).data.reduce((n,x)=>n+(x<160),0);if(count<2000)return false}return true}""")
 print('052 preview 3 non-empty PNG pages, switch, save-all and share current page')
 assert not errors,errors
 b.close()


