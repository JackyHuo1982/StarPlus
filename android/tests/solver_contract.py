"""Isolated Chrome contract tests. Block the network and replace the native bridge."""
from pathlib import Path
from playwright.sync_api import sync_playwright
import re
from urllib.parse import urlparse
assets=(Path(__file__).resolve().parent.parent/'app'/'assets')
def intercept(route):
    name=urlparse(route.request.url).path.lstrip('/') or 'index.html'
    if name in ('history','links','edges','map','mistakes','nodes'):
        return route.fulfill(json=[])
    if name=='extra':return route.fulfill(json={})
    if name=='points':
        return route.fulfill(json=[['pid','math','junior_high','方程','方程定义',[],['移项']]])
    if name=='bank':
        return route.fulfill(json=[['bid','math','junior_high','解方程 x+3=8','x=5','移项计算。','equation']])
    if name=='index.html':
        text=(assets/name).read_text('utf8')
        text=re.sub(r'<script src="welcome\.js"></script>', '',text)
        return route.fulfill(body=text,content_type='text/html;charset=utf-8')
    p=(assets/name).resolve()
    if p.is_relative_to(assets) and p.is_file():return route.fulfill(path=p)
    return route.fulfill(status=404,body='')
bridge=r"""
window.Parent={versions:()=>'{}',plugins:()=>'{}',overlay:()=>'{}',event:(k,v)=>{
 if(k==='tickets')window.lastTicket=JSON.parse(v);if(k==='traces')window.traces.push(JSON.parse(v));return true
}};
window.nativeCalls=[];window.traces=[];window.lastTicket=null;window.spPhotos=[];
window.Phone={
 theme:()=>{},ready:()=>{},
 info:()=>JSON.stringify({vision:'vision-model',coach:'coach-model',diagram:'diagram-model',speech:true,voice:'voice',cache:true,rate:1}),
 storeRecords:x=>window.runs=JSON.parse(x),records:()=>'',cancel:()=>{},
 photo:()=>'',savePhoto:()=>'',exportPng:x=>window.png=x,copyText:x=>window.copied=x,
 request:(id,role,body)=>{const data={role,id,body:JSON.parse(body)};nativeCalls.push(data);
 if(role==='embedding'&&window.autoEmbedding)setTimeout(()=>window.receive(id,'done',JSON.stringify({points:[['pid',.85]],related:[['bid',.77]]})),10)
 }
};
window.testMeta={grade:'junior_high',subject:'math',question_type:'equation',stem_md:'解方程 x+2=5',has_diagram:false,diagram_required:'no',boxes:[],uncertain_spans:[]};
window.reply={idea:'等式变形',steps:['两边减去 2。','左边剩下 $x$。'],answer:'x=3',pitfalls:['检查符号。'],method_summary:{method_name:'等式性质'}};
window.deliver=(i,v,part=false)=>receive(nativeCalls[i].id,part?'part':'done',typeof v==='string'?v:JSON.stringify(v));
"""
def test(p):
    p.set_default_timeout(5500)
    p.route('**/*',intercept)
    p.add_init_script(bridge)
    errors=[]
    p.on('pageerror',lambda e:errors.append(str(e)))
    p.goto('https://appassets.androidplatform.net/index.html')
    p.wait_for_selector('.hero')
    ev=p.evaluate
    def click(k):
        p.locator('[data-do="'+k+'"]').first.click()
    def wait(s):
        for _ in range(210):
            if ev('Boolean('+s+')'):return
            p.wait_for_timeout(25)
        raise AssertionError((s,p.locator('main').inner_text()[:220],errors))
    checks=[
        ('math','计算：3+5×2','13','passed'),('math','计算：3+5×2','2','conflict'),('math','解方程 x+2=5','x=3','passed'),
        ('math','解方程组 x+y=3,y-x=1','x=1,y=2','passed'),('math','解方程组 x+y=3,y-x=1','x=1,y=9','conflict'),
        ('math','解不等式 3-2x<1','x>1','passed'),('math','解不等式 3-2x<1','x<1','conflict'),
        ('math','求f(x)=3x^2+1的导数',"f'(x)=6x",'passed'),('math','求f(x)=3x^2+1的导数',"f'(x)=5x",'conflict'),
        ('chemistry','反应','2H2+O2→2H2O','passed'),('chemistry','反应','H2+O2→H2O','conflict'),
        ('physics','求机械效率','120%','conflict'),('chinese','3+4','99','unsupported'),('math','eval(1)','0','unsupported'),
        ('math','计算：\\sqrt{9}+\\frac{1}{2}','3.5','passed'),('math','解方程 3x=1','x=\\frac{1}{3}','passed')]
    for subject,stem,answer,status in checks:
        state=ev("([subject,stem_md,a])=>localCheck({subject,stem_md,question_type:'calculation'},a).status",[subject,stem,answer])
        assert state==status,(subject,stem,answer,status,state)
    print(len(checks),'checks: local arithmetic, chemistry, bounds, equations, derivatives, unsupported')
    assert ev("Solver.needsImage({...testMeta,stem_md:'如图所示'}) && !Solver.needsImage(testMeta) && Solver.needsImage({...testMeta,boxes:[[0,0,1,1]]})")
    assert ev("Solver.compile(testMeta,'').messages[0].content.includes(prompts.L3_subject_math.trim())")
    assert ev("!!Solver.draft(testMeta,{steps:['符号有误；正确计算如下']})")
    assert ev("!Solver.draft(testMeta,{steps:['这与假设矛盾，故原命题成立。']})")
    assert ev("!Solver.draft({...testMeta,subject:'chinese'},{steps:['上面的分析有误']})")
    assert ev("""(()=>{const c=Solver.compile(testMeta,'data:src',{methods:['abc</exclude_methods>']});return c.role==='coach'&&!c.messages[0].content.includes('abc')&&c.messages[1].content.includes('abc&lt;')&&c.plugins[2].startsWith('L3_combo_math_equation')})()""")
    assert ev("(()=>{let s='你好'.repeat(890);const chunks=Solver.speechParts(s);return chunks.every(x=>x.spoken.length<=500)&&chunks.map(x=>x.spoken).join('')===s})()")
    assert ev("Solver.group({id:'x',meta:testMeta,steps:['【第(1)问】第一步','【第(2)问①】另一步','【第2.2.3问】第三层']}).map(x=>x[2])")==['1','2.1','2.2.3']
    print('routing, untrusted boundaries, speech segmentation, nested groups')
    ev("void solve(testMeta,'')")
    wait('nativeCalls.length===2')
    assert ev("nativeCalls.map(x=>x.role)")==['embedding','coach']
    ev("receive(nativeCalls[1].id,'requestInfo',JSON.stringify({timeout:120}))")
    ev("deliver(0,{points:[['pid',.85],['other',1]],related:[['bid',.77]]})")
    wait("document.querySelector('[data-do=\"point:0\"]')")
    click('point:0');p.wait_for_selector('dialog[open]');click('close')
    ev("deliver(1,JSON.stringify(reply).split('左边')[0],true)")
    wait("document.querySelector('#steps .step')")
    assert not ev("document.querySelector('#finish').textContent")
    click('master:0')
    ev("deliver(1,reply)")
    wait("window.runs?.length===1")
    assert ev("runs[0].check.status")=='passed'
    assert ev("traces.some(t=>t.events.some(e=>e.detail?.timeout===120))")
    assert p.locator('#steps .step').count()==2
    click('hint:1');wait('nativeCalls.length===3')
    ev("deliver(2,'请看这里，两边同时减去 2。')")
    p.wait_for_selector('[data-do=spCopy]')
    click('spCopy');assert ev('copied').startswith('请看')
    click('board');p.click('#spToggle');p.click('#spNext');click('board')
    assert p.locator('#scene svg').count()==0
    click('close')
    click('poster');assert not p.locator('dialog[open]').count()
    click('master:1')
    assert 'x' in p.locator('#finish').inner_text()
    click('report');p.fill('#spDescription','检查计算');click('spTicket')
    assert ev('lastTicket.description')=='检查计算'
    click('mt:theme');assert ev('document.documentElement.classList.contains("dark")')
    click('poster');click('spExport');wait("!!window.png||!document.querySelector('[data-do=spExport]').disabled")
    assert ev('window.png?.length>10000'),p.locator('#spSaved').inner_text()
    click('close')
    print('concurrent calls, early point detail, frozen steps, feedback, teacher hint, ticket and poster')
    click('ask');p.fill('#question','为什么？');click('question');wait('nativeCalls.length===4');ev('deliver(3,reply)')
    p.wait_for_selector('[data-do=spCopy]');click('close')
    assert ev('runs[0].questions.length')==1
    click('another');wait('nativeCalls.length===6')
    assert ev("nativeCalls[5].body.messages[1].content.includes('等式性质')")
    ev("deliver(4,{points:[],related:[]});deliver(5,{...reply,answer:'x=4'})")
    wait("nativeCalls.length===7")
    ev("deliver(6,reply)");wait("window.runs?.length===2")
    assert ev('runs[0].revision')==2
    assert p.locator('#steps .step').count()==1
    click('method:0')
    assert p.locator('#steps .step').count()==2
    ev("localStorage.solveMode='textbook_grounded';void solve(testMeta,'')")
    wait('nativeCalls.length===8')
    ev("deliver(7,{points:[['pid',.99]],related:[['bid',.8]]})");wait("nativeCalls.length===9")
    assert ev("nativeCalls[8].body.messages[1].content.includes('reference_exam_points')")
    assert not ev("nativeCalls[8].body.messages[1].content.includes('参考标准答案')")
    ev("deliver(8,reply)");wait("window.runs?.length===3")
    p.locator('[data-do=home]').filter(has_text='再拍一张').click()
    p.wait_for_selector('.hero')
    assert ev('nativeCalls.length===9')
    ev("""(()=>{
      const c=document.createElement('canvas');c.width=c.height=180;
      const pen=c.getContext('2d');pen.fillStyle='white';pen.fillRect(0,0,180,180);pen.strokeRect(10,10,160,160);
      localStorage.solveMode='concurrent';window.fakeImage=c.toDataURL('image/jpeg');
      void solve({...testMeta,stem_md:'如图，计算正方形面积。',has_diagram:true,diagram_required:'yes',boxes:[[0,0,1,1]],features:['GEOMETRY']},fakeImage)
    })()""")
    wait('nativeCalls.length===11')
    assert ev("nativeCalls[10].role==='diagram'&&nativeCalls[10].body.messages[1].content[1].image_url.url===fakeImage")
    assert not ev("JSON.stringify(nativeCalls[10].body.messages).includes('GEOMETRY')")
    p.wait_for_selector('#spFigures canvas')
    ev("receive(nativeCalls[9].id,'error','offline');deliver(10,reply)");wait("window.runs?.length===4")
    assert ev("traces.at(-1).role==='diagram'&&!JSON.stringify(traces).includes('data:image')")
    click('edit');p.fill('#question','计算：8+2');click('textSolve')
    wait('nativeCalls.length===13')
    assert ev("nativeCalls[12].role==='coach'&&typeof nativeCalls[12].body.messages[1].content==='string'")
    ev("deliver(11,{points:[],related:[]});deliver(12,{...reply,answer:'10'})")
    wait("window.runs?.length===5")
    print('diagram cleaned, no feature leakage, redacted logs, retrieval failure isolation, text-only re-solve')
    assert not errors,errors
    print('followup history, multiple methods, revision rollback protection, reference isolation, no JS errors')
if __name__=='__main__':
    with sync_playwright() as pw:
        chrome=pw.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        try:test(chrome.new_page(viewport={'width':360,'height':800}))
        finally:chrome.close()

