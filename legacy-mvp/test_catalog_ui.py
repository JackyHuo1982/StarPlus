"""Run directly to exercise the admin interface on temporary desktop data."""
import os
import re
import json
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import time
import uvicorn
from playwright.sync_api import sync_playwright, expect


def run(url,key,editor_key):
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel="msedge",headless=True,chromium_sandbox=True)
        page=browser.new_page(viewport={"width":1280,"height":800})
        errors=[]
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.on("dialog",lambda d:d.accept())
        page.set_default_timeout(5000)
        page.goto(url+"/admin")
        page.fill("#code",key)
        page.click("#login button")
        for control in ("diagram","embedding","coach","vision"):
            expect(page.locator("#"+control)).to_be_visible()
        page.click('[data-tab="points"]')
        page.click("#newPoint")
        for name,v in [("pointCode","NEW"),("pointName","测试考点"),("tip","提示"),("pitfall","易错点")]:
            page.fill("#"+name,v)
        page.click("#pointForm .primary")
        expect(page.locator("#pointDialog")).to_be_hidden()
        page.fill("#search","NEW")
        expect(page.locator("#pointList")).to_contain_text("测试考点")
        page.click("#pointList .text")
        page.click("#published button")
        expect(page.locator("#pointName")).to_have_value("测试考点")
        page.click("#pointDialog .close")
        page.click('[data-tab="bank"]')
        expect(page.locator("#questionCount")).to_contain_text("22")
        with page.expect_download() as sample:
            page.click("#exampleBtn")
        page.set_input_files("#importFile",sample.value.path())
        expect(page.locator("#questionCount")).to_contain_text("25")
        page.fill("#bankSearch","4(x+2)=28")
        for _ in range(30):
            page.click("#refreshBank")
            expect(page.locator("#refreshBank")).to_be_enabled()
            if "有考点建议" in page.locator("#questionList").inner_text():break
        expect(page.locator("#questionList")).to_contain_text("有考点建议")
        page.click("#questionList .quiet")
        expect(page.locator("#suggestions")).to_contain_text("临时编号复核")
        page.get_by_role("button",name="勾选建议考点").click()
        for code in ("M701","M703"):
            expect(page.locator('#qCodes [value="'+code+'"]')).to_be_checked()
        with page.expect_request("**/api/admin/questions/publish") as reviewed:
            page.click("#questionForm .primary")
        assert reviewed.value.post_data_json["recommendation_id"]
        expect(page.locator("#questionDialog")).to_be_hidden()
        png=page.locator("#questionCount").screenshot(type="png")
        page.click("#newQuestion")
        page.fill("#qStem","9x=27")
        page.fill("#qAnswer","x=3")
        page.fill("#qSolution","两边除以 9")
        page.fill("#qSource","自编")
        page.click("#findTags")
        expect(page.locator("#suggestions")).to_contain_text("相似题")
        page.check('#qCodes [value="M704"]')
        def attach():
            page.set_input_files("#qImages",dict(name="test.png",mimeType="image/png",buffer=png))
            expect(page.locator("#qPreview img")).to_be_visible()
        attach()
        page.click("#qPreview button")
        expect(page.locator("#qPreview img")).to_have_count(0)
        attach()
        with page.expect_request("**/api/admin/questions/suggest?*") as proposed:
            page.click("#aiTags")
        assert proposed.value.post_data_json["media_urls"][0].startswith("/api/illustrations/")
        page.get_by_role("button",name="勾选建议考点").click()
        expect(page.locator('#qCodes [value="M704"]')).to_be_checked()
        page.fill("#qStem","9x=27 ")
        with page.expect_request("**/api/admin/questions/draft") as draft:
            page.click("#questionForm button[value=draft]")
        assert not draft.value.post_data_json.get("recommendation_id")
        expect(page.locator("#questionDialog")).to_be_hidden()
        page.fill("#bankSearch","9x=27")
        expect(page.locator("#questionList")).to_contain_text("草稿")
        rows=page.request.get(url+"/api/admin/questions",headers={"x-admin":key}).json()["items"]
        q=next(r for r in rows if r["stem"]=="9x=27")
        picture=url+q["media_urls"][0]
        assert page.request.get(picture).status==404
        page.click("#questionList .quiet")
        preview=page.locator("#qPreview img")
        expect(preview).to_have_attribute("src",re.compile("^blob:"))
        preview.evaluate("img=>img.decode()")
        page.click("#questionForm .primary")
        expect(page.locator("#questionDialog")).to_be_hidden()
        page.fill("#bankSearch","9x=27")
        expect(page.locator("#questionList")).to_contain_text("已发布")
        assert page.request.get(picture).body().startswith(b"\xff\xd8")
        page.click("#questionList .danger")
        expect(page.locator("#questionList")).to_contain_text("草稿")
        assert page.request.get(picture).status==404
        page.click('[data-tab="knowledge"]')
        page.select_option("#focusNode","K04")
        expect(page.locator("#pathView")).to_contain_text("前置 3 层")
        page.select_option("#fromNode","K04")
        page.select_option("#toNode","K01")
        page.click("#edgeForm button")
        expect(page.locator("#toast")).to_contain_text("循环")
        page.click("#newNode")
        page.fill("#nodeCode","K05")
        page.fill("#nodeName","补充知识点")
        page.check('#nodeCodes [value="M701"]')
        page.click("#nodeForm .primary")
        expect(page.locator("#pathView")).to_contain_text("补充知识点")
        for width in (390,1024,1280):
            page.set_viewport_size({"width":width,"height":780})
            for tab in ("models","prompts","points","bank","knowledge","users"):
                page.click('[data-tab="'+tab+'"]')
                assert page.evaluate("document.documentElement.scrollWidth")<=width,(tab,width)
        page.click("#exit")
        page.wait_for_selector("#login")
        requests=[]
        page.on("request",lambda r:requests.append(r.url.split("/api/admin/")[-1]) if "/api/admin/" in r.url else None)
        page.fill("#code",editor_key)
        page.click("#login button")
        expect(page.locator("#bank")).to_be_visible()
        expect(page.locator("#tabs button:visible")).to_have_text("题库")
        expect(page.locator("#models:visible,#prompts:visible,#points:visible,#knowledge:visible,#users:visible")).to_have_count(0)
        expect(page.locator("#questionCount")).to_contain_text("26")
        page.fill("#bankSearch","9x=27")
        page.click("#questionList .quiet")
        expect(page.locator("#chooseMedia")).to_be_hidden()
        expect(page.locator("#qImages")).to_be_disabled()
        expect(page.locator("#qPreview")).to_contain_text("保留已有的 1 张本机配图")
        expect(page.locator('#qCodes [value="M704"]')).to_be_checked()
        page.fill("#qSolution","两边同除以 9，得 x=3。")
        page.click("#questionForm button[value=draft]")
        expect(page.locator("#questionDialog")).to_be_hidden()
        assert set(requests)<={"state","questions","graph","questions/draft"},requests
        headers={"x-admin":editor_key,"x-starplus":"1"}
        restricted=page.request.get(url+"/api/admin/state",headers=headers).json()
        assert restricted["editorial_only"] and restricted["points"]
        assert not any(restricted[k] for k in ("roles","models","versions"))
        rows=page.request.get(url+"/api/admin/questions",headers=headers).json()["items"]
        edited=next(r for r in rows if r["stem"]=="9x=27")
        assert "得 x=3" in edited["solution"] and edited["media_urls"]==q["media_urls"]
        for denied in ("assign","point/publish","edges/save","illustrations"):
            assert page.request.post(url+"/api/admin/"+denied,headers=headers,data={}).status in (401,403)
        assert not errors,errors
        browser.close()


if __name__=="__main__":
    with TemporaryDirectory() as tmp:
        os.environ["STARPLUS_TEST_SQLITE"]="1"
        os.environ.update(STARPLUS_DATA=tmp,STARPLUS_DATABASE_URL="",REDIS_URL="",STARPLUS_PUBLIC="0",STARPLUS_S3_BUCKET="")
        from server import app, save_model, assign, Assignment
        from models import Model
        server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=0,log_level="error"))
        thread=Thread(target=server.run,daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:break
                time.sleep(.05)
            mid=save_model(0,Model(name="local",model="catalog",url="http://127.0.0.1:1/v1"))["id"]
            assign(Assignment(vision=None,coach=mid))
            result=json.dumps({"picks":[{"index":1,"confidence":.99,"reason":"临时编号复核"}]})
            with patch("models.ask",return_value=result):
                run("http://127.0.0.1:"+str(server.servers[0].sockets[0].getsockname()[1]),
                    (Path(tmp)/"admin.key").read_text(),(Path(tmp)/"tag-editor.key").read_text())
            print("Admin catalog UI PASS")
        finally:
            server.should_exit=True
            thread.join(5)
