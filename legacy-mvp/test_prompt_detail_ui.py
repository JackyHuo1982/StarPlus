"""Run directly in headless Edge with disposable traces and no provider requests."""
import json
import socket
import threading
import time
from contextlib import contextmanager
from pathlib import Path


CURRENT, LEGACY, MISSING = ("ab" * 16, "cd" * 16, "ef" * 16)
SYSTEM = "  实际请求 <img src=x> & 核验\n" + "x" * 2048 + "\n保留末尾空格  "
STEM = r"计算 $\sqrt{a_1}$ 的值。"
RETRY = "请按原题图更正"
IMAGE = "data:image/png;base64,dGVzdA=="
OTHER = "旁路调用无需展示"


def fixtures():
    from solve_trace import Trace, span
    from models import _safe_body

    def record(role, body, **attrs):
        with span("model_call", role=role, body=_safe_body(body), **attrs) as call:
            call.mark("headers")
            call.mark("first_packet")

    def save(trace):
        trace.close("solved", "数学", "计算题")
        trace.save()

    trace = Trace(CURRENT)
    layers = [dict(id=f"L{i}", title=f"插槽{i}", content=f"编排片段{i}",
                   plugins=[dict(name=f"插件{i}", version=3, content=f"编排片段{i}")])
              for i in range(1, 6)]
    with span("prompt_compile", role="coach", layers=layers) as entry:
        c1 = entry.data["attrs"]["compile_id"]
    other = dict(model="other", messages=[dict(role="user", content=OTHER)])
    record("vision", other)
    first = dict(model="demo", reasoning_effort="minimal", stream=True,
                 messages=[dict(role="system", content=SYSTEM), dict(role="user", content=STEM)])
    with span("solver_attempt", compile_id=c1):
        record("coach", first, error_kind="rate_limit", http_status=429)
        record("coach", first, error_kind="interrupted")
    record("embedding", other)
    second = dict(first, reasoning_effort="high", messages=[
        dict(role="system", content=SYSTEM.rsplit("\n", 1)[0] + "\n" + RETRY),
        dict(role="user", content=[dict(type="image_url", image_url=dict(url=IMAGE)),
                                   dict(type="text", text=STEM)])])
    with span("prompt_compile", role="diagram", layers=layers, retry_reason="interrupt") as entry:
        c2 = entry.data["attrs"]["compile_id"]
    with span("solver_attempt", compile_id=c2, retry_reason="interrupt"):
        record("diagram", second, http_status=200, finish_reason="stop")
    save(trace)
    trace = Trace(LEGACY)
    with span("prompt_compile", subject="数学", role="coach") as entry:
        entry.data["attrs"].pop("compile_id")
    record("coach", first)
    save(trace)
    trace = Trace(MISSING)
    with span("prompt_compile", role="coach", layers=layers):
        pass
    record("coach", first, compile_id="unrelated")
    save(trace)
    return first


@contextmanager
def local_app(app):
    import uvicorn

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        service = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
        thread = threading.Thread(target=service.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if service.started:
                    break
                time.sleep(.05)
            assert service.started
            yield f"http://127.0.0.1:{sock.getsockname()[1]}"
        finally:
            service.should_exit = True
            thread.join(5)


def check(page, base, key, first):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(5000)
    # Keep the developer's OS clipboard untouched.
    page.add_init_script("navigator.clipboard.writeText = async text => {window.copied=text}")
    page.goto(base + "/admin")
    page.fill("#code", key)
    page.click("#login button")
    page.click('[data-tab="monitor"]')
    dialog = page.locator("#promptDetail")
    panel = page.locator("#promptPanel")

    def select(sid):
        page.select_option("#traceRecent", sid)
        page.locator("#traceView .promptOpen").first.click()
        dialog.wait_for()

    def tab(name):
        dialog.get_by_role("tab", name=name).click()

    def fits():
        assert dialog.evaluate("""d => d.getBoundingClientRect().left>=0 &&
            d.getBoundingClientRect().right<=innerWidth && d.scrollWidth<=d.clientWidth""")
        assert panel.evaluate("p => p.scrollWidth<=p.clientWidth")

    select(CURRENT)
    assert page.locator("#promptAttempt option").count() == 3
    assert page.input_value("#promptAttempt") == "0"
    assert "HTTP 429" in dialog.inner_text() and "图片已脱敏" not in dialog.inner_text()
    tab("完整提示词")
    texts = panel.locator(".promptMessage pre").all_text_contents()
    assert texts == [SYSTEM, STEM]
    assert not panel.locator("img").count()
    assert OTHER not in dialog.text_content()
    panel.locator(".promptCopy").first.click()
    assert page.evaluate("window.copied") == SYSTEM
    page.click("#promptCopyAll")
    copied = page.evaluate("window.copied")
    assert copied == f"[system]\n{SYSTEM}\n\n[user]\n{STEM}"
    with page.expect_download() as download:
        page.click("#promptDownload")
    exported = Path(download.value.path()).read_text(encoding="utf-8-sig")
    assert exported == copied
    page.set_viewport_size(dict(width=375, height=850))
    fits()
    tab("分层编排")
    assert all(f"编排片段{i}" in panel.text_content() for i in range(1, 6))
    fits()
    tab("模型参数")
    assert "minimal" in panel.inner_text()
    tab("原始请求")
    assert json.loads(panel.locator("pre").first.text_content()) == first
    fits()
    page.select_option("#promptAttempt", "1")
    assert "同次编排重发" in dialog.inner_text() and "rate_limit" in dialog.inner_text()
    page.select_option("#promptAttempt", "2")
    tab("完整提示词")
    assert "finish_reason stop" in dialog.inner_text()
    assert RETRY in panel.inner_text() and STEM in panel.inner_text()
    assert "4 bytes" in dialog.inner_text() and "SHA-256" in panel.inner_text()
    assert IMAGE not in dialog.text_content()
    tab("原始请求")
    assert "sha256" in panel.inner_text() and IMAGE not in panel.inner_text()
    tab("模型参数")
    assert "high" in panel.inner_text()
    page.click("#promptCompare")
    diff = dialog.locator(".promptDiff")
    assert RETRY in "".join(diff.locator("ins").all_text_contents())
    assert "保留末尾空格  " in "".join(diff.locator("del").all_text_contents())
    assert all(value in diff.locator("table").inner_text() for value in ("minimal", "high"))
    fits()
    page.keyboard.press("Escape")
    dialog.wait_for(state="hidden")
    assert SYSTEM not in dialog.text_content()
    page.locator("#traceView .promptOpen").nth(1).click()
    assert page.input_value("#promptAttempt") == "2" and RETRY in panel.inner_text()
    page.click("#promptClose")
    select(LEGACY)
    assert SYSTEM in panel.text_content()
    tab("分层编排")
    assert "未记录" in panel.inner_text()
    page.click("#promptClose")
    select(MISSING)
    assert "未找到对应的实际请求" in dialog.inner_text() and SYSTEM not in dialog.text_content()
    for control in ("#promptDownload", "#promptCopyAll", "#promptCompare"):
        assert page.is_disabled(control)
    page.click("#promptClose")
    page.click('[data-tab="models"]')
    assert not page.locator("#traceView").text_content()
    page.click("#exit")
    page.wait_for_selector("#login button")
    assert SYSTEM not in page.locator("body").text_content()
    assert not errors, errors


if __name__ == "__main__":
    from playwright.sync_api import sync_playwright
    from test_solutions import DATA, server

    first = fixtures()
    with local_app(server.app) as base, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True, chromium_sandbox=True)
        try:
            check(browser.new_page(), base, (DATA / "admin.key").read_text().strip(), first)
        finally:
            browser.close()
    print("prompt detail UI passed")
