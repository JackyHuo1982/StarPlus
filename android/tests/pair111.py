"""Local release integration. Explicit command only. Pair using the issued QR, then revoke our own session."""
from playwright.sync_api import sync_playwright
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from build_paths import active_port, data_root
from urllib.parse import urlsplit
import ipaddress, re, socket
with sync_playwright() as p:
 b=p.chromium.launch(channel="msedge",headless=True,args=['--no-proxy-server'])
 d=b.new_page(); d.set_default_timeout(12000)
 d.on("dialog",lambda a:a.accept())
 d.goto(f"http://127.0.0.1:{active_port(data_root(),'api')}/")
 d.locator('#btnPairPhone').click()
 try:
  d.wait_for_selector('#phoneQr')
  decode=b.new_page()
  decode.add_script_tag(path="app/assets/jsQR.js")
  url=decode.evaluate("""async s=>{const i=new Image();i.src=s;await i.decode();const c=document.createElement('canvas');c.width=i.width;c.height=i.height;const ctx=c.getContext('2d');ctx.drawImage(i,0,0);return jsQR(ctx.getImageData(0,0,c.width,c.height).data,c.width,c.height).data}""",d.locator('#phoneQr').evaluate('e=>e.toDataURL()'))
  u=urlsplit(url)
  assert u.hostname in socket.gethostbyname_ex(socket.gethostname())[2] and ipaddress.ip_address(u.hostname).is_private and u.port==18765 and u.path=='/phone' and re.fullmatch('[a-zA-Z0-9_-]{43}',u.fragment)
  c=b.new_context(is_mobile=True,has_touch=True,viewport={'width':360,'height':780})
  m=c.new_page();m.set_default_timeout(12000)
  m.goto(url);m.wait_for_selector('#actions')
  print('real desktop QR, jsQR, mobile page paired')
  c.set_offline(True);m.wait_for_timeout(1600);c.set_offline(False)
  m.wait_for_selector('#actions');m.wait_for_timeout(1300)
  m.locator('#albumFile').set_input_files(['build/253.png','build/259.png'])
  d.locator('#phonePreviewHeading').wait_for(state='visible')
  d.wait_for_timeout(800)
  if not d.locator('#phonePairDialog').is_visible(): d.locator('#phoneInbox').click()
  d.wait_for_function("document.querySelector('#phoneHint').innerText.includes('1 张')")
  print('first preview and one queued after reconnect')
  d.locator('#phoneReceive').click()
  d.wait_for_selector('#phonePairDialog',state='hidden')
  d.wait_for_timeout(850)
  d.locator('#phonePreviewHeading').wait_for(state='visible')
  print('2 photo previews received without solving')
 finally:
  if not d.locator('#phonePairDialog').is_visible(): d.locator('#phoneInbox').click()
  if d.locator('#phoneRevoke').is_visible():
   d.locator('#phoneRevoke').click();d.wait_for_selector('#phonePairDialog',state='hidden')
   print('test pairing revoked')
  b.close()

