"""Isolated learning regressions. No Android device, key or network access from WebView."""
import io, json, subprocess, zipfile
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from build_paths import install_root
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright
from solver_contract import assets,bridge,intercept

def bundle():
    # Read test resources from the encrypted household snapshot into RAM only.
    py=install_root()/'runtime/python/python.exe'
    return zipfile.ZipFile(io.BytesIO(subprocess.check_output([py,'-B','-c',r"""
from pathlib import Path
import sys,os,hashlib,struct,io,zipfile
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
b=Path('build/mobile112.spx').read_bytes()
p=Path(os.environ['LOCALAPPDATA'])/'StarPlusAndroidPrivate'/'家庭导入密码.txt'
box=AESGCM(hashlib.pbkdf2_hmac('sha256',p.read_bytes(),b[4:20],210000,32))
size=262144+16
z=zipfile.ZipFile(io.BytesIO(b''.join(box.decrypt(struct.pack('>QI',0,i*262144),b[k:k+size],b[:24]) for i,k in enumerate(range(24,len(b),size)))))
buf=io.BytesIO()
with zipfile.ZipFile(buf,'w') as out:
 for k in ['history','mistakes','bank','nodes','edges','links','map','extra','points']:
  out.writestr(k,z.read(k))
 out.writestr('vectors',str(z.getinfo('qv').file_size//3108))
 out.writestr('media','\n'.join(k for k in z.namelist() if k.endswith('.img')))
sys.stdout.buffer.write(buf.getvalue())
"""],cwd=assets.parents[1])))

z=bundle()
extra=json.loads(z.read('extra'))
assert int(z.read('vectors'))+len(extra['pendingVectors'])==len(json.loads(z.read('bank')))
imgs=z.read('media').decode().splitlines()
assert all(r['img'] in imgs for r in list(extra['mistakes'].values())+extra['runs']+json.loads(z.read('history')) if r.get('img'))
assert all(r['img'] in imgs for x in extra['runs'] for r in x['figures'])
print('103/104',len(imgs),'attachments',z.read('vectors').decode(),'vectors',len(extra['pendingVectors']),'queued')
def route(r):
    k=urlparse(r.request.url).path.lstrip('/')
    if k in z.namelist():return r.fulfill(body=z.read(k),content_type='application/json')
    if k=='learn.js':
        s=(assets/k).read_text('utf8').replace('window.Learn={','window.LT={startPod,describe,mastery,review:()=>review,star:()=>star,mistakeList,parts,stat,attempt,action,browse,neighbors,scorePoints,variantCandidates,similar,addMiss,openReview,cmp,ctx:()=>ctx,pod:()=>pod,events:()=>events};window.Learn={')
        return r.fulfill(body=s,content_type='text/javascript')
    return intercept(r)
with sync_playwright() as w:
    b=w.chromium.launch(channel='msedge',headless=True)
    p=b.new_page(viewport={'width':390,'height':850})
    p.set_default_timeout(4500)
    errors=[]
    p.on('pageerror',lambda e:errors.append(str(e)))
    p.route('**/*',route)
    p.add_init_script(bridge)
    p.goto('https://appassets.androidplatform.net/index.html')
    p.wait_for_selector('.hero')
    ev=p.evaluate
    def checkpoll(test):
        for _ in range(100):
            if ev(test):return
            p.wait_for_timeout(25)
        raise AssertionError(test)
    def test(ids,body):
        assert ev('async()=>{'+body+'}'),ids
        print(ids,'OK')
    test('71/72',"""window.dbt=await Learn.ready();window.ms=LT.mistakeList();await collection('history');LT.action('archive');const num=document.querySelectorAll('[data-lr=archiveItem]').length;LT.action('archiveItem',0);dlg.close();
    return ms.length===24&&ms.filter(q=>q.steps.length).length===22&&ms.filter(q=>q.old.candidates?.length).length===1&&num===104&&historyData.length===79""")
    test('32/103 stable and ambiguous IDs',"""let r={meta:{subject:'math'},points:['X','Y']},rows=[['A','math','primary','X'],['B','math','high_school','X'],['C','math','high_school','Y']];
    if(Learn.pointIdFor(r,0,rows)!==null||Learn.pointIdFor(r,1,rows)!=='C')return false;
    r.meta.grade='high_school';if(Learn.pointIdFor(r,0,rows)!=='B')return false;
    r.pointIds=['missing','C'];r.points[1]='old label';
    return Learn.pointIdFor(r,0,rows)===null&&Learn.pointIdFor(r,1,rows)==='C'&&
      historyData.every(q=>q.points.every((n,i)=>{const key=Learn.pointIdFor(q,i);if(!key)return !!q.meta.grade||dbt.points.filter(x=>x[1]===q.meta.subject&&x[3]===n).length!==1;return dbt.P.has(key)}))""")
    test('71/99 completed only',"""return Learn.reports(36500).includes('辅导 77 次')&&dbt.extra.runs.filter(q=>q.status==='completed').length===77""")
    test('56/57/60/61/62',"""await collection('points');const k=Array.from(dbt.pq).find(([key,a])=>a.length>6)[0];LT.action('points',k);LT.action('lock','points:'+k);let n=LT.ctx().results.length;LT.action('return');return n>6&&screenName==='points'&&LT.scorePoints().size>0""")
    test('58/59',"""await collection('nodes');const edge=dbt.edges.find(a=>a[2]==='PREREQUISITE');LT.action('nodes',edge[1]);dlg.close();return LT.neighbors(edge[1],3)[0].includes(edge[0])&&dbt.edges.filter(a=>a[2]!=='PREREQUISITE').slice(0,100).every(([a,b])=>!(LT.neighbors(b,1)[0]||[]).includes(a)||dbt.edges.some(x=>x[0]===a&&x[1]===b&&x[2]==='PREREQUISITE'))""")
    for page in ['points','nodes']:
        ev("page=>LT.browse(page,{sky:true})",page)
        checkpoll("!!LT.star()&&!!document.querySelector('#lr-sky canvas')")
        test('56/58/62 '+page,"""const k=LT.ctx().results[0].id,view=LT.ctx().page;Object.assign(LT.star(),{yaw:.432,pitch:.122,autoRotate:false});LT.action(view,k);LT.action('lock',view+':'+k);LT.action('return');return LT.ctx().sky""")
        checkpoll("!!LT.star()&&Math.abs(LT.star().yaw-.432)<.001&&!LT.star().autoRotate")
    test('63/64/65/66/67/68',"""await collection('library');LT.action('nextPage');if(document.querySelectorAll('.lr-entry').length!==50)return false;LT.action('sprint');LT.action('draw');LT.action('tip');LT.action('key');LT.action('next');LT.action('prev');return LT.pod().list.length===5&&!!document.querySelector('#lr-pad canvas')&&LT.cmp('1/2','0.5')===true&&LT.cmp('A','B')===false&&LT.cmp('证明','分析')===null&&!nativeCalls.length""")
    test('69/75/78',"""await collection('mistakes');LT.action('choose','',{});if(LT.ctx().ids.size!==24)return false;LT.action('weak');if(!dlg.open)return false;dlg.close();LT.action('daily');return screenName==='learn'||dlg.open""")
    test('76/77',"""if(dlg.open)dlg.close();let q={id:'nested',meta:{stem_md:'（1）求值。\\n（2）证明。\\n①求和。\\n②判断。\\n(i)第一项。\\n(ii)第二项。'}};LT.attempt(q,true,true,'2.2.1');if(LT.stat(q,'2.2.1').score!==30)return false;LT.attempt(q,false,false,'2.2.1');return LT.stat(q,'2.2.1').score===24&&LT.stat(q,'2.2.2').total===0&&LT.parts(q).some(a=>a.path==='2.2.1')""")
    test('73/74/79',"""let q=dbt.bank.find(x=>x.pointIds.length&&LT.variantCandidates(x,'medium').length);LT.addMiss(q);let n=LT.mistakeList().length;LT.addMiss(q);return n===LT.mistakeList().length&&LT.similar(q,{...q,id:'other'})&&nativeCalls.length===0""")
    test('80/83',"""let p=await Learn.examCall('',{title:'练习',count:10,source:'mistake'});let d={number:1,answer:'A',correct:true,score:100};let path='/'+p.id+'/confirm';await Learn.examCall(path,d);await Learn.examCall(path,d);return p.items.length===10&&LT.events().filter(a=>a.exam===p.id+':1').length===1""")
    test('82',"""globalThis.qrcode=(await import('./learn_qrcode.js')).default;let s=await import('./learn_scan.js');const c=document.createElement('canvas');c.style.width='150px';document.body.appendChild(c);let k=crypto.randomUUID();s.marker(c,k,1,c);const a=await s.detect(c);return a.length===1&&a[0].paper===k""")
    test('81',"""await LT.action('exam');return !!document.querySelector('dialog.xp')""")
    ev("Phone.printPage=()=>window.previewCount=(window.previewCount||0)+1")
    p.locator('.xp-history').first.click()
    p.locator('[data-go="print"]').click()
    checkpoll('window.previewCount===1')
    assert ev("document.querySelectorAll('#lrPage canvas').length===10")
    p.locator('[data-go="key"]').click()
    checkpoll('window.previewCount===2')
    assert ev("document.querySelectorAll('#lrPage canvas').length===0")
    print('81 printable question and answer views OK')
    ev("document.querySelector('dialog.xp').close();goHome();window.initialCount=all().length")
    for state in ['confirm','error','cancel','paper']:
        ev("state=>{MobileUI.clear();jobSave({id:state,meta:testMeta,steps:[]},state)}",state)
        p.wait_for_timeout(35)
    ev("MobileUI.tools()")
    p.locator('[data-do="mt:recent"]').click()
    checkpoll("""document.querySelectorAll('[data-do^="forget:"]').length===4""")
    p.locator('[data-do^="forget:"]').first.click()
    checkpoll("""document.querySelectorAll('[data-do^="forget:"]').length===3""")
    ev("dlg.close()")
    test("70","return all().length===initialCount")
    test("63/75 query intersections", """for(const [page,rows] of [['library',dbt.bank],['mistakes',LT.mistakeList()]]){
     const sample=rows.find(q=>q.meta.subject&&q.meta.grade&&q.meta.question_type),{subject,grade,question_type:type}=sample.meta;
     const expected=rows.filter(q=>q.meta.subject===subject&&q.meta.grade===grade&&q.meta.question_type===type);
     LT.browse(page,{f:{subject,grade,type}});
     if(LT.ctx().results.map(q=>q.id).join()!==expected.map(q=>q.id).join())return false
    }return true""")
    test("64 insufficient sprint and settlement","""LT.browse('library');LT.ctx().results=dbt.bank.slice(0,2);
    LT.action('sprint');if(LT.pod().list.length!==2||new Set(LT.pod().list).size!==2)return false;LT.action('next');LT.action('next');
    const summary=dlg.textContent;dlg.close();goHome();return summary.includes('未核对 2')&&summary.includes('正确 0 / 2')""")
    test("76/77 variants, levels 0-5", """let q={id:'interval',meta:{stem_md:'复习间隔'}};
    LT.attempt(q,false,false,'',{variant:'other'});if(LT.stat(q,'1').total!==0)return false;
    const intervals=[1,1,3,7,14,30];
    for(let level=0;level<=5;level++){
      LT.attempt(q,level!==0,false,'1');
      const st=LT.stat(q,'1'),last=LT.events().at(-1);
      if(st.level!==level||st.due!==last.at+intervals[level]*86400000)return false;
    }return LT.stat(q,'2').total===0""")
    test("80 count and limits", """for(const count of [0,-1,1.5,41]){try{await Learn.examCall('',{title:'数量',source:'bank',count});return false}catch{}}
    for(const count of [1,40]){
      const exam=await Learn.examCall('',{title:'试卷',count,source:'bank'});
      if(exam.items.length!==count||new Set(exam.items.map(x=>x.key)).size!==count||(await Learn.examCall('/'+exam.id)).items.length!==count)return false;
    }const single=await Learn.examCall('',{title:'不足',count:40,source:'mistake',mistake_ids:[ms[0].id]});
    return single.requested===40&&single.items.length===1""")
    test('83 exact paths and re-entry',"""const k=crypto.randomUUID(),path='/'+k+'/confirm',q=ms[0];
    const item={mistake_id:q.id,key:q.id,parts:[{path:'2.1'},{path:'2.2.1'},{path:'2.2.2'}]};
    dbt.extra.papers.push({id:k,items:[item,item],grades:{}});
    const values={'2.1':true,'2.2.1':true,'2.2.2':false},d={answer:'A',number:1,correct:true,score:100,parts:values};
    for(const payload of [{score:-1},{score:101},{score:3.5},{number:'1'},{parts:[]},{parts:null},{parts:{'2.1':true}},{parts:{'2.1':true,'2.2.1':true,'3.1':false}},{parts:{...values,'2.2.1':'false'}},{parts:{...values,'2':false}}]){
     try{await Learn.examCall(path,{...d,...payload});return false}catch{}
    }
    const events=()=>LT.events().filter(a=>a.exam===k+':1');
    if(events().length||Object.keys((await Learn.examCall('/'+k)).grades).length)return false;
    const got=await Learn.examCall(path,d);values['2.2.2']=true;
    const repeat=await Learn.examCall(path,d),positive=await Learn.examCall(path,{...d,number:2,correct:false,score:0});
    return !got.correct&&!repeat.correct&&!got.parts['2.2.2']&&positive.correct&&events().length===3&&events().filter(a=>!a.right&&a.path==='2.2.2').length===1""")
    test("79/83 model responses simulated", """Phone.request=(id,role,body)=>setTimeout(()=>receive(id,'done',JSON.stringify({stem:'x+1=6',solution:'减一',answer:'5',correct:true,comment:'已核对'})),10);LT.openReview(ms[0],ms);await LT.action('generate');const x=await Learn.examCall('',{title:'模拟测试',count:1,source:'mistake'});const d=await Learn.examCall('/'+x.id+'/check',{number:1,mode:'ai',answer:'5'});return !!document.querySelector('[data-lr="oldVar"]')&&d.correct""")
    test("67 tutor simulated", """Phone.request=(id,role,body)=>setTimeout(()=>receive(id,'done','请先看题目条件。'),10);await Learn.practice(dbt.bank[0]);await LT.action('coach');LT.action('wide');document.querySelector('#lr-more').value='为什么';await LT.action('ask');return document.querySelector('#lr-coach').classList.contains('lr-full')&&LT.events().some(a=>a.kind==='ask')""")
    test("59 all typed edges both directions", """let seen=0;
    for(const k of dbt.N.keys())for(const incoming of [true,false]){
      const direct=(incoming?dbt.to:dbt.from).get(k)||[];seen+=direct.length;
      const expected=new Set(direct.filter(a=>a[2]==='PREREQUISITE').map(a=>a[incoming?0:1]));
      const actual=LT.neighbors(k,1,incoming).flat();
      if(expected.size!==actual.length||actual.some(x=>!expected.has(x)))return false;
    }
    return seen===2*dbt.edges.length""")
    print("examined edges",ev("dbt.edges.length"))
    test("57/60 isolated and dense graph nodes", """let rows=dbt.nodes.map(([k])=>[k,(dbt.from.get(k)||[]).length+(dbt.to.get(k)||[]).length]).sort((a,b)=>a[1]-b[1]);
    for(const [k] of [rows[0],rows.at(-1)]){LT.describe('nodes',k);if(!dlg.open||!dlg.querySelector('[data-lr=lock]'))return false;dlg.close()}
    return !LT.neighbors('unknown-isolated',3).length&&rows.at(-1)[1]>8""")
    test("65 multiple choice and stale answer", """let q={id:'multi',meta:{stem_md:'多选测试',question_type:'multiple_choice'},answer:'B、A'};
     LT.startPod([q]);LT.action('choice','B');LT.action('choice','A');LT.action('choice','C');LT.action('choice','C');
     LT.action('check');LT.action('choice','D');LT.action('clearText','');
     return LT.cmp('A、B','B A','multiple_choice')&&LT.cmp('AB','A','multiple_choice')===false&&LT.cmp('1/0','1/0')===null&&LT.pod().states[0].right&&document.querySelector('#lr-answer').value==='AB'""")
    ev("LT.startPod(dbt.bank.slice(0,2));LT.action('draw')")
    pad=p.locator('#lr-pad canvas')
    pad.scroll_into_view_if_needed()
    loc=pad.bounding_box()
    p.mouse.move(loc['x']+15,loc['y']+15)
    p.mouse.down()
    p.mouse.move(loc['x']+60,loc['y']+50,steps=6)
    p.mouse.up()
    test('66 pad isolated, restore, undo, clear', """const states=LT.pod().states;
    if(!states[0].lines[0]?.length)return false;
    LT.action('next');LT.action('draw');if(states[1].lines.length)return false;
    LT.action('prev');LT.action('draw');if(states[0].lines.length!==1)return false;
    LT.action('undo');if(states[0].lines.length)return false;LT.action('erase');return !states[0].lines.length""")
    test("67 pending photo cancel", """let calls=0;Phone.request=()=>calls++;
    const t=LT.action('coach');LT.action('stop');await t;
    return !calls&&!LT.pod().states[0].call""")
    test("69/76 due date rollover", """const prior=Date.now,base=prior();try{
      let q={id:'day',meta:{stem_md:'练习'}};Date.now=()=>base;LT.attempt(q,true);
      Date.now=()=>base+86400000-1;if(LT.stat(q).due<=Date.now())return false;Date.now=()=>base+86400000;return LT.stat(q).due===Date.now()
    }finally{Date.now=prior}""")
    test("74 same text different images", """let q={id:'imageA',meta:{stem_md:'同文但图形条件不同',subject:'math'},photo:'1023456789000'},p={...q,id:'imageB',photo:'1023456789001'};
      LT.addMiss(q);LT.addMiss(p);let rows=LT.mistakeList().filter(x=>x.id===p.id||x.id===q.id);
      LT.openReview(q,rows);LT.action('same',p.id);LT.action('different',p.id);return rows.length===2&&LT.mistakeList().filter(x=>x.id===p.id||x.id===q.id).length===2""")
    test("78/80 stable point and quotas", """let q=dbt.bank.find(x=>x.pointIds.length);
    let p=await Learn.examCall('',{source:'bank',count:5,title:'考点',point_id:q.pointIds[0]});
    if(!p.items.every(x=>dbt.Q.get(x.key).pointIds.includes(q.pointIds[0])))return false;
    let e=await Learn.examCall('',{source:'bank',title:'题型分配',quotas:{choice:2,calculation:3,fill:1}});
    return e.items.filter(x=>x.kind==='choice').length===2&&e.items.filter(x=>x.kind==='calculation').length===3&&e.requested===6&&e.items.length===5""")
    test("83 storage failure recovery", """const prior=StudyStore.setItem,k=crypto.randomUUID();
    const item={mistake_id:ms[0].id,key:ms[0].id,parts:[{path:'1'},{path:'2'}]};
    dbt.extra.papers.push({id:k,items:[item],grades:{}});
    const path='/'+k+'/confirm',grade={number:1,correct:true,parts:{1:true,2:false}};
    try{StudyStore.setItem=(name,val)=>{if(name==='lr_exams')throw Error('test write failed');prior(name,val)};
      await Learn.examCall(path,grade);return false
    }catch(err){if(!err.message.includes('test write'))return false}finally{StudyStore.setItem=prior}
    const count=()=>LT.events().filter(x=>x.exam===k+':1').length;
    if(count()||JSON.parse(StudyStore.getItem('lr_events')).some(x=>x.exam===k+':1'))return false;
    await Learn.examCall(path,grade);await Learn.examCall(path,grade);return count()===2""")
    test("82 close multi-code decode", """const scan=await import('./learn_scan.js');
    const sheet=document.createElement('canvas');sheet.width=760;sheet.height=600;
    let g=sheet.getContext('2d');g.fillStyle='#fff';g.fillRect(0,0,760,600);
    for(let i=0;i<4;i++){const c=document.createElement('canvas');c.style.width='150px';document.body.append(c);scan.marker(c,'08c68076-05fd-4700-aef0-587178d28a10',i+1,c);g.drawImage(c,170+i*148,50,140,140);c.remove()}
    const marks=await scan.detect(sheet);window.foundCodes=marks.length;return marks.length===4""")
    # PDF bytes stay in memory. Verify all eight print layouts, no external viewer.
    ev("""async()=>{goHome();await collection('library');await Learn.examCall('',{title:'版式测试',count:5,source:'bank'});await LT.action('exam')}""")
    p.locator('.xp-history',has_text='版式测试').first.click()
    import re
    for size in ('A3','A4'):
        for orientation in ('portrait','landscape'):
            for columns in ('1','2'):
                for k,v in [('size',size),('direction',orientation),('columns',columns)]:
                    p.locator('.xp [name='+k+']').select_option(v)
                n=ev('previewCount')
                p.locator('[data-go=print]').click()
                checkpoll('window.previewCount>'+str(n))
                pdf=p.pdf(prefer_css_page_size=True)
                boxes=re.findall(rb'/MediaBox\s*\[0 0 ([\d.]+) ([\d.]+)\]',pdf)
                assert boxes and pdf.startswith(b'%PDF'),(size,orientation,columns)
                width,height=map(float,boxes[0])
                assert (width>height)==(orientation=='landscape') and abs(max(width,height)-(1191 if size=='A3' else 842))<3
                assert ev('getComputedStyle(document.querySelector("#lrPage section")).columnCount')==columns
    print("81 actual Edge PDF rendered A3/A4 x portrait/landscape x 1/2 columns")
    first=p.locator('.xp article').first
    first.locator('[name=answer]').fill('A')
    first.locator('[name=correct]').select_option('yes')
    first.locator('[name=score]').fill('75')
    first.locator('[name=answer]').fill('B')
    assert first.locator('[name=correct]').input_value()==first.locator('[name=score]').input_value()==''
    p.once('dialog',lambda d:d.dismiss())
    ev('Learn.back()')
    assert p.locator('dialog.xp[open]').count()==1 and first.locator('[name=answer]').input_value()=='B'
    p.once('dialog',lambda d:d.accept())
    ev('Learn.back()')
    checkpoll("!document.querySelector('dialog.xp')")
    print('82/83 declined close retains draft and answer edits invalidate score')
    assert not errors,errors
    b.close()
