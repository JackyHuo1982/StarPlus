"""Edge integration tests. Run as a standalone script, using a fresh local database."""
import os
import base64
import json
from pathlib import Path
from unittest.mock import patch
import tempfile
import threading
import time

import uvicorn
from playwright.sync_api import sync_playwright, expect


def exercise(url):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True, chromium_sandbox=True)
        page = browser.new_page(viewport={"width": 1330, "height": 900})
        page.set_default_timeout(6000)
        errors, remote = [], []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: d.accept())
        page.on("request", lambda r: remote.append(r.url) if r.url.startswith("http") and not r.url.startswith(url + "/") else None)
        page.on("request", lambda r: errors.append("Unexpected practice record") if r.url==url+"/api/finish" else None)
        page.on("console", lambda msg: errors.append(msg.text[:200]) if msg.type == "error" else None)
        get = page.locator

        def width(w, name=None):
            page.set_viewport_size({"width":w, "height":860})
            assert page.evaluate("document.documentElement.scrollWidth") <= w
            if name and os.getenv("STARPLUS_CHECK_IMAGES"):
                page.screenshot(path=str(Path(os.environ["STARPLUS_CHECK_IMAGES"]) / (name+".png")),full_page=True)

        posts=[]
        page.on("request",lambda r:posts.append(r.url) if r.method=="POST" else None)
        page.goto(url)
        expect(get("#entry")).to_be_hidden()
        with page.expect_file_chooser():
            page.click("#start")
        assert not any(old in get("body").inner_text() for old in ("学生自习室","拍题辅导","教学计划","今日复习"))
        expect(get("#answer,#submit,#hint,#again")).to_have_count(0)
        published=page.request.get(url+"/api/questions?grade=7&subject=数学").json()["items"]
        expect(get("#example")).to_have_text(published[0]["stem"])
        get("#change").click()
        expect(get("#example")).to_have_text(published[1]["stem"])
        with page.expect_response("**/api/questions?*"):
            get("#grade").select_option("1")
        expect(get("#samplePanel")).to_be_hidden()
        expect(get("#example")).to_have_text("")
        expect(get("#sampleMedia img")).to_have_count(0)
        assert get("#home .work").evaluate("e=>e.offsetWidth===e.parentElement.offsetWidth")
        get("#grade").select_option("7")
        expect(get("#example")).to_have_text(published[0]["stem"])
        assert not posts,posts
        width(1330, "student")
        width(390, "student-mobile")
        photo = get(".paper").screenshot(type="png")
        import catalog, media
        from store import db
        raw=media.jpeg(media.decode("data:image/jpeg;base64,"+base64.b64encode(
            get(".paper").screenshot(type="jpeg")).decode()))
        illustration=media.save(None,raw,illustration=True)
        with db(True) as conn:
            catalog.save(conn,catalog.Question(stem="根据题库配图写出方程。",subject="数学",grade=7,
                         answer="3(x-2)=12",solution="对照图中的等式。",source="本地界面测试",codes=["M701"],
                         media_urls=["/api/illustrations/"+illustration,"https://example.invalid/picture"]),True)
        page.set_input_files("#photo",dict(name="sample.png",mimeType="image/png",buffer=photo))
        page.click("#crop")
        bounds = get("#cropCanvas").bounding_box()
        page.mouse.move(bounds["x"]+1,bounds["y"]+1)
        page.mouse.down()
        page.mouse.move(bounds["x"]+bounds["width"]*.85,bounds["y"]+bounds["height"]*.85)
        page.mouse.up()
        page.click("#applyCrop")
        expect(get("#cloud,#withImage,#embedding")).to_have_count(0)
        page.click("#clear")
        expect(get("#entry")).to_be_hidden()
        page.set_input_files("#photo",dict(name="sample.png",mimeType="image/png",buffer=photo))
        expect(get("#entry")).to_be_visible()
        sample = r"""分数 $\frac{2}{3}$ 和 $\ce{2H2 + O2 -> 2H2O}$
<coord_calc>隐藏的草稿</coord_calc>
@@@smiles
CCO
@@@
@@@plot
{"fn":"x^2-1","points":[[1,0,"A"]]}
@@@
@@@svg
<svg viewBox="0 0 90 60"><script>alert(1)</script><path d="M10,10 L60,40" stroke="red" onload="alert(2)" /><image href="https://example.invalid/x" /></svg>
@@@""".replace("@@@",chr(96)*3)
        page.fill("#stem", sample)
        page.click("#removePhoto")
        assert get("#typeset .katex").count()==2
        assert get("#typeset figure>svg").count()==3, get("#typeset").inner_text()
        assert get("#typeset script,#typeset [onload],#typeset image").count()==0
        assert "隐藏的草稿" not in get("#typeset").inner_text()
        expect(get("#start")).to_contain_text("解题")
        assert page.evaluate(r"""()=>{
            const node=document.createElement('div'), draw=t=>Science.render(node,t,true);
            const prefix='## 观察\n**先看 $x^2$**\n';
            const fence=String.fromCharCode(96).repeat(3);
            draw(prefix+'<coord_ca');
            if(node.textContent.includes('coord')||!node.querySelector('strong .katex'))return false;
            draw(prefix+'<coord_calc>不能展示');
            if(node.textContent.includes('不能展示'))return false;
            draw(prefix+fence+'svg\n<svg><circle r="8"/>');
            if(node.querySelector('svg')||!node.querySelector('.badge'))return false;
            const complete=prefix+fence+'svg\n<svg><circle r="8"/></svg>'+fence;
            draw(complete+'$\\frac{1}');
            const fig=node.querySelector('figure');
            if(!fig||node.textContent.includes('frac'))return false;
            draw(complete+'$\\frac{1}{2}$');
            return node.querySelector('figure')===fig&&node.querySelectorAll('.katex').length===2;
        }"""
        )
        width(390, "student-render")
        page.fill("#stem","王老师带来一件未标注大小的礼物，请算出礼物的体积。")
        page.click("#start")
        expect(get("#unavailable")).to_be_visible()
        expect(get("#finalAnswer")).to_be_hidden()
        page.click("#back")
        page.fill("#stem","3(x-2)=12")
        page.click("#start")
        expect(get("#poster")).to_be_enabled()
        expect(get("#finalAnswer")).to_contain_text("6")
        assert get("#steps > li").count()>=2
        assert get("#idea").inner_text().strip() and get("#pitfalls > li").first.inner_text().strip()
        with page.expect_download() as info:
            page.click("#poster")
        png=info.value.path().read_bytes()
        assert png[:8]==b"\x89PNG\r\n\x1a\n" and b"StarPlus - AI-assisted" in png
        assert int.from_bytes(png[16:20],"big")==1360
        if os.getenv("STARPLUS_CHECK_IMAGES"):
            (Path(os.environ["STARPLUS_CHECK_IMAGES"]) / "student-poster.png").write_bytes(png)
        page.click("[data-tab=bank]")
        get("#bankSubject").select_option("数学")
        expect(get("#results .diagram")).to_be_visible()
        get("#results .record").filter(has_text="题库配图").get_by_role("button",name="查看解答").click()
        expect(get("#original .diagram")).to_be_visible()
        expect(get("#finalAnswer")).to_contain_text("12")
        assert get("#original .diagram").evaluate("e=>e.naturalWidth>0")
        page.click("#back")
        expect(get("#bankMedia .diagram")).to_be_visible()
        page.click("[data-tab=bank]")
        get("#bankSubject").select_option("化学")
        expect(get("#results")).to_contain_text("水分子")
        get("#results .record").filter(has_text="水分子").get_by_role("button",name="查看解答").click()
        expect(get("#points")).to_contain_text("分子中的原子数")
        expect(get("#finalAnswer")).to_contain_text("6 个")
        expect(get("#steps")).to_contain_text("水分子")
        page.click("#feedback")
        page.fill("#note","需要补充例子")
        page.click("#send")
        expect(get("#toast")).to_contain_text("已提交反馈")
        page.fill("#diagnosis","看漏下标")
        page.click("#save")
        expect(get("#save")).to_contain_text("已加入")
        width(390,"student-solution")
        page.click("[data-tab=book]")
        expect(get("#list")).to_contain_text("看漏下标")
        page.click("#list .primary")
        expect(get("#diagnosis")).to_have_value("看漏下标")
        expect(get("#finalAnswer")).to_contain_text("6 个")
        get("#points").get_by_text("知识星河").first.click()
        expect(get("#path")).to_contain_text("化学")
        get("#concepts").get_by_text("变式推荐").first.click()
        expect(get("#concepts .choice").first).to_be_visible()
        width(390, "student-graph")
        get("#concepts").get_by_text("同考点").first.click()
        expect(get("#results")).to_contain_text("水分子")
        page.click("[data-tab=stars]")
        page.fill("#starQuery","分子中的原子数")
        get("#starSky [data-subject=化学]").click()
        expect(get("#starList")).to_contain_text("分子中的原子数")
        width(390,"student-stars")
        get("#starList").get_by_text("知识星河").first.click()
        expect(get("#graph h1")).to_have_text("知识星河")
        expect(get("#concepts")).to_contain_text("分子中的原子数")
        page.click("[data-tab=stars]")
        get("#starList").get_by_text("同考点题目").first.click()
        expect(get("#results")).to_contain_text("水分子")
        get("#results .record").first.get_by_text("关联考点").click()
        expect(get("#starTitle")).to_have_text("关联考点")
        get("#starList").get_by_text("知识星河").first.click()
        get("#concepts").get_by_text("考点星空").first.click()
        expect(get("#starList")).to_contain_text("分子中的原子数")
        check_photo_server(page,photo,url)
        check_consent(page,photo,illustration,url)
        assert not errors and not remote,(errors,remote)
        browser.close()


def check_photo_server(page,photo,url):
    """Exercise the real decoding, cropping, SSE routing and text retry with fake model calls."""
    import media, tutoring, server
    from models import Model
    ids={k:server.save_model(0,Model(name=k,model=k,url="http://127.0.0.1:1/v1"))["id"]
         for k in ("vision","coach","diagram")}
    server.assign(server.Assignment(**ids))
    seen=[]
    def perception(cfg,prompt,body,*args,**kwargs):
        assert body[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        seen.append(cfg.model)
        return json.dumps(dict(stem_md="如图，两个边长 2 厘米的正方形拼成矩形，求矩形周长。",grade=8,subject="数学",
                              boxes=[[.1,.1,.8,.8]],has_diagram=True,uncertain=[]))
    def coach(cfg,prompt,body,stream=False,on_delta=None,**kwargs):
        seen.append(cfg.model)
        if cfg.model=="diagram":
            assert body[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        else:
            assert isinstance(body,str) and "修改后" in body
        answer=json.dumps(dict(idea="标记相等的边，按长方形周长公式计算。",
                               steps=["拼成的矩形长为 4 厘米，宽为 2 厘米。","周长为 $2(4+2)=12$ 厘米。"],
                               answer="12 厘米",pitfalls=["留意共用边，不能重复计入周长。"]),ensure_ascii=False)
        if on_delta:
            for i in range(0,len(answer),8):
                on_delta(answer[i:i+8])
        return answer
    with patch.object(media,"ask",perception),patch.object(tutoring,"ask",coach):
        page.goto(url)
        page.set_input_files("#photo",dict(name="direct.png",mimeType="image/png",buffer=photo))
        expect(page.locator("#permissionDialog")).to_have_count(0)

        expect(page.locator("#idea")).to_contain_text("标记相等的边")
        expect(page.locator("#steps .katex")).to_be_visible()
        expect(page.locator("#finalAnswer")).to_contain_text("12 厘米")
        expect(page.locator("#pitfalls")).to_contain_text("留意共用边")
        expect(page.locator("#original .crops img")).to_be_visible()
        assert page.locator("#original .crops img").evaluate("e=>e.naturalWidth>0")
        page.click("#proofread")
        page.fill("#stem","修改后，两个边长 2 厘米的正方形拼成矩形，求矩形周长。")
        page.click("#removePhoto")
        page.click("#start")
        expect(page.locator("#log")).to_contain_text("标记相等的边")
        assert seen==["vision","diagram","coach"],seen
    server.assign(server.Assignment(vision=None,coach=None,diagram=None))
    page.goto(url)
    page.set_input_files("#photo",dict(name="sample.png",mimeType="image/png",buffer=photo))
    expect(page.locator("#entry")).to_be_visible()
    page.fill("#stem","x^2=4")
    page.click("#removePhoto")
    page.click("#start")
    expect(page.locator("#finalAnswer")).to_contain_text("2")
    expect(page.locator("#log")).to_contain_text("已验算")
    expect(page.locator("#answer,#submit,#again")).to_have_count(0)
    page.set_viewport_size({"width":1280,"height":860})
    pickers=[]
    page.on("filechooser",lambda picker:pickers.append(picker))
    page.click("#retake")
    expect(page.locator("#photoLabel")).to_be_visible()
    expect(page.locator("#stem")).to_have_value("")
    assert not pickers


def check_consent(page,photo,illustration,url):
    """Intercept all model-bound routes; no provider or API key is used."""
    turns=[]
    reads=[]
    ambiguous=True
    malformed=False
    def mock(route):
        path=route.request.url
        if path.endswith("/options"):
            response=dict(vision=5,coach=8,diagram=9,embedding=10)
        elif path.endswith("/read"):
            reads.append(path)
            assert route.request.post_data_json["model_id"]==5
            assert not ({"subject","grade","school_stage"} & route.request.post_data_json.keys())
            response=dict(stem="如图，求面积。",subject="数学",grade=7,has_diagram=True,
                          asset_id="fixture",uncertain=["核对长度"])
        else:
            turns.append((path,route.request.post_data_json))
            submitted=turns[-1][1]
            assert submitted["action"]=="solve"
            frames=[("solve_started",dict(solve_id="fixture"))]
            if submitted.get("image"):
                perceived=dict(stem="如图，求面积。",subject="数学",grade=8,question_type="计算题",
                               asset_id="direct",has_diagram=True,cropped_diagrams=["/api/assets/cropped"],
                               uncertain=["请检查图中单位"] if ambiguous else [])
                frames.append(("perception_done",perceived))
            if submitted.get("image") and perceived["uncertain"]:
                frames.extend([("needs_confirmation",perceived),
                               ("solve_done",dict(status="needs_confirmation",solve_id="fixture"))])
            else:
                idea="观察边长。"
                if submitted.get("attempt"):
                    idea="换用分割法。" if "换" in submitted["attempt"] else "因为两边垂直。"
                solution=dict(idea=idea,steps=["长 4，宽 2。","长乘宽得到 8。"],
                              answer="8 平方厘米",pitfalls=["统一长度单位。"])
                if malformed:
                    solution.update(answer="这一答案不可展示",steps=[])
                frames.extend([
                    ("exam_points_ready",[dict(name="矩形面积",tip="观察图形",pitfall="核对单位")]),
                    ("llm_chunk",dict(section="idea",delta="需撤回的草稿")),
                    ("llm_reset",{}),
                    ("llm_chunk",dict(section="idea",delta=idea[:2])),
                    ("llm_chunk",dict(section="idea",delta=idea[2:])),
                    ("verify_done",dict(result="passed",scope="fixture")),
                    ("llm_chunk",dict(source="AI 生成",message=idea,status="solved",solution=solution)),
                    ("solve_done",dict(status="solved",solve_id="fixture"))])
            sse="".join(f"event: {name}\ndata: {json.dumps(payload)}\n\n" for name,payload in frames)
            route.fulfill(content_type="text/event-stream",body=sse)
            return
        route.fulfill(content_type="application/json",body=json.dumps(response))

    for path in ("options","read","v2/solve/**"):
        page.route("**/api/"+path,mock)
    page.route("**/api/assets/cropped",lambda route: route.fulfill(content_type="image/png",body=photo))
    page.goto(url)
    page.click("#reviewFirst")
    page.set_input_files("#photo",dict(name="question.png",mimeType="image/png",buffer=photo))
    expect(page.locator("#recognize")).to_be_visible()
    expect(page.locator("#entry")).to_be_hidden()
    page.click("#recognize")
    expect(page.locator("#permissionDialog")).to_have_count(0)
    expect(page.locator("#readNote")).to_contain_text("核对长度")
    assert len(reads)==1
    page.fill("#stem","如图，求周长。")
    page.click("#start")
    expect(page.locator("#log")).to_contain_text("观察边长。")
    path,payload=turns[-1]
    assert path.endswith("/solve/stream") and payload["model_id"]==9
    assert payload["embedding_id"]==10 and payload["asset_id"]=="fixture"
    page.click("#back")
    page.click("#use")
    expect(page.locator("#log")).to_contain_text("观察边长。")
    payload=turns[-1][1]
    assert payload["model_id"]==8 and payload["embedding_id"]==10 and not payload["asset_id"]
    page.click("[data-tab=bank]")
    page.locator("#bankSubject").select_option("数学")
    page.locator("#results .record").filter(has_text="题库配图").get_by_role("button",name="查看解答").click()
    expect(page.locator("#log")).to_contain_text("观察边长。")
    payload=turns[-1][1]
    assert payload["model_id"]==9 and payload["has_diagram"] and payload["question_id"]
    assert payload["asset_id"] is None and illustration not in str(payload)

    page.goto(url)
    page.set_input_files("#camera",dict(name="capture.png",mimeType="image/png",buffer=photo))
    expect(page.locator("#readNote")).to_contain_text("请检查图中单位")
    expect(page.locator("#home")).to_be_visible()
    expect(page.locator("#finalAnswer")).to_be_hidden()
    path,submitted=turns[-1]
    assert path.endswith("/solve/stream") and submitted["vision_id"]==5
    assert not ({"subject","grade","school_stage"} & submitted.keys())
    assert submitted["image"].startswith("data:image/jpeg;base64,")
    assert submitted["model_id"]==8 and submitted["diagram_id"]==9
    assert submitted["embedding_id"]==10 and "allow_tutor_image" not in submitted
    page.fill("#stem","求三角形面积。")
    page.click("#start")
    expect(page.locator("#log")).to_contain_text("观察边长。")
    path,submitted=turns[-1]
    assert path.endswith("/solve/stream") and not submitted.get("image")
    assert submitted["asset_id"]=="direct" and submitted["model_id"]==9

    page.click("#back")
    ambiguous=False
    page.set_input_files("#photo",dict(name="new.png",mimeType="image/png",buffer=photo))
    expect(page.locator("#topic")).to_contain_text("八年级")
    expect(page.locator("#original .crops img")).to_be_visible()
    expect(page.locator("#points")).to_contain_text("矩形面积")
    expect(page.locator("#log")).to_contain_text("统一长度单位")
    assert "撤回" not in page.locator("#log").inner_text()
    path,submitted=turns[-1]
    assert submitted["model_id"]==8 and submitted["diagram_id"]==9 and "allow_tutor_image" not in submitted
    assert submitted["vision_id"]==5 and submitted["request_id"]
    assert not submitted.get("attempt")
    page.click("#alternative")
    expect(page.locator("#log")).to_contain_text("换用分割法")
    payload=turns[-1][1]
    assert payload["asset_id"]=="direct" and "image" not in payload and payload["model_id"]==9
    assert "观察边长" in str(payload["exclude_methods"]) and payload["history"]
    assert payload["grade"]==8 and payload["stem"]=="如图，求面积。"
    page.fill("#questionInput","为什么可以用矩形面积公式？")
    page.click("#followup")
    expect(page.locator("#log .mine").last).to_contain_text("为什么可以用矩形面积公式")
    expect(page.locator("#idea")).to_contain_text("因为两边垂直")
    expect(page.locator("#log")).to_contain_text("换用分割法")
    expect(page.locator("#poster")).to_be_enabled()
    assert turns[-1][1]["attempt"]=="为什么可以用矩形面积公式？"
    expect(page.locator("#finalAnswer")).to_contain_text("8 平方厘米")
    assert not page.is_checked("#posterImage")
    with page.expect_download() as no_image:
        page.click("#poster")
    page.check("#posterImage")
    with page.expect_download() as with_image:
        page.click("#poster")
    before=no_image.value.path().read_bytes()
    after=with_image.value.path().read_bytes()
    assert int.from_bytes(after[20:24],"big")>int.from_bytes(before[20:24],"big")
    assert b"StarPlus - AI-assisted" in after
    page.click("#proofread")
    page.fill("#stem","修改后的题干")
    page.click("#removePhoto")
    page.click("#start")
    expect(page.locator("#log")).to_contain_text("观察边长。")
    path,submitted=turns[-1]
    assert submitted["model_id"]==8 and submitted["embedding_id"]==10
    assert path.endswith("/text/stream") and submitted["intent"]=="edit"
    assert submitted["parent_solve_id"]=="fixture" and submitted["source_revision"]==2
    assert not any(submitted.get(k) for k in ("asset_id","allow_tutor_image","vision_id","image"))
    malformed=True
    page.click("#back")
    page.click("#start")
    expect(page.locator("#unavailable")).to_be_visible()
    expect(page.locator("#log")).not_to_contain_text("这一答案不可展示")
    expect(page.locator("#finalAnswer")).to_be_hidden()
    malformed=False
    page.get_by_role("button",name="再试一次").click()
    expect(page.locator("#finalAnswer")).to_contain_text("8 平方厘米")
    expect(page.locator("#privacy")).to_have_count(0)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        for key in list(os.environ):
            if key.startswith("STARPLUS_") and key!="STARPLUS_CHECK_IMAGES":
                del os.environ[key]
        os.environ.pop("REDIS_URL",None)
        os.environ["STARPLUS_TEST_SQLITE"]="1"
        os.environ["STARPLUS_DATA"]=tmp
        from server import app
        server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=0,log_level="error"))
        thread=threading.Thread(target=server.run,daemon=True)
        thread.start()
        try:
            for _ in range(200):
                if server.started: break
                time.sleep(.05)
            exercise("http://127.0.0.1:"+str(server.servers[0].sockets[0].getsockname()[1]))
            print("Student UI PASS")
        finally:
            server.should_exit=True
            thread.join(6)


if __name__ == "__main__":
    main()
