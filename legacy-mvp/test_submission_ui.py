"""Run directly. Real student/admin HTTP and Edge, disposable test store and stubbed models."""
import json
import os
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

import uvicorn
from playwright.sync_api import expect, sync_playwright


STEM="解一元一次方程：17x = 391。"
TREE="--tree" in sys.argv
MULTI="--multi" in sys.argv or TREE
PART="q2_1" if TREE else "q2"


def run(url,key):
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel="msedge",headless=True,chromium_sandbox=True)
        student=browser.new_page(viewport={"width":375,"height":800},is_mobile=True,has_touch=True)
        admin=browser.new_page()
        errors=[]
        for page in (student,admin):
            page.set_default_timeout(7500)
            page.on("pageerror",lambda e:errors.append(str(e)))
        student.goto(url)
        student.set_input_files("#camera",dict(name="exercise.png",mimeType="image/png",
                                                buffer=student.screenshot(type="png")))
        get=student.locator
        student.click("#submitPublic")
        student.click("#cancelSubmit")
        assert student.request.get(url+"/api/v2/my-questions",headers={"x-starplus":"1"}).json()["total"]==0
        student.click("#savePersonal")
        expect(get("#savePersonal")).to_contain_text("查看")
        assert student.evaluate("document.documentElement.scrollWidth")<=375
        student.click("#savePersonal")
        expect(get("#myContent")).to_contain_text("同除以")
        expect(get("#myContent img").first).to_be_visible()
        student.click("#detailSubmit")
        student.click("#confirmSubmit")
        expect(get("#detailSubmit")).to_have_text("审核中")
        student.click("#myBack")
        expect(get("#myResults")).to_contain_text("审核中")
        student.click("#publicTab")
        student.fill("#keyword","391")
        student.click("#query button")
        expect(get("#results")).to_contain_text("没有匹配的题目")

        admin.on("dialog",lambda d:d.accept())
        admin.goto(url+"/admin")
        admin.fill("#code",key)
        admin.click("#login button")
        admin.click('[data-tab="bank"]')
        admin.click("#reviewInbox")
        admin.locator("#reviewRows button").first.click()
        admin.select_option("#reviewGrade","7")
        admin.locator('#reviewPoints input[value="M704"]').check()
        if MULTI:
            if TREE:
                parent=admin.locator('#reviewDetail [data-part-id="q2"]')
                expect(parent.locator('textarea')).to_have_count(1)
                parent.locator('textarea').fill("把第一问求得的数代入以下两个式子。")
            part=admin.locator(f'#reviewDetail [data-part-id="{PART}"]')
            part.locator('textarea').nth(1).fill("代入第一问的值。")
            part.locator('summary').click()
            part.locator('label').filter(has_text="M704").locator("input").check()
        with admin.expect_response("**/api/admin/submissions/*/publish") as receipt:
            admin.click("#reviewPublish")
        assert receipt.value.json().get("status")=="published",receipt.value.text()
        admin.click("#reviewClose")
        admin.fill("#bankSearch","391")
        admin.locator("#questionList .record").filter(has_text="391").get_by_text("编辑",exact=True).first.click()
        if MULTI:
            if TREE:
                expect(admin.locator('#qParts [data-part-id="q2"] textarea')).to_have_value("把第一问求得的数代入以下两个式子。")
            part=admin.locator(f'#qParts [data-part-id="{PART}"]')
            expect(part.locator("textarea").nth(1)).to_have_value("代入第一问的值。")
            part.locator("textarea").nth(1).fill("将第一问的解代入。")
            part.locator("summary").click()
            expect(part.locator("label").filter(has_text="M704").locator("input")).to_be_checked()
        else:
            expect(admin.locator("#qIdea")).to_have_value("利用等式的性质。")
            expect(admin.locator("#qPitfalls")).to_have_value("两边要同时除以相同的非零数。")
            admin.fill("#qIdea","等式两边同时除以非零系数。")
        with admin.expect_response("**/api/admin/questions/publish") as edited:
            admin.click('#questionForm button[value="publish"]')
        assert edited.value.ok,edited.value.text()
        student.click("#personalTab")
        expect(get("#myResults")).to_contain_text("已发布")
        student.click("#myResults button")
        expect(get("#detailSubmit")).to_be_disabled()
        student.click("#publicTab")
        student.fill("#keyword","391")
        student.click("#query button")
        expect(get("#results")).to_contain_text("391")
        assert not errors,errors
        browser.close()


if __name__=="__main__":
    with TemporaryDirectory() as tmp:
        for k in list(os.environ):
            if k.startswith("STARPLUS_") or k=="REDIS_URL":
                del os.environ[k]
        os.environ.update(STARPLUS_TEST_SQLITE="1",STARPLUS_DATA=tmp)
        from server import app,save_model,assign,Assignment
        from models import Model
        server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=0,log_level="error"))
        thread=Thread(target=server.run,daemon=True)
        thread.start()
        try:
            for _ in range(200):
                if server.started:
                    break
                time.sleep(.05)
            assert server.started
            roles={role:save_model(0,Model(name=role,model=role,url="http://127.0.0.1:1/v1"))["id"]
                   for role in ("vision","coach","diagram")}
            assign(Assignment(**roles))
            meta=dict(stem=STEM,grade=7,subject="数学",has_diagram=False,is_question=True,question_type="计算题")
            solution=dict(idea="利用等式的性质。",steps=["等式两边同除以 17。","391 ÷ 17 = 23。"],
                          answer="x = 23",pitfalls=["两边要同时除以相同的非零数。"])
            if MULTI:
                meta["stem"]="完成以下两问。\n（1）"+STEM+"\n（2）求 x+1 的值。"
                solution=dict(parts=[dict(solution,id="q1",status="solved"),
                    dict(id=PART,status="solved",idea="代入求值。",steps=["将 x=23 代入。","23+1=24。"],
                         answer="24",pitfalls=["不要漏掉常数项。"])])
                if TREE:
                    meta["stem"]="完成以下两问。\n（1）"+STEM+"\n（2）将第一问的结果代入。\n①求 x+1 的值。\n②求 x+2 的值。"
                    solution["parts"].append(dict(solution["parts"][1],id="q2_2",answer="25",
                                                   steps=["将 x=23 代入。","23+2=25。"]))
            with patch("media.ask",return_value=json.dumps(meta)),patch("tutoring.ask",return_value=json.dumps(solution)):
                run("http://127.0.0.1:"+str(server.servers[0].sockets[0].getsockname()[1]),
                    (Path(tmp)/"admin.key").read_text())
            print("Student submission and admin publication UI PASS")
        finally:
            server.should_exit=True
            thread.join(5)
