"""单机配对传图。只在当前 FastAPI 进程暂存照片，电脑取图后走原有解题链路。"""
from __future__ import annotations

import asyncio
import hashlib
import io
import ipaddress
import json
import os
import re
import secrets
import socket
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from PIL import Image
from starlette.datastructures import Headers, UploadFile
from starlette.requests import HTTPConnection

router = APIRouter(tags=["phone"])
WEB = Path(__file__).resolve().parents[3] / 'web'
PAIR_TTL, SESSION_TTL = 300, 8 * 3600
FILE_LIMIT = 16 * 1024 * 1024
MAX_PHOTOS = 12
ID = re.compile(r'[A-Za-z0-9_-]{16,64}')
LAN = tuple(ipaddress.ip_network(n) for n in ('192.168.0.0/16', '10.0.0.0/8', '172.16.0.0/12'))
PHONE_GET = {'/phone','/css/phone.css','/js/phone.js','/assets/starplus-logo.svg','/favicon.ico','/api/pair/state'}
PHONE_POST = {'/api/pair/join','/api/pair/upload','/api/pair/revoke'}
PHONE_WS = '/api/pair/ws'
NO_CACHE = {'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer'}


def _lan(ip):
    try:
        return any(ipaddress.ip_address(ip) in net for net in LAN)
    except ValueError:
        return False


def _addresses():
    # 优先使用系统默认出口地址。UDP connect 只选择路由，不发送报文。
    ips = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(('223.5.5.5',80))
            ips.append(probe.getsockname()[0])
    except OSError:
        pass
    try:
        ips.extend(info[4][0] for info in socket.getaddrinfo(socket.gethostname(),None,socket.AF_INET))
    except OSError:
        pass
    return list(dict.fromkeys(ip for ip in ips if _lan(ip)))


class DesktopBoundary:
    """Restrict the LAN listener before request parsing, static mounts and CORS."""
    def __init__(self, app):
        self.app = app

    async def __call__(self,scope,receive,send):
        ws = scope['type'] == 'websocket'
        if not ws and scope['type'] != 'http':
            return await self.app(scope,receive,send)
        headers = Headers(scope=scope)
        peer = (scope.get('client') or ('',))[0]
        server,port = scope.get('server') or ('',0)
        host = headers.get('host','').lower()
        path = scope['path']
        method = scope.get('method')
        suffix = '' if port == 80 else f':{port}'
        loopback = peer in ('127.0.0.1','::1')
        local = loopback and host in ('localhost'+suffix,'127.0.0.1'+suffix,'[::1]'+suffix)
        # A LAN client cannot opt into desktop privileges by forging Host/Forwarded.
        phone = _lan(server) and _lan(peer) and host == server+suffix
        limited = (ws and path == PHONE_WS or
                   method in ('GET','HEAD') and path in PHONE_GET or
                   method == 'POST' and path in PHONE_POST)
        if phone and not limited and not ws:
            if path == '/api/device/request' and method == 'POST' and headers.get('sec-fetch-site','') not in ('cross-site','same-site'):
                limited = True
            if path == '/api/device/state' and method == 'GET':
                limited = True
            if (method in ('GET','HEAD') and (path in ('/', '/api/options') or path.startswith(('/css/','/js/','/assets/'))) or
                method in ('GET','HEAD','POST','PUT','PATCH','DELETE') and path.startswith('/api/v2/')):
                limited = _trusted(scope) and not any(h in headers for h in ('x-admin-token','x-desktop-ticket','authorization'))
        origins = headers.getlist('origin')
        denied = (not (local or phone and limited)
                  or len(headers.getlist('host')) != 1
                  or any(h == 'forwarded' or h.startswith('x-forwarded-') for h in headers)
                  or bool(origins and origins != ['http://'+host])
                  or headers.get('sec-fetch-site','') == 'cross-site' and
                  (method not in ('GET','HEAD') or ws))
        if denied:
            if ws:
                return await send({'type':'websocket.close','code':4403})
            if phone and path == '/' and method == 'GET' and len(headers.getlist('host'))==1 and (not origins or origins==['http://'+host]) and not any(h=='forwarded' or h.startswith('x-forwarded-') for h in headers) and not _trusted(scope):
                from starlette.responses import HTMLResponse
                return await HTMLResponse(_ACCESS_PAGE,headers={**NO_CACHE,'X-Frame-Options':'DENY'})(scope,receive,send)
            return await JSONResponse({'detail':'此操作仅限电脑端或已获授权的手机，请返回首页确认权限。'},403)(scope,receive,send)
        scope['pair_local'] = local
        if (not ws and method == 'POST' and path.startswith(('/api/pair/','/api/device/'))):
            size = headers.get('content-length','')
            limit = FILE_LIMIT+65536 if path == '/api/pair/upload' else 2048
            if not size.isdecimal() or len(size)>9 or int(size)>limit or 'transfer-encoding' in headers:
                return await JSONResponse({'detail':'上传过大或缺少长度，请缩小图片重试。'},413)(scope,receive,send)
        return await self.app(scope,receive,send)


@dataclass
class Pair:
    desktop: str
    urls: list[str]
    code: str
    deadline: float
    phone: str = ''
    device: str = ''
    join_until: float = 0
    queue: OrderedDict = field(default_factory=OrderedDict)
    seen: dict = field(default_factory=dict)
    claims: dict = field(default_factory=dict)
    clients: dict = field(default_factory=dict)

    def notify(self):
        for event in self.clients:
            event.set()

    def state(self,desktop):
        ret = {'paired':bool(self.phone),'online':any(other != desktop for other in self.clients.values()),
               'pending_count':len(self.queue), 'expires_at':int(time.time() + max(0,self.deadline-time.monotonic()))}
        if desktop:
            ret.update(pending=[{'id':k,'mode':v[0]} for k,v in self.queue.items()],
                       url=self.urls[0], urls=self.urls)
        return ret

    def expire(self):
        _pairs.pop(self.desktop,None)
        self.queue.clear()
        self.deadline = 0
        self.notify()


_pairs: dict[str,Pair] = {}
_busy = 0


def sweep():
    for pair in list(_pairs.values()):
        if pair.deadline <= time.monotonic():
            pair.expire()


async def cleanup_pairs():
    try:
        while True:
            await asyncio.sleep(15)
            sweep()
    finally:
        for pair in list(_pairs.values()):
            pair.expire()


def deny():
    raise HTTPException(401,'配对已失效，请重新扫码。')


def _find(token,local):
    sweep()
    if not isinstance(token,str) or not ID.fullmatch(token):
        deny()
    if token in _pairs:
        if not local:
            raise HTTPException(403, '仅限电脑访问')
        return _pairs[token],True
    for pair in _pairs.values():
        if pair.phone == token:
            return pair,False
    deny()


def auth(req,desktop=None):
    raw = req.headers.get('authorization','')
    if not raw.startswith('Bearer '):
        deny()
    pair,role = _find(raw[7:],req.scope.get('pair_local',False))
    if desktop is not None and role != desktop:
        raise HTTPException(403,'无权限执行此操作。')
    return pair,role


async def _json(req):
    if req.headers.get('content-type','').split(';')[0].strip().lower() != 'application/json':
        raise HTTPException(415,'请求类型错误。')
    try:
        payload = await req.json()
    except (ValueError, RecursionError):
        payload = None
    if not isinstance(payload,dict):
        raise HTTPException(422,'请求格式有误。')
    return payload


def _id(value):
    if not isinstance(value,str) or not ID.fullmatch(value):
        raise HTTPException(422,'标识格式有误。')
    return value


@router.get('/phone',include_in_schema=False)
async def phone_page():
    return FileResponse(WEB/'phone.html',headers={**NO_CACHE,'X-Frame-Options':'DENY'})


@router.post('/api/pair/create')
async def create(request: Request):
    await _json(request)
    ips = await asyncio.to_thread(_addresses)
    if not ips or os.getenv('STARPLUS_HOST') == '127.0.0.1':
        raise HTTPException(503,'未找到可用的局域网地址，请检查电脑网络或局域网设置。')
    sweep()
    if len(_pairs)>=6:
        raise HTTPException(429,'打开的配对窗口过多，请先断开其他连接。')
    code = secrets.token_urlsafe(32)
    urls = [f'http://{ip}:{request.scope["server"][1]}/phone#{code}' for ip in ips]
    pair = Pair(secrets.token_urlsafe(32),urls,code,time.monotonic()+PAIR_TTL)
    pair.join_until = pair.deadline
    _pairs[pair.desktop] = pair
    return JSONResponse(dict(pair.state(True),desktop_token=pair.desktop,code=code),headers=NO_CACHE)


@router.post('/api/pair/join')
async def join(request: Request):
    data = await _json(request)
    code,device = _id(data.get('code')),_id(data.get('device_id'))
    sweep()
    pair = next((p for p in _pairs.values() if p.code==code),None)
    if not pair or pair.join_until<=time.monotonic():
        deny()
    if pair.phone and pair.device != device:
        raise HTTPException(409,'此二维码已被使用。')
    if not pair.phone:
        pair.device = device
        pair.phone = secrets.token_urlsafe(32)
        pair.deadline = time.monotonic()+SESSION_TTL
        pair.notify()
    response = JSONResponse(dict(pair.state(False),phone_token=pair.phone),headers=NO_CACHE)
    return response


@router.get('/api/pair/state')
async def state(request: Request):
    pair,desktop = auth(request)
    return JSONResponse(pair.state(desktop),headers=NO_CACHE)


@router.post('/api/pair/revoke')
async def revoke(request: Request):
    auth(request)[0].expire()
    return {'ok':True}

def _validate(raw):
    try:
        with Image.open(io.BytesIO(raw),formats=['JPEG','PNG','WEBP']) as im:
            if im.width*im.height > 64_000_000 or getattr(im,'is_animated',False):
                raise HTTPException(413,'图片像素过高或为动态图，请重新拍摄。')
            mime = Image.MIME[im.format]
            im.verify()
        # verify() alone does not detect truncated JPEGs.
        with Image.open(io.BytesIO(raw),formats=['JPEG','PNG','WEBP']) as im:
            im.draft('RGB',(1600,1600))
            im.load()
        return mime,hashlib.sha256(raw).digest()
    except (Image.DecompressionBombError, OSError, ValueError, KeyError, SyntaxError, OverflowError):
        raise HTTPException(422,'仅支持完整的 JPG、PNG 或 WebP 图片。') from None


@router.post('/api/pair/upload')
async def upload(request: Request):
    global _busy
    pair,_ = auth(request,False)
    if _busy >= 2:
        raise HTTPException(429,'正在收图，请稍候。', headers={'Retry-After':'3'})
    _busy += 1
    try:
        async with asyncio.timeout(60):
            async with request.form(max_files=1,max_fields=2,max_part_size=512) as form:
                ident = _id(form.get('id'))
                mode = form.get('mode')
                part = form.get('file')
                if not isinstance(part,UploadFile) or mode not in ('auto','paper'):
                    raise HTTPException(422,'请选择单题或整卷并附上照片。')
                raw = await part.read(FILE_LIMIT+1)
                if len(raw)>FILE_LIMIT:
                    raise HTTPException(413,'图片请控制在 16 MB 以内。')
            mime,digest = await asyncio.to_thread(_validate,raw)
        auth(request,False)
        if ident in pair.seen:
            if pair.seen[ident] != (digest,mode):
                raise HTTPException(409,'传图编号重复。')
            return {'ok':True,'id':ident,'duplicate':True}
        if len(pair.seen)>=4096:
            raise HTTPException(409,'本次连接传图已达上限，请重新扫码。')
        sizes = [sum(len(item[2]) for item in p.queue.values()) for p in _pairs.values()]
        if (len(pair.queue)>=MAX_PHOTOS or sum(sizes)+len(raw)>128*1024**2 or
                sum(len(item[2]) for item in pair.queue.values())+len(raw)>64*1024**2):
            raise HTTPException(429,'电脑待收照片已满。',headers={'Retry-After':'3'})
        pair.seen[ident] = digest,mode
        pair.queue[ident] = mode,mime,raw
        pair.notify()
        return {'ok':True,'id':ident}
    except TimeoutError:
        raise HTTPException(408,'上传超时，请重试。') from None
    finally:
        _busy -= 1


@router.get('/api/pair/image/{ident}')
async def image(ident: str,request: Request):
    pair,_ = auth(request,True)
    item = pair.queue.get(ident)
    if not item:
        raise HTTPException(404,'照片已接收或已过期。')
    return Response(item[2],media_type=item[1],headers=NO_CACHE)


@router.post('/api/pair/ack')
async def ack(request: Request):
    data = await _json(request)
    pair,_ = auth(request,True)
    ident = _id(data.get('id'))
    claim = _id(data['claim_id']) if 'claim_id' in data else None
    if ident not in pair.queue:
        return {'accepted':bool(claim and pair.claims.get(ident)==claim)}
    if claim:
        pair.claims[ident] = claim
    del pair.queue[ident]
    pair.notify()
    return {'accepted':True}


@router.websocket(PHONE_WS)
async def watch(ws: WebSocket):
    await ws.accept()
    pair = None
    event = asyncio.Event()
    reader = wake = None
    try:
        first = await asyncio.wait_for(ws.receive_text(),6)
        data = json.loads(first) if len(first)<256 else None
        pair,desktop = _find(data.get('token') if isinstance(data,dict) else None,ws.scope['pair_local'])
        if len(pair.clients)>=12:
            await ws.close(4429)
            return
        pair.clients[event] = desktop
        pair.notify()
        reader = asyncio.create_task(ws.receive_text())
        while pair.deadline>time.monotonic():
            event.clear()
            await asyncio.wait_for(ws.send_json(pair.state(desktop)),5)
            wake = asyncio.create_task(event.wait())
            done,_ = await asyncio.wait((wake,reader),timeout=min(15,max(0,pair.deadline-time.monotonic())),
                                        return_when=asyncio.FIRST_COMPLETED)
            if reader in done:
                if len(reader.result())>256:
                    await ws.close(1009)
                    return
                reader = asyncio.create_task(ws.receive_text())
                await asyncio.sleep(.15)
            if not wake.done():
                wake.cancel()
                await asyncio.gather(wake,return_exceptions=True)
        await ws.close(4401)
    except (HTTPException,KeyError,ValueError,RecursionError,TimeoutError):
        try:
            await ws.close(1013 if pair else 4401)
        except (WebSocketDisconnect,OSError,RuntimeError):
            pass
    except (WebSocketDisconnect,OSError):
        pass
    finally:
        for job in (reader,wake):
            if job:
                job.cancel()
                await asyncio.gather(job,return_exceptions=True)
        if pair and event in pair.clients:
            del pair.clients[event]
            pair.notify()

_ACCESS_PAGE = '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>星奕辅导 · 手机授权</title>\n<style>*{box-sizing:border-box}body{margin:0;padding:20px;background:linear-gradient(155deg,#e9f1ff,#f8faff);color:#16274c;min-height:100dvh;display:grid;place-items:center;font:16px/1.7 system-ui}main{max-width:410px;padding:30px 23px;background:white;border-radius:24px;box-shadow:0 16px 55px #18366512;text-align:center}h1{font-size:23px;margin:8px}p,small{color:#516482}strong{display:block;background:#eff5ff;color:#225ed8;font-size:32px;letter-spacing:.14em;border-radius:14px;padding:8px}button{background:#2563eb;color:white;border:0;border-radius:12px;padding:12px 20px;font-size:16px;width:100%}small{display:block;margin-top:14px}[hidden]{display:none}</style>\n<main><img width="58" src="/assets/starplus-logo.svg" alt=""><h1>星奕辅导</h1><p>首次使用，请在电脑首页点「手机授权」，核对下方数字并允许访问。</p><strong id="pin" hidden></strong><small id="statusText" role="status">正在连接电脑…</small><button hidden id="retry">重新申请</button><small>无需扫码。同一浏览器下次可直接进入。</small></main>\n<script>\nconst pin=document.querySelector(\'#pin\'),msg=document.querySelector(\'#statusText\'),retry=document.querySelector(\'#retry\');\nasync function check(start){\n try{\n const r=await fetch(\'/api/device/\'+(start?\'request\':\'state\'),start?{method:\'POST\',headers:{\'Content-Type\':\'application/json\'},body:\'{}\'}:{cache:\'no-store\'});\n if(!r.ok)throw Error();\n const data=await r.json();\n if(data.state===\'ok\'){location.replace(\'/\');return}\n if(data.code){pin.hidden=false;pin.textContent=data.code;msg.textContent=\'等待电脑确认 · 核对码 5 分钟内有效\'}\n if(data.state===\'expired\'){msg.textContent=\'申请已失效或未获允许，请确认浏览器允许 Cookie。\';retry.hidden=false;pin.hidden=true;return}\n setTimeout(()=>check(false),1600)\n }catch{msg.textContent=\'连接暂时不可用，请检查电脑服务和家庭网络后重试。\';retry.hidden=false}\n}\nretry.onclick=()=>{retry.hidden=true;check(true)};check(true)\n</script></html>'

# Student browser access is independent of temporary photo-transfer sessions.
_grants = None
_requests = {}
_DURATION = 365 * 86400

def _trust_file():
    return Path(os.environ['STARPLUS_MEDIA_ROOT']).resolve().parent / 'h5_devices.json'

def _devices():
    global _grants
    if _grants is None:
        try:
            _grants = json.loads(_trust_file().read_text('utf8'))
            if not isinstance(_grants,dict):
                _grants = {}
        except (OSError,ValueError,KeyError):
            _grants = {}
    return _grants

def _save(devices):
    global _grants
    path = _trust_file()
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(devices),'utf8')
    tmp.replace(path)
    _grants = devices

def _device_key(scope):
    raw = HTTPConnection(scope).cookies.get('sp_student_device','')
    return hashlib.sha256(raw.encode()).hexdigest() if ID.fullmatch(raw) else ''

def _trusted(scope):
    return _devices().get(_device_key(scope),{}).get('until',0) > time.time()

def _sweep_devices():
    for k,v in list(_requests.items()):
        if v['deadline'] <= time.monotonic():
            del _requests[k]

def _local_only(req):
    if not req.scope.get('pair_local'):
        raise HTTPException(403,'仅限本机确认')

@router.post('/api/device/request')
async def request_access(request: Request):
    await _json(request)
    _sweep_devices()
    if _trusted(request.scope):
        return JSONResponse({'state':'ok'},headers=NO_CACHE)
    key = _device_key(request.scope)
    if key in _requests:
        return JSONResponse({'code':_requests[key]['code']},headers=NO_CACHE)
    ip = request.client.host
    if len(_requests)>=32 or sum(x['ip']==ip for x in _requests.values())>=5:
        raise HTTPException(429,'请稍后重试')
    raw = secrets.token_urlsafe(32)
    code = str(100000+secrets.randbelow(900000))
    while any(v['code']==code for v in _requests.values()):
        code = str(100000+secrets.randbelow(900000))
    _requests[hashlib.sha256(raw.encode()).hexdigest()] = dict(ip=ip,code=code,deadline=time.monotonic()+300,id=secrets.token_hex(12))
    resp = JSONResponse({'code':code},headers=NO_CACHE)
    resp.set_cookie('sp_student_device',raw,max_age=_DURATION,httponly=True,samesite='strict',path='/')
    return resp

@router.get('/api/device/state')
async def device_state(request: Request):
    _sweep_devices()
    state='ok' if _trusted(request.scope) else ('waiting' if _device_key(request.scope) in _requests else 'expired')
    return JSONResponse({'state':state},headers=NO_CACHE)

@router.get('/api/device/list')
async def device_list(request: Request):
    _local_only(request)
    _sweep_devices()
    ips=await asyncio.to_thread(_addresses)
    home=f'http://{ips[0]}:{request.scope["server"][1]}/' if ips and os.getenv('STARPLUS_HOST')!='127.0.0.1' else ''
    return JSONResponse({'home':home,'pending':list(_requests.values()),'devices':[v for v in _devices().values() if v['until']>time.time()]},headers=NO_CACHE)

@router.post('/api/device/decision')
async def decide(request: Request):
    _local_only(request)
    data=await _json(request)
    _sweep_devices()
    ident=_id(data.get('id'))
    action=data.get('action')
    devices={k:v for k,v in _devices().items() if v['until']>time.time()}
    if action=='revoke':
        _save({k:v for k,v in devices.items() if v['id']!=ident})
        return {'ok':True}
    for k,v in list(_requests.items()):
        if v['id']==ident and action in ('allow','deny'):
            if action=='allow':
                devices[k]=dict(id=ident,ip=v['ip'],at=int(time.time()),until=time.time()+_DURATION)
                _save(devices)
            del _requests[k]
            return {'ok':True}
    raise HTTPException(410,'请求已失效')

