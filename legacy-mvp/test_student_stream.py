"""Browser checks against a gated loopback SSE fixture. Uses no database or provider."""
import json
import mimetypes
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


WEB = Path(__file__).resolve().parent / "web"


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def response(self, data, mime="application/json"):
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        examples = {
            "/api/me":{"user":None},
            "/api/book":{"items":[],"stats":{"total":0,"independent":0}},
            "/api/options":{"vision":5,"diagram":6,"coach":7},
            "/api/photo-index":{},
        }
        if self.path in examples:
            return self.response(json.dumps(examples[self.path]).encode())
        name = "index.html" if self.path == "/" else self.path.removeprefix("/static/")
        path = (WEB / name).resolve()
        if not path.is_relative_to(WEB) or not path.is_file() or path.suffix not in (".js",".css",".woff2",".html",".svg"):
            return self.send_error(404)
        self.response(path.read_bytes(),mimetypes.guess_type(name)[0] or "application/octet-stream")

    def do_POST(self):
        request=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path=="/api/v2/solves/demo/cancel":
            self.server.cancelled.set()
            return self.response(b'{}')
        if self.path!="/api/v2/solve/stream":
            return self.send_error(404)
        self.server.requests.append(request)
        self.send_response(200)
        self.send_header("Content-Type","text/event-stream")
        self.end_headers()

        def send(event, data):
            raw=json.dumps(data,ensure_ascii=False)
            frame=f"event: {event}\r\ndata: {raw}\r\n\r\n".encode()
            for offset in range(0,len(frame),7):
                self.wfile.write(frame[offset:offset+7])
            self.wfile.flush()

        stages=self.server.stages
        send("solve_started",{"solve_id":"demo"})
        send("perception_done",{"stem":"长为 4 厘米，宽为 3 厘米，求面积。","grade":7,"subject":"数学",
                                "asset_id":"demo","question_type":"计算题","has_diagram":False,"uncertain":[]})
        if len(self.server.requests)==3:
            send("diagram_ready",{"cropped_diagrams":["/api/assets/detail"]})
            self.server.cancelled.wait(5)
            return
        if len(self.server.requests)>3:
            send("llm_chunk",{"message":"用长乘宽。","status":"solved","source":"AI 生成",
                              "solution":{"idea":"先显示解答。","steps":["计算 4 × 3 = 12。"],
                                          "answer":"12 平方厘米","pitfalls":["统一单位。"]}})
            if not self.server.late.wait(8):return
            if self.server.status!="cancelled":
                send("exam_points_ready",[])
            send("solve_done",{"solve_id":"demo","status":"solved","retrieval_status":self.server.status})
            return
        if len(self.server.requests)==1:
            return  # Early disconnect forces a replay with an identical request ID and endpoint.
        if not stages[0].wait(12):return
        send("exam_points_ready",[{"name":"平面图形","tip":"从已知条件入手","pitfall":"统一单位"}])
        send("related_questions",[
            {"stem":"一张长方形卡片长 8 厘米，宽 5 厘米。它的面积是多少平方厘米？"},
            {"stem":"已知正方形的面积为 $36\\,\\mathrm{cm}^2$，求它的周长。"},
            {"stem":"一个长方形花坛的长为 12 米，宽是长的一半。如果沿花坛四周铺一圈宽 1 米的小路，小路的面积是多少平方米？"},
        ])
        if not stages[1].wait(12):return
        send("llm_chunk",{"section":"idea","delta":"先画图。<coord_calc>草稿不可见"})
        send("llm_chunk",{"section":"idea","delta":"</coord_calc>\x60\x60\x60svg\n<svg><circle"})
        if not stages[2].wait(12):return
        send("llm_reset",{})
        if not stages[3].wait(12):return
        send("llm_chunk",{"message":"用长乘宽。","status":"solved","source":"AI 生成",
                          "solution":{"idea":"用长乘宽。","steps":["长和宽单位相同。","计算 4 × 3 = 12。"],
                                      "answer":"12 平方厘米","pitfalls":["单位要写平方厘米。"]}})
        send("solve_done",{"solve_id":"demo","status":"solved"})


def main():
    server=ThreadingHTTPServer(("127.0.0.1",0),Fixture)
    server.stages=[threading.Event() for _ in range(4)]
    server.requests=[]
    server.cancelled=threading.Event()
    server.late=threading.Event()
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel="msedge",headless=True,chromium_sandbox=True)
            page=browser.new_page(viewport={"width":375,"height":800},user_agent="Android MicroMessenger",
                                  is_mobile=True,has_touch=True)
            page.set_default_timeout(6500)
            errors=[]
            page.on("pageerror",lambda e:errors.append(str(e)))
            page.on("dialog",lambda d:d.accept())
            page.route("**/api/assets/detail",lambda route:route.fulfill(path=WEB/"snap.svg",content_type="image/svg+xml"))
            page.goto("http://127.0.0.1:"+str(server.server_port))
            get=page.locator
            # An empty catalog has no example card. Use the visible viewport as the upload.
            expect(get(".paper")).to_be_hidden()
            photo=page.screenshot(type="png")
            expect(get(".camera")).to_be_visible()
            page.set_input_files("#camera",dict(name="exercise.png",mimeType="image/png",buffer=photo))
            expect(get("#permissionDialog")).to_have_count(0)

            expect(get("#problem")).to_contain_text("求面积")
            expect(get(".brand")).to_have_text("星奕解题")
            assert get("#problem").evaluate("e=>getComputedStyle(e).fontSize")=="16px"
            assert page.evaluate("document.querySelector('#original img').getBoundingClientRect().bottom <= document.querySelector('#problem').getBoundingClientRect().top")
            expect(get("#busyLabel")).to_contain_text("正在生成解答")
            expect(get("#pointStatus")).to_contain_text("正在匹配考点")
            page.emulate_media(reduced_motion="no-preference")
            assert "star-sweep" in get("#pointStatus").evaluate("e=>e.getAnimations({subtree:true}).map(a=>a.animationName)")
            server.stages[0].set()
            expect(get("#points")).to_contain_text("平面图形")
            expect(get("#pointStatus")).to_be_hidden()
            expect(get("#busyLabel")).to_contain_text("正在生成解答")
            effects="document.querySelector('#busy').getAnimations({subtree:true}).map(a=>a.animationName)"
            page.emulate_media(reduced_motion="no-preference")
            assert "star-sweep" in page.evaluate(effects)
            page.click("#stop",trial=True)
            page.emulate_media(reduced_motion="reduce")
            assert "star-sweep" not in page.evaluate(effects)
            page.emulate_media(reduced_motion="no-preference")
            expect(get("#poster")).to_be_disabled()
            assert len(server.requests)==2 and server.requests[0]==server.requests[1]
            submitted=server.requests[0]
            assert submitted["action"]=="solve" and not submitted.get("attempt")
            assert not ({"subject","grade","school_stage","question_type"} & submitted.keys())
            assert submitted["image"] and submitted["vision_id"]==5 and submitted["model_id"]==7
            assert "allow_tutor_image" not in submitted and submitted["diagram_id"]==6
            server.stages[1].set()
            expect(get("#log")).to_contain_text("正在绘制示意图")
            assert "草稿不可见" not in get("#log").inner_text() and not get("#log svg").count()
            server.stages[2].set()
            expect(get("#busyLabel")).to_contain_text("重新核对")
            assert "star-sweep" not in page.evaluate(effects)
            assert "先画图" not in get("#log").inner_text()
            server.stages[3].set()
            expect(get("#idea")).to_contain_text("用长乘宽")
            expect(get("#steps > li")).to_have_count(2)
            expect(get("#finalAnswer")).to_contain_text("12 平方厘米")
            expect(get("#pitfalls")).to_contain_text("单位要写平方厘米")
            assert "先画图" not in get("#log").inner_text()
            assert not get("#answer,#submit,#hint,#again").count()
            assert page.evaluate("document.documentElement.scrollWidth")<=375
            expect(get("#poster")).to_be_enabled()
            expect(get("#busy")).to_be_hidden()
            expect(get("#variants .choice")).to_have_count(3)
            expect(get("#variants .katex").first).to_be_visible()
            page.check("#posterImage")
            page.click("#poster")
            expect(get("#posterPreview")).to_be_visible()
            assert get("#posterPreview").evaluate("e=>e.naturalWidth") == 1360
            page.click("#closePoster")
            expect(get("#posterPreview[src]")).to_have_count(0)
            def check_cleared():
                expect(get("#photoLabel")).to_be_visible()
                expect(get("#entry")).to_be_hidden()
                expect(get("#pointMessage")).to_be_empty()
                expect(get("#points")).to_be_empty()
                expect(get("#stem")).to_have_value("")
                expect(get("#problem")).to_be_empty()
                expect(get("#preview[src],#original img,#figures img,#log>*")).to_have_count(0)
                assert page.evaluate("['camera','photo'].every(id=>!document.getElementById(id).files.length)")
            for width in (320,375):
                page.set_viewport_size({"width":width,"height":800})
                buttons=[get("#"+key).bounding_box() for key in ("followup","alternative","retake")]
                assert len({b["y"] for b in buttons})==1
                assert buttons[0]["x"]<buttons[1]["x"]<buttons[2]["x"]
                assert buttons[2]["x"]+buttons[2]["width"]<=width
            pickers=[]
            page.on("filechooser",lambda picker:pickers.append(picker))
            page.get_by_role("button",name="再拍一张").click()
            check_cleared()
            assert not pickers
            page.set_input_files("#photo",dict(name="exercise.png",mimeType="image/png",buffer=photo))
            expect(get("#original .crops img")).to_be_visible()
            page.click('nav [data-tab="home"]')
            check_cleared()
            assert server.cancelled.wait(3)
            for status in ("empty","timeout","cancelled"):
                server.status=status
                server.late.clear()
                page.set_input_files("#photo",dict(name="exercise.png",mimeType="image/png",buffer=photo))
                expect(get("#log")).to_contain_text("先显示解答")
                expect(get("#pointStatus")).to_contain_text("正在匹配考点")
                server.late.set()
                expect(get("#busy")).to_be_hidden()
                expect(get("#pointStatus")).to_have_text("暂未匹配到合适的考点" if status=="empty" else "考点匹配未完成")
                expect(get("#knowledge")).to_be_hidden()
                page.click('nav [data-tab="home"]')
                check_cleared()
            expect(get("#photoLabel")).to_be_visible()
            expect(get("#start")).to_be_enabled()
            assert not errors,errors
            browser.close()
    finally:
        for stage in server.stages:stage.set()
        server.shutdown()
        server.server_close()
        thread.join(3)
    print("Gated photo SSE, replay, reset and mobile poster preview PASS")


if __name__=="__main__":
    main()
