"""Run a fresh server and Edge against temporary data, with no paid API calls."""
import os
import tempfile
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import time
from pathlib import Path
import uvicorn
from playwright.sync_api import sync_playwright, expect

seen=[]
compiled=[]
class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass
    def do_POST(self):
        assert self.path=="/v1/chat/completions"
        assert self.headers.get("Authorization")=="Bearer test-secret-only"
        body=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        content=body["messages"][-1]["content"]
        reply="OK"
        if isinstance(content,list):
            assert content[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
            seen.append("image")
            reply=json.dumps({"stem_md":"某班有三组，每组六名学生，共有多少名学生？","has_diagram":False,
                              "is_question":True,"grade":"primary","subject":"数学","question_type":"计算题"})
        elif "评估当前步骤讲解" in body["messages"][0]["content"]:
            assert "组数" in content
            seen.append("judge_step")
            reply=json.dumps(dict(a=4,b=4,reason="只解释当前步骤。"))
        elif '"step"' in content:
            seen.append("explain")
            reply="3 表示组数，6 表示每组人数。"
        elif "每项一分" in body["messages"][0]["content"]:
            assert "最终答案正确" in body["messages"][0]["content"]
            assert "18 人" in content and "易错点" in content
            seen.append("judge")
            reply=json.dumps(dict(a=4,b=4,reason="两份解答都给出了四项。"))
        elif content!="连接测试":
            seen.append("coach")
            compiled.append(body["messages"][0]["content"])
            reply=json.dumps(dict(idea="每组人数相同，可用乘法。",
                steps=["共有三组，每组六人。","三组共有 3 × 6 = 18 人。"],
                answer="18 人",pitfalls=["不能把组数和人数相加。"]))
        else:
            seen.append("test")
        raw=json.dumps({"choices":[{"message":{"content":reply}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.end_headers()
        self.wfile.write(raw)

with tempfile.TemporaryDirectory() as tmp:
    fixture=ThreadingHTTPServer(("127.0.0.1",0),Fixture)
    threading.Thread(target=fixture.serve_forever,daemon=True).start()
    for name in ("STARPLUS_DATABASE_URL","REDIS_URL","STARPLUS_S3_BUCKET","STARPLUS_PUBLIC"):
        os.environ.pop(name,None)
    os.environ["STARPLUS_TEST_SQLITE"]="1"
    os.environ["STARPLUS_DATA"]=tmp
    from server import app
    server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=0,log_level="error"))
    thread=threading.Thread(target=server.run,daemon=True)
    thread.start()
    for _ in range(100):
        if server.started: break
        time.sleep(.05)
    url="http://127.0.0.1:"+str(server.servers[0].sockets[0].getsockname()[1])
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel="msedge",headless=True,chromium_sandbox=True)
        p=browser.new_page(viewport={"width":1330,"height":920})
        p.set_default_timeout(3500)
        errors=[]
        p.on("pageerror",lambda e:errors.append(str(e)))
        p.on("dialog",lambda d:d.accept())
        def click(s):p.locator(s).first.click()
        def fill(s,v):p.fill(s,v)
        def contains(s,v):p.locator(s).filter(has_text=v).first.wait_for()
        def use_equation():
            expect(p.locator("#samplePanel")).to_be_visible()
            questions=p.request.get(url+"/api/questions?subject=数学&grade=7").json()["items"]
            assert questions
            for _ in questions:
                if p.locator("#example").inner_text()=="3(x-2)=12":
                    click("#use")
                    return
                click("#change")
            raise AssertionError("Published equation not found in examples")
        def width(w):
            p.set_viewport_size({"width":w,"height":860})
            assert p.evaluate("document.documentElement.scrollWidth")<=w
        def snap(name):
            if os.getenv("STARPLUS_CHECK_IMAGES"):
                p.screenshot(path=str(Path(os.environ["STARPLUS_CHECK_IMAGES"])/(name+".png")),full_page=True)
        source=Path(__file__).resolve().parents[1]/"starplus_1_0_architecture.html"
        if source.exists():
            p.goto(source.as_uri())
            print("Diagram",p.locator(".node").count(),p.locator("#edgesLayer path").count())
            click("#node-client_ui")
            print("web-view tags parsed as HTML",p.locator("#detailPanel web-view").count())
            click("[data-path=offline]")
            print("offline filter selection",p.locator(".detail-name").inner_text())
            width(390)
            print("stage width",p.locator("#diagramStage").evaluate("e=>e.offsetWidth"))
        p.goto(url)
        width(1330)
        snap("home")
        width(390)
        snap("mobile")
        use_equation()
        contains("#finalAnswer","6")
        assert p.locator("#steps > li").count()>=2
        assert p.locator("#idea").inner_text() and p.locator("#pitfalls > li").count()
        assert not p.locator("#answer,#submit,#hint,#again").count()
        contains("#points","乘法分配律")
        click("#save")
        contains("#save","已加入")
        click("[data-tab=book]")
        contains("#list","3(x-2)=12")
        click("#list .primary")
        contains("#finalAnswer","6")
        assert p.request.get(url+"/api/book").json()["stats"]["total"]==0
        print("Student OK")
        p.goto(url+"/admin")
        fill("#code",(Path(tmp)/"admin.key").read_text())
        click("#login button")
        click("#newModel")
        fill("#modelName","演示模型")
        fill("#url",f"http://127.0.0.1:{fixture.server_port}/v1")
        fill("#modelID","test-1")
        fill("#key","test-secret-only")
        fill("#maxTokens","3072")
        p.select_option("#visionFormat","json_schema")
        click("#modelForm .primary")
        contains("#modelList","已设密钥")
        click("#modelList .quiet:nth-of-type(2)")
        assert p.input_value("#key")==""
        assert p.input_value("#maxTokens")=="3072" and p.input_value("#visionFormat")=="json_schema"
        click("#modelDialog .close")
        click("#modelList .quiet")
        contains("#toast","文本接口已响应")
        p.select_option("#vision","1")
        p.select_option("#coach","1")
        click("#apply")
        contains("#toast","任务分配已更新")
        tab=browser.new_page()
        tab.set_default_timeout(3500)
        tab.on("dialog",lambda d:d.accept())
        tab.goto(url)
        image=tab.locator(".paper").screenshot(type="png")
        tab.set_input_files("#photo",dict(name="sample.png",mimeType="image/png",buffer=image))
        expect(tab.locator("#permissionDialog")).to_have_count(0)

        expect(tab.locator("#problem")).to_contain_text("每组六名学生")
        expect(tab.locator("#idea")).to_contain_text("可用乘法")
        expect(tab.locator("#steps > li")).to_have_count(2)
        expect(tab.locator("#finalAnswer")).to_contain_text("18 人")
        expect(tab.locator("#pitfalls")).to_contain_text("不能把组数和人数相加")
        first=tab.locator("#steps .step-card").first
        first.focus()
        first.get_by_role("button",name="完全不理解").click()
        expect(first.locator(".explanation-body")).to_contain_text("组数")
        first.get_by_role("button",name="非常理解").click()
        expect(first.locator(".step-state")).to_contain_text("非常理解")
        first.get_by_role("button",name="完全不理解").click()
        expect(first.locator(".explanation-body")).to_contain_text("组数")
        tab.close()
        assert seen==["test","image","coach","explain"],seen
        p.set_input_files("#modelList .test-image input",dict(name="probe.png",mimeType="image/png",buffer=image))
        contains("#toast","字段检查通过")
        print("Loopback model transport and image opt-in OK")
        click("[data-tab=prompts]")
        expect(p.locator("#kind")).to_have_value("solve")
        expect(p.locator("#assess")).to_be_visible()
        fill("#testInput","某班有三组，每组六名学生，共有多少名学生？")
        click("#assess")
        expect(p.locator("#result")).to_contain_text("4/4",timeout=18000)
        for part in ("解题思路","详细步骤","最终答案","易错点","18 人"):
            assert part in p.locator("#result").inner_text()
        assert seen[-3:]==["coach","coach","judge"],seen
        click("#ruleTester summary")
        p.select_option("#ruleType","证明题")
        fill("#ruleStem","证明两条边相等。")
        click("#rulePreview")
        contains("#compiled","math_proof")
        contains("#compiled","text_only")
        p.check("#ruleDiagram")
        click("#rulePreview")
        contains("#compiled","diagram_guardrail")
        p.uncheck("#ruleDiagram")
        p.select_option("#kind","rule:math_proof")
        click("#compare")
        contains("#result","18 人")
        p.select_option("#kind","rule:physics_choice")
        expect(p.locator("#ruleSubject")).to_have_value("物理")
        expect(p.locator("#ruleType")).to_have_value("选择题")
        expect(p.locator("#draft")).to_have_value("")
        fill("#ruleStem","下列哪个单位表示力？ A. N B. s")
        click("#rulePreview")
        contains("#compiled","物理:v")
        before=p.locator("#compiled p").first.inner_text()
        marker="核对物理量与各选项单位。不要给步骤重复编号。"
        fill("#draft",marker)
        click("#draftPreview")
        contains("#compiled","physics_choice:v")
        contains("#compiled",marker)
        candidate=p.locator("#compiled p").first.inner_text()
        click("#saveDraft")
        contains("#history","使用通用学科与题型规则")
        click("#rulePreview")
        contains("#compiled","物理:v")
        assert p.locator("#compiled p").first.inner_text()==before
        click("#compare")
        contains("#result","18 人")
        assert compiled[-2:]==[before,candidate]
        click("#publish")
        contains("#history",marker)
        click("#rulePreview")
        contains("#compiled",marker)
        assert p.locator("#compiled p").first.inner_text()==candidate
        click("#history button")
        expect(p.locator("#draft")).to_have_value("")
        click("#rulePreview")
        contains("#compiled","物理:v")
        assert p.locator("#compiled p").first.inner_text()==before
        print("Composite draft, model payload parity, publish and fallback OK")
        for kind in ("explain_hint","explain_deep"):
            p.select_option("#kind",kind)
            original=p.input_value("#draft")
            fill("#draft",original+"\n保持当前讲解范围。")
            fill("#testInput","某班有三组，每组六名学生。| 3 × 6 = 18 人。")
            click("#compare")
            contains("#result","组数")
            click("#assess")
            contains("#result","4/4")
            fill("#publishEvidence","按单步范围复核")
            click("#publish")
            contains("#history","保持当前讲解范围")
            contains("#history","按单步范围复核")
            click("#history button")
            expect(p.locator("#draft")).to_have_value(original)
        p.select_option("#kind","solve")
        click("[data-tab=models]")
        p.select_option("#vision","")
        p.select_option("#coach","")
        click("#apply")
        expect(p.locator("#apply")).to_be_enabled()
        click("#modelList .danger")
        contains("#modelList","尚未添加")
        click("[data-tab=prompts]")
        expect(p.locator("#kind")).to_have_value("solve")
        assert not p.locator("#kind option[value=coach],#kind option[value=diagram]").count()
        original=p.input_value("#draft")
        assert original.strip()
        old_version=p.locator("#ver").inner_text()
        fill("#draft",original+"\n注意区分题设条件与结论。")
        click("#publish")
        contains("#history","注意区分题设条件与结论")
        assert old_version!=p.locator("#ver").inner_text()
        click("#history button")
        expect(p.locator("#draft")).to_have_value(original)
        expect(p.locator("#ver")).to_have_text(old_version)
        fill("#draft","先分析条件。")
        click("#improve")
        contains("#toast","修改建议")
        assert len(p.input_value("#draft"))>7
        rule_values=p.locator("#kind optgroup option").evaluate_all("options=>options.map(o=>o.value)")
        assert {"rule:base_kernel","rule:primary","rule:math_proof","rule:text_only","rule:物理"}<=set(rule_values)
        p.select_option("#kind","rule:物理")
        original=p.input_value("#draft")
        expect(p.locator("#assess")).to_be_hidden()
        fill("#draft","结合图像核对物理量与国际单位。")
        click("#saveDraft")
        contains("#toast","草稿已保存")
        click("#publish")
        contains("#history","结合图像核对物理量")
        click("#history button")
        expect(p.locator("#draft")).to_have_value(original)
        p.select_option("#kind","solve")
        expect(p.locator("#compare")).to_be_visible()
        expect(p.locator("#assess")).to_be_visible()
        click("[data-tab=points]")
        click("#newPoint")
        fill("#pointCode","M777")
        fill("#pointName","括号自检")
        fill("#tip","验收样本")
        fill("#pitfall","符号")
        click("#pointDialog .primary")
        contains("#pointList","括号自检")
        fill("#search","M777")
        click("#pointList button")
        fill("#tip","修订后的提示")
        click("#pointDialog .primary")
        p.locator("#pointDialog").wait_for(state="hidden")
        fill("#search","")
        width(390)
        width(1330)
        snap("admin")
        # The published equation already has three teachers' tags. Explicitly
        # link the revised tag so it is eligible for the three-card display.
        click("[data-tab=bank]")
        fill("#bankSearch","3(x-2)=12")
        click("#questionList .quiet")
        p.uncheck('#qCodes [value="M705"]')
        p.check('#qCodes [value="M777"]')
        click("#questionForm .primary")
        p.locator("#questionDialog").wait_for(state="hidden")
        print("Admin OK")
        p.goto(url)
        use_equation()
        contains("#finalAnswer","6")
        contains("#points","修订后的提示")
        click("#account button")
        fill("dialog[open] input[name=username]","联调学生")
        fill("dialog[open] input[name=password]","demo-pass-998")
        click("dialog[open] button[value=register]")
        contains("#account","联调学生")
        click("[data-tab=book]")
        assert "3(x-2)=12" not in p.locator("#list").inner_text()
        p.goto(url+"/admin")
        fill("#code",(Path(tmp)/"admin.key").read_text())
        click("#login button")
        click("[data-tab=users]")
        contains("#users","联调学生")
        click("#users .record button")
        contains("#users","已冻结")
        p.goto(url)
        contains("#account","登录")
        print("Registration, account isolation and session revocation OK")
        assert not errors,errors
        print("Published update visible in student page. PASS")
        browser.close()
    server.should_exit=True
    thread.join(5)
    fixture.shutdown()
    fixture.server_close()
