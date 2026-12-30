"""Run actual Android UI modules against an isolated parent bridge, never production records."""
from solver_contract import assets,bridge,intercept,sync_playwright
import json
def proxy(route):
    if route.request.url.endswith('/admin.js'):
        src=(assets/'admin.js').read_text('utf-8').rsplit('})();',1)[0]
        return route.fulfill(body=src+'window.qa={render,parseSource,checkRows,snapshot,merge,reaches,candidate,action};})();',content_type='application/javascript;charset=utf-8')
    intercept(route)
mock=r"""
window.cachedDB={tickets:{a:{id:'a',status:'open',stem:'x=1',description:'why'}},traces:{r:{id:'r',status:'completed',events:[{name:'检索',ms:300}],stem:'x=1',messages:[{role:'user',content:'testline'}]}}};
window.auth=false;window.qaCalls=[];window.autoEmbedding=true;
Parent.call=(op,input)=>{
 const o=JSON.parse(input);qaCalls.push([op,o]);
 if(op==='session')return JSON.stringify({active:auth,set:true});
 if(op==='login')auth=true;
 if(!auth)return '{"error":"禁止操作"}';
 if(op==='logout')auth=false;
 if(op==='config')return JSON.stringify({vision:{model:'v'},diagram:{model:'d'},coach:{model:'c'},embedding:{model:'e'},speech:{voice:'longanhuan_v3.1',rate:1},limits:[181,300,65]});
 if(op==='stats')return JSON.stringify({free:1073741824,active:2,points:54,questions:57,network:"已联网",baseActive:false,queues:{coach:{active:2,waiting:4}},indexing:true,progress:32});
 if(op==='get')return JSON.stringify(cachedDB[o.name]||{});
 if(op==='put')cachedDB[o.name]=o.value;
 return '{}';
};
Parent.overlay=()=>JSON.stringify(cachedDB.catalog?.published||{});
"""
with sync_playwright() as pw:
    b=pw.chromium.launch(channel='msedge',headless=True)
    p=b.new_page(viewport={'width':360,'height':760})
    errs=[]
    p.on('pageerror',lambda err:errs.append(str(err)))
    p.route('**/*',proxy);p.add_init_script(bridge+mock);p.goto('https://appassets.androidplatform.net/index.html')
    p.wait_for_selector('.hero')
    ev=p.evaluate
    ev("openParent()");assert ev("document.body.innerText.includes('家长管理码')")
    assert ev("qa.render(1).then(()=>false,()=>true)")
    ev("auth=true")
    def screen(index):
        ev("qa.render(%d,true)"%index)
        return ev("document.querySelector('.pa').textContent")
    def click(key):
        ev("qa.action(document.querySelector('[data-parent=\""+key+"\"]'))")
    def val(key,text):
        ev("document.querySelector('[name=\""+key+"\"]').value="+json.dumps(text))
    assert '语音' in screen(0)
    assert ev("document.querySelectorAll('[name=model]').length===4")
    click('defaults')
    assert ev("document.querySelector('[name=idle]').value==='60'")
    click('save:limits')
    assert ev("qaCalls.some(([k,v])=>k==='save'&&v.t===180&&v.idle===60&&v.d===300)")
    val('rate','1.5');click('save:speech')
    assert ev("qaCalls.some(([k,v])=>k==='save'&&v.role==='speech'&&v.rate===1.5)")
    print('84,86,87,88 session, four roles, defaults, voice form')
    screen(1)
    first=ev("document.querySelector('[name=body]').value")
    val('body','replacement');click('publish');click('rollback')
    assert ev("document.querySelector('[name=body]').value")==first
    screen(2);val('body','deep');val('limit',500);click('publish')
    assert ev("document.querySelector('[name=limit]').value==='500'")
    print('89,90 publish, rollback, limit')
    screen(3);val('code','tst');val('name','试验');click('point:')
    assert ev('cachedDB.catalog.published.points.length===1')
    val('code','tst');val('name','试验')
    assert ev("qa.action(document.querySelector('[data-parent=\"point:\"]')).then(()=>false,()=>true)")
    screen(4)
    ev("document.querySelector('[name=semantic]').checked=true")
    ev("qa.checkRows([{subject:'math',grade:'junior_high',stem:'x + 0 = 0',answer:0},{subject:'math',grade:'junior_high',stem:'x+0=0',answer:1}],'公开预检',.7)")
    assert ev("dlg.textContent.includes('同题答案冲突')&&dlg.textContent.includes('向量相似度')"),ev('dlg.textContent')
    click('batch');assert ev("cachedDB.catalog.drafts[0].row[4]==='0'")
    click('checkall');click('approve');click('confirm:approve')
    assert ev("cachedDB.catalog.published.bank.length===1&&cachedDB.catalog.drafts.length===0")
    assert ev(r"""qa.parseSource('subject,grade,stem,answer\nmath,junior_high,"x,y",1')[0].stem==='x,y'""")
    assert ev(r"""qa.parseSource('{"x":1}\n{"x":2}').length===2""")
    assert ev("qa.reaches([['a','b','PREREQUISITE'],['b','c','PREREQUISITE']],'a','c')&&!qa.reaches([['a','b','RELATED']],'a','b')")
    click('autoIndex')
    assert ev("qaCalls.some(([k,v])=>k==='autoIndex'&&v.enabled)")
    ev("refs.extra={pendingVectors:['bid'],versions:{bid:7}}")
    click('pendingIndex')
    assert ev("dlg.textContent.includes('1 道')&&!qaCalls.some(([k])=>k==='fillIndex')")
    click('fillIndex')
    assert ev("qaCalls.some(([k,v])=>k==='fillIndex'&&v.rows.length===1&&v.rows[0][1]===7)")
    print('91–95,105 points, CSV, JSONL, semantic threshold, conflict, release, DAG, auto index command')
    panel=screen(5)
    assert all(k in panel for k in ['1.00 GB','testline','300 ms','why','已联网','基础索引已隔离','排队 4','已保存 32 项'])
    click('close:a');assert ev("cachedDB.tickets.a.status==='closed'")
    assert '统计周期' in screen(6)
    screen(7);click('spx')
    assert ev("dlg.textContent.includes('替换')&&!qaCalls.some(([k])=>k==='restore')")
    ev("dlg.close()")
    ev("own=[{id:'test'}];miss={test:1};localStorage.miss=JSON.stringify(miss)")
    assert ev("['study','book','bank','full'].map(k=>qa.snapshot(k).records.length)")==[1,1,0,1]
    ev("for(let i=0;i<2;i++)qa.merge({local:{miss:'{\"test\":2,\"new\":1}'},records:[{id:'new'}],added:0})")
    assert ev("own.length===2&&miss.test===1&&miss.new===1")
    ev("""StudyStore.setItem('lr_events',JSON.stringify([{id:'test',at:1},{id:'else',at:3}]));
          for(let i=0;i<2;i++)qa.merge({local:{lr_events:JSON.stringify([{id:'test',at:1},{id:'test',at:2}])},records:[],added:0})""")
    assert ev("JSON.parse(StudyStore.getItem('lr_events')).length===3")
    assert ev("JSON.parse(qa.snapshot('book').local.lr_events).map(r=>r.at).join(',')==='1,2'")
    assert ev("!qa.snapshot('bank').local.lr_events")
    print('100 per-event identity, repeated restore, isolated study and bank scopes')
    click('logout');assert not ev('auth')
    assert not errs,errs
    print('85,96–100 preview guard, monitor, trace, ticket, report, backup scopes and idempotence')
    b.close()
