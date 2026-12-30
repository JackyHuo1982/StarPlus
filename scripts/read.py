"""Open the built private handbook on a loopback-only port."""
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote,urlsplit
import webbrowser,sys
dist=Path(__file__).resolve().parents[1]/'site/.vitepress/dist'
if not (dist/'index.html').exists():sys.exit('Run npm run docs:build first.')
class Docs(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.headers.get('Host')!=address:return self.send_error(403)
        super().do_GET()
    do_HEAD=SimpleHTTPRequestHandler.do_HEAD
    def translate_path(self,path):
        u=unquote(urlsplit(path).path)
        if not u.startswith('/StarPlus-V1.1.0-HomeEdition-Installer/'):return str(dist/'missing-page')
        f=(dist/u[len('/StarPlus-V1.1.0-HomeEdition-Installer/'):]).resolve()
        return str(f if f.is_relative_to(dist) else dist/'missing-page')
    def list_directory(self,path):
        self.send_error(404)
    def log_message(self,*args):pass
with ThreadingHTTPServer(('127.0.0.1',0),Docs) as server:
    address='127.0.0.1:'+str(server.server_port)
    url='http://'+address+'/StarPlus-V1.1.0-HomeEdition-Installer/'
    print(url,'  Ctrl+C to stop',flush=True)
    if '--no-open' not in sys.argv:webbrowser.open(url)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
