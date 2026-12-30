"""Isolated Edge test of part cards, local numbering and targeted followups."""
import threading
import json
from http.server import ThreadingHTTPServer
from test_student_stream import Fixture
from playwright.sync_api import expect, sync_playwright


class Parts(Fixture):
    def do_POST(self):
        payload=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path=="/api/v2/telemetry/step-feedback":
            self.server.feedback=payload
            return self.response(b"{}")
        self.server.requests.append(payload)
        n=len(self.server.requests)
        frames=[]
        def emit(event,**data):
            frames.append(f"event: {event}\ndata: {json.dumps(data)}\n\n")
        emit('solve_started',solve_id='demo'+str(n))
        questions=[dict(id='q'+str(i),content='小题'+str(i),number=str(i),
                        type='证明题' if i==2 else '计算题') for i in range(1,4)]
        tree=questions
        if self.server.nested:
            questions[1].update(id='q2_1',number='①')
            questions[2].update(id='q2_2',number='②')
            branch=questions[2]
            if self.server.nested==3:
                questions[2].update(id='q2_2_1',number='(i)')
                branch=dict(id='q2_2',number='②',content='附加条件',children=[questions[2]])
            tree=[questions[0],dict(id='q2',number='（2）',content='共享条件',children=[questions[1],branch])]
        emit('perception_done',stem='公共题干。',common_stem='公共题干。',grade=7,
             subject='数学',sub_questions=tree if n==1 and not self.server.replay else [],uncertain=[],asset_id='raw')
        body=dict(idea='结合已知条件。',steps=['计算。','代入。'],answer='结果。',pitfalls=['注意符号。'])
        if n==1:
            parts=[]
            if self.server.nested:
                body['sub_questions']=tree
                emit('part_exam_points',part_id='q2',points=[dict(name='共用考点')])
            for q in questions:
                key=q['id']
                part=dict(**q,**body,status='solved')
                part.pop('sub_questions',None)
                parts.append(part)
                if self.server.replay:continue
                if key==questions[1]['id']:
                    emit('part_start',part_id=key)
                    emit('part_step',part_id=key,step='待撤回步骤。',index=0,step_id='s1')
                    emit('part_reset',part_id=key)
                emit('part_start',part_id=key)
                emit('part_exam_points',part_id=key,points=[dict(name='考点'+key)])
                emit('part_idea',part_id=key,idea=body['idea'])
                for index,step in enumerate(body['steps']):
                    emit('part_step',part_id=key,step=step,index=index,step_id='s'+str(index+1))
                emit('part_answer',part_id=key,answer=body['answer'])
                emit('part_pitfalls',part_id=key,pitfalls=body['pitfalls'])
                emit('part_done',part_id=key,part=part)
            body['parts']=parts
        emit('llm_chunk',solution=body,status='solved')
        emit('solve_done',solve_id='demo'+str(n),status='solved')
        self.response(''.join(frames).encode(),'text/event-stream')


def main(nested=0,replay=False):
    server=ThreadingHTTPServer(('127.0.0.1',0),Parts)
    server.nested=nested
    server.replay=replay
    second,third=('q2_1','q2_2_1' if nested==3 else 'q2_2') if nested else ('q2','q3')
    server.requests=[]
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='msedge',headless=True,chromium_sandbox=True)
            page=browser.new_page(viewport={'width':375,'height':800},is_mobile=True,has_touch=True,user_agent='Android MicroMessenger')
            page.set_default_timeout(5000)
            errors=[]
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto('http://127.0.0.1:'+str(server.server_port))
            page.set_input_files('#camera',dict(name='test.png',mimeType='image/png',buffer=page.screenshot()))
            cards=page.locator('#log .part-card')
            expect(cards).to_have_count(3)
            expect(cards.nth(1)).to_contain_text('详细证明')
            expect(cards.nth(1)).not_to_contain_text('待撤回')
            if nested:
                expect(page.locator('#log .part-group')).to_have_count(nested-1)
                expect(page.locator('#log .part-context').first).to_contain_text('共享条件')
                expect(page.locator('#partSelect option')).to_have_text(['第 1 问','第 2 问 › ①','第 2 问 › ②'+(' › (i)' if nested==3 else '')])
                page.locator('#log .part-nav button').last.click()
                expect(cards.last).to_be_focused()
                expect(cards.last).not_to_contain_text('共用考点')
            if replay:
                assert not errors,errors
                browser.close()
                print('Nested replay PASS')
                return
            if nested:expect(page.locator('#log .part-context').first).to_contain_text('共用考点')
            expect(cards.nth(0).locator('.step-feedback')).to_have_count(2)
            expect(cards.nth(2)).to_contain_text('考点'+third)
            expect(page.locator('#log .stepNumber')).to_have_text(['1','2']*3)
            expect(page.locator('#log .step-feedback')).to_have_count(6)
            assert page.evaluate('document.documentElement.scrollWidth')<=375
            cards.nth(1).locator('.step-card').first.focus()
            cards.nth(1).locator('[data-level="mastered"]').first.click()
            expect(cards.nth(1).locator('.step-state').first).to_contain_text('非常理解')
            assert server.feedback['part_id']==second and server.feedback['step_id']=='s1'
            page.click('#poster')
            expect(page.locator('#posterPreview')).to_be_visible()
            page.click('#closePoster')
            cards.nth(1).get_by_text('追问本问').click()
            page.fill('#questionInput','为什么？')
            page.click('#followup')
            expect(page.locator('#log .solution-method')).to_have_count(2)
            cards.nth(2).get_by_text('换种解法').click()
            expect(page.locator('#log .solution-method')).to_have_count(3)
            ids=[r.get('part_id') for r in server.requests]
            assert ids==[None,second,third],ids
            assert all(r['parent_solve_id']=='demo1' and not r['stem'] for r in server.requests[1:])
            assert not errors,errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
    print('Nested' if nested else 'Multipart','mobile UI PASS')


if __name__=='__main__':
    main()
    main(nested=2)
    main(nested=3)
    main(nested=2,replay=True)
