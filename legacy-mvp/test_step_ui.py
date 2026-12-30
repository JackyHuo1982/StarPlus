"""Exercise the Web/H5 step lifecycle over concurrent loopback POST streams.

This test has no storage or provider dependency. HTTP gates, rather than sleeps,
hold the main answer open while independent explanations and retries are read.
"""
import json
import threading
from http.server import ThreadingHTTPServer

from playwright.sync_api import expect, sync_playwright

from test_student_stream import Fixture


class Steps(Fixture):
    def do_GET(self):
        if self.path == "/api/me" and self.server.profile:
            return self.response(json.dumps({"user": self.server.profile}).encode())
        super().do_GET()

    def event(self, name, data, identity=""):
        raw = json.dumps(data, ensure_ascii=False)
        prefix = "id: " + identity + "\r\n" if identity else ""
        frame = f"{prefix}event: {name}\r\ndata: {raw}\r\n\r\n".encode()
        for offset in range(0, len(frame), 11):
            self.wfile.write(frame[offset:offset + 11])
        self.wfile.flush()

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path.endswith("/step-feedback"):
            self.server.feedback.append(body)
            return self.response(b'{"ok":true}')
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        try:
            if self.path.endswith("/step-explain/stream"):
                self.explain(body)
            else:
                self.solve(body)
        except (ConnectionError, OSError):
            pass  # Switching level or leaving a solve intentionally closes its stream.

    def explain(self, body):
        self.server.children.append(body)
        def send(name, n, **data):
            self.event("explain_" + name, {**body, "seq": n, **data})
        send("started", 1)
        send("chunk", 2, delta="错误步骤", step_id="s8")
        send("chunk", 2, delta="失效版本", revision=0)
        send("chunk", 2, delta="过期请求", request_id="other")
        if body["step_id"] == "s3" and not self.server.failed:
            self.server.failed = True
            return send("error", 2, message="讲解失败")
        send("chunk", 2, delta="关键点拨内容" if body["level"]=="slightly_confused" else "分解公式 $x")
        send("chunk", 2, delta="重复帧")
        if body["step_id"]=="s2" and body["level"]=="completely_lost":
            self.server.late.wait(20)
            send("chunk", 3, delta="过期子流")
        else:
            send("chunk", 3, delta="。" if body["level"]=="slightly_confused" else "=3$。")
        send("done", 4)

    def solve(self, body):
        s = self.server
        cursor = self.headers.get("Last-Event-ID")
        s.turns.append((self.path, body, cursor))
        sid = s.mode
        revision = 1
        seq = 0

        def send(name, data, *, version=None):
            nonlocal seq
            seq += 1
            self.event(name, data, f"{sid}:{version or revision}:{seq}")

        def step(i, text, done=True):
            packet = dict(section="steps", index=i, step_id=f"s{i+1}")
            send("llm_chunk", dict(packet, phase="start"))
            send("llm_chunk", dict(packet, phase="delta", delta=text))
            if done:
                send("llm_chunk", dict(packet, phase="done"))

        solution = dict(idea="变形。", steps=["移项", "相加", "同除", "代回"], answer="3", pitfalls=["变号。"])
        original = "求 $2x-1=5$ 的解"
        if cursor:
            seq = int(cursor.split(":")[-1])
            self.event("llm_chunk", dict(section="steps", index=3, delta="重复内容"), cursor)
            send("llm_chunk", dict(section="steps",index=3,step_id="s4",phase="done"))
            send("exam_points_ready", [dict(name="一元一次方程", tip="等式性质。", pitfall="检查符号")])
            if not s.finish.wait(20):
                return
        else:
            send("solve_started", dict(solve_id=sid, revision=revision))
            if sid in ("landscape", "unclear"):
                send("perception_done", dict(stem="", is_question=False if sid=="landscape" else None))
                if sid == "unclear":
                    send("needs_confirmation", dict(is_question=None))
                return send("solve_done", dict(state="non_question" if sid=="landscape" else "needs_confirmation"))
            send("perception_done", dict(is_question=True, stem=body.get("stem",original), subject="数学",
                                         school_stage="junior_high", grade=None, has_diagram=False, question_type="计算题"))
            if sid=="first":
                for i, text in enumerate(solution["steps"]):
                    step(i,text,done=i<3)
                s.disconnect.wait(20)
                return
            if sid=="second":
                step(0,"失效步骤")
                step(1,"旧条件")
                if not s.reset.wait(20):
                    return
                revision = 2
                send("llm_reset",dict(revision=revision))
                self.event("llm_chunk",dict(section="idea",delta="迟到的失效内容"),f"{sid}:1:{seq+1}")
                solution.update(idea="另一个思路。",steps=["配项", "化简"])
            for i, text in enumerate(solution["steps"]):
                step(i, text)
        send("llm_chunk", dict(status="solved", solution=solution,
                               method=dict(name="移项法" if sid=="first" else "配项法",
                                           basis="等式性质", transformation="同除")))
        if sid=="corrected":
            if not s.search.wait(20):
                return
            send("exam_points_ready",[dict(name="解方程",tip="移项")])
        send("solve_done", dict(solve_id=sid,status="solved", revision=revision))


def exercise(browser, server, url):
    page = browser.new_page(viewport={"width": 360, "height": 760}, user_agent="Android MicroMessenger",
                            is_mobile=True, has_touch=True)
    errors = []
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.set_default_timeout(6000)
    page.goto(url)
    page.locator("#grade").select_option("1")
    page.locator("#subject").select_option("历史")
    get = page.locator
    photo = dict(name="demo.png", mimeType="image/png", buffer=page.screenshot(type="png"))
    page.set_input_files("#camera", photo)
    expect(get("#topic")).to_contain_text("初中")
    expect(get(".step-card")).to_have_count(4)
    expect(get(".step-feedback")).to_have_count(3)
    get(".step-body").first.evaluate("n=>window.firstBody=n")
    step = lambda i: get(".step-card").nth(i-1)
    click = lambda i, level: step(i).locator('button[data-level="'+level+'"]').click()
    click(1,"completely_lost")
    expect(step(1).locator(".step-explain .katex")).to_be_visible()
    click(1,"completely_lost")
    expect(step(1).locator(".explanation-body")).to_be_hidden()
    click(1,"completely_lost")
    expect(step(1).locator(".explanation-body")).to_be_visible()
    assert len(server.children)==len(server.feedback)==1
    click(2,"completely_lost")
    expect(step(2)).to_contain_text("分解公式")
    click(2,"completely_lost")
    click(2,"slightly_confused")
    expect(step(2)).to_contain_text("关键点拨内容")
    click(3,"slightly_confused")
    expect(step(3)).to_contain_text("讲解失败")
    step(3).get_by_role("button",name="重试").click()
    expect(step(3)).to_contain_text("关键点拨内容")
    assert server.children[-1]["feedback_id"]==server.children[-2]["feedback_id"]
    assert server.children[-1]["request_id"]!=server.children[-2]["request_id"]
    server.disconnect.set()
    expect(get("#points")).to_contain_text("一元一次方程")
    expect(get(".step-feedback")).to_have_count(4)
    assert server.turns[0][1]==server.turns[1][1] and server.turns[1][2]=="first:1:13"
    expect(get("#busy")).to_be_visible()
    child_count=len(server.children)
    click(4,"understood")
    expect(step(4).locator(".step-state")).to_have_text("✓ 已理解")
    click(4,"mastered")
    expect(step(4).locator(".step-state")).to_have_text("✓ 非常理解")
    assert len(server.children)==child_count==5
    server.finish.set()
    expect(get("#finalAnswer")).to_have_text("3")
    assert get(".step-body").first.evaluate("n=>window.firstBody===n")
    expect(step(1).locator(".step-explain .katex")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth")<=360
    server.mode="second"
    page.click("#alternative")
    expect(step(5)).to_contain_text("失效步骤")
    trigger=server.turns[-1][1]
    assert trigger["intent"]=="alternative" and trigger["parent_solve_id"]=="first"
    assert trigger["school_stage"]=="junior_high" and trigger["grade"] is None
    assert trigger["exclude_methods"]==["移项法 · 等式性质 · 同除"]
    click(6,"completely_lost")
    expect(step(6)).to_contain_text("分解公式")
    server.reset.set()
    expect(get("#idea")).to_contain_text("另一个思路")
    server.late.set()
    expect(get(".solution")).to_have_count(2)
    expect(step(5)).to_contain_text("配项")
    assert get("#solution").get_attribute("data-revision")=="2"
    click(5,"slightly_confused")
    expect(step(5)).to_contain_text("关键点拨内容")
    assert server.children[-1]["revision"]==2 and server.children[-1]["solve_id"]=="second"
    expect(step(1).locator(".step-explain .katex")).to_be_visible()
    assert not any(token in get("#log").inner_text() for token in
                   ("重复","失效","过期","错误步骤","旧条件","迟到"))
    expect(get("#posterSolution option")).to_have_count(2)
    page.click("#proofread")
    expect(get(".step-card")).to_have_count(0)
    server.mode="corrected"
    page.fill("#stem","求 2x=6 的解")
    page.click("#start")
    expect(get(".solution-answer")).to_contain_text("3")
    expect(get("#busy")).to_be_visible()
    server.search.set()
    expect(get("#points")).to_contain_text("解方程")
    expect(get("#idea")).to_contain_text("变形")
    for metric in ("solve.first_event","solve.first_content","solve.complete_answer","step.first_content"):
        assert page.evaluate("key=>performance.getEntriesByName('starplus.'+key).some(e=>e.duration>0)",metric)
    path,edited,_ = server.turns[-1]
    assert path.endswith("/text/stream") and edited["parent_solve_id"]=="second"
    assert edited["source_revision"]==2 and edited["intent"]=="edit"
    assert not any(edited.get(k) for k in ("image","exclude_methods","history","asset_id"))
    page.click("#back")
    for mode,message in (("landscape","没有试题"),("unclear","重新拍照")):
        server.mode=mode
        page.set_input_files("#camera",photo)
        expect(get("#readNote")).to_contain_text(message)
        expect(get("#home")).to_be_visible()
        expect(get("#log")).to_be_empty()
    # The same image and different account grades produce the same perception request.
    clean=lambda body:{k:v for k,v in body.items() if k!="request_id"}
    first=clean(server.turns[0][1])
    assert not first.keys() & {"subject","grade","school_stage","user","question_type"}
    for grade in (2,11):
        server.profile={"id":"owner-"+str(grade),"grade":grade,"username":"demo"}
        server.mode="landscape"
        page.reload()
        page.set_input_files("#camera",photo)
        expect(get("#readNote")).to_contain_text("没有试题")
        assert clean(server.turns[-1][1])==first
    assert not errors,errors
    page.close()


def main():
    server=ThreadingHTTPServer(("127.0.0.1",0), Steps)
    server.profile=None
    server.children,server.turns,server.feedback=[],[],[]
    server.mode,server.failed="first",False
    gates=[threading.Event() for _ in range(5)]
    server.disconnect,server.finish,server.late,server.reset,server.search=gates
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel="msedge",headless=True,chromium_sandbox=True)
            exercise(browser,server,"http://127.0.0.1:"+str(server.server_port))
            browser.close()
    finally:
        for gate in gates: gate.set()
        server.shutdown()
        server.server_close()
        thread.join(3)
    print("Concurrent explanation, feedback, reset, replay, alternate, edit, identity and rejection UI PASS")


if __name__=="__main__":
    main()
