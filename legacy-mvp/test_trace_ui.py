"""Exercise the admin waterfall in a clean headless browser, no model calls."""
if __name__ == "__main__":
    import threading, socket, time, uvicorn
    from playwright.sync_api import sync_playwright
    from test_solutions import server,DATA
    import solve_trace
    sid="ab"*16
    trace=solve_trace.Trace(sid)
    with solve_trace.span("solver_attempt",retry_reason="interrupt"):
        body=dict(model="demo",messages=[dict(role="system",content="核验各命题 <img src=x>"),
                                        dict(role="user",content=[dict(type="text",text="已知函数"+"A"*700)])])
        with solve_trace.span("model_call",role="coach",body=body) as call:
            call.mark("headers")
            call.mark("first_packet")
            call.mark("first_content")
            call.update(usage={"completion_tokens":302})
    trace.close("solved","数学","填空题")
    trace.save()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        app=uvicorn.Server(uvicorn.Config(server.app,log_level="error",lifespan="off"))
        thread=threading.Thread(target=app.run,kwargs={"sockets":[sock]},daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if app.started:break
                time.sleep(.05)
            assert app.started
            with sync_playwright() as pw:
                browser=pw.chromium.launch(channel="msedge",headless=True,chromium_sandbox=True)
                page=browser.new_page()
                errors=[]
                page.on("pageerror",lambda e:errors.append(str(e)))
                page.set_default_timeout(5000)
                base=f"http://127.0.0.1:{sock.getsockname()[1]}"
                assert page.request.get(base+"/api/admin/traces").status==401
                assert page.request.get(base+"/api/admin/traces/"+sid).status==401
                page.goto(base+"/admin")
                page.fill("#code",(DATA/"admin.key").read_text().strip())
                page.click("#login button")
                page.click('[data-tab="monitor"]')
                page.select_option("#traceRecent",sid)
                page.wait_for_selector("#traceView svg")
                assert page.locator("#traceView svg").count()>=3
                page.click("#traceView .traceLine button")
                assert page.locator("#traceView details[open]").count()==1
                for row in page.locator("#traceView details:not([open]) summary").all():row.click()
                text=page.inner_text("#traceView")
                assert all(k in text for k in ["首包","首个正文片段","completion_tokens","重试原因","核验各命题 <img src=x>","A"*700])
                assert page.locator("#traceView img").count()==0
                for width in (375,1024,1280):
                    page.set_viewport_size(dict(width=width,height=850))
                    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"),width
                page.fill("#traceKey",sid)
                page.click("#traceLookup button")
                page.wait_for_selector("#traceView svg")
                page.click('[data-tab="models"]')
                assert page.locator("#traceView").text_content()==""
                assert not errors,errors
                browser.close()
                print("trace UI passed")
        finally:
            app.should_exit=True
            thread.join(5)
