import sys
import threading
import uvicorn
if __name__ == "__main__":
    from windows_runtime import startup
    startup()
from server import app, DATA

if __name__ == "__main__":
    print("StarPlus 1.0 | http://127.0.0.1:8765/ | http://127.0.0.1:8765/admin")
    if sys.stdout.isatty():
        print("Admin code:", (DATA / "admin.key").read_text(encoding="ascii"))
    print("Admin code file:", DATA / "admin.key")
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8765, access_log=False))
    stop = DATA / "stop.request"
    stop.unlink(missing_ok=True)

    def watch_stop():
        while not server.should_exit:
            if stop.exists():
                server.should_exit = True
                return
            threading.Event().wait(0.5)

    threading.Thread(target=watch_stop, daemon=True).start()
    import webbrowser
    if "--open" in sys.argv:
        def open_when_ready():
            pause = threading.Event()
            while not server.started and not server.should_exit:
                pause.wait(0.25)
            if server.started:
                webbrowser.open("http://127.0.0.1:8765/")
        threading.Thread(target=open_when_ready, daemon=True).start()
    server.run()
