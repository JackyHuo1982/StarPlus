"""Run directly against an isolated server and a fresh headless browser."""
if __name__ == "__main__":
    import threading
    import socket
    import time
    import uvicorn
    from playwright.sync_api import sync_playwright
    from test_solutions import server,DATA
    import load_metrics

    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        app=uvicorn.Server(uvicorn.Config(server.app,log_level="error",lifespan="off"))
        thread=threading.Thread(target=app.run,kwargs={"sockets":[sock]},daemon=True)
        thread.start()
        for _ in range(100):
            if app.started:break
            time.sleep(.05)
        assert app.started
        try:
            with sync_playwright() as pw:
                browser=pw.chromium.launch(channel="msedge",headless=True,chromium_sandbox=True)
                page=browser.new_page()
                errors=[]
                page.on("pageerror",lambda e:errors.append(str(e)))
                page.set_default_timeout(6000)
                page.goto(f"http://127.0.0.1:{sock.getsockname()[1]}/admin")
                page.fill("#code",(DATA/"admin.key").read_text().strip())
                page.click("#login button")
                page.click('[data-tab="monitor"]')
                page.wait_for_selector("#loadModels article")
                assert page.locator("#loadModels article").count()==4
                load_metrics.record("started",212)
                page.click("#reloadLoad")
                page.get_by_text("212 ms",exact=True).wait_for()
                for width in (375,1024,1280):
                    page.set_viewport_size(dict(width=width,height=850))
                    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"),width
                page.click('[data-tab="models"]')
                assert not page.is_visible("#monitor")
                assert not errors,errors
                browser.close()
                print("admin load UI passed")
        finally:
            app.should_exit=True
            thread.join(5)
