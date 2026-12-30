const $ = id => document.getElementById(id);
async function fileFingerprint(file){
  if(!globalThis.crypto?.subtle)return null;
  const bytes=await crypto.subtle.digest('SHA-256',await file.arrayBuffer());
  return Array.from(new Uint8Array(bytes),x=>x.toString(16).padStart(2,'0')).join('');
}
let adminCode = '', timer;
function toast(text) {
  $('toast').textContent = text;
  $('toast').hidden = false;
  clearTimeout(timer);
  timer = setTimeout(()=>$('toast').hidden=true, 4500);
}
function el(tag, content, cls='') {
  const node=document.createElement(tag);
  if (content != null) node.textContent=content;
  if(cls) node.className=cls;
  return node;
}
function btn(text, click, cls='quiet') {
  const b=el('button',text,cls);
  b.type='button';
  b.onclick=click;
  return b;
}
async function api(path, body, method, signal, lastEventId) {
  const headers={'X-StarPlus':'1','Content-Type':'application/json'};
  if(lastEventId)headers['Last-Event-ID']=lastEventId;
  if(adminCode) headers['X-Admin']=adminCode;
  const res=await fetch('/api/'+path,{headers,method:method||(body?'POST':'GET'),
    body:body?JSON.stringify(body):undefined,signal});
  if(!res.ok){
    const problem=await res.json().catch(()=>({}));
    throw Error(problem.detail||'本机服务暂时无法处理请求。');
  }
  return res.headers.get('content-type')?.includes('event-stream')?res:res.json();
}
function task(fn){
  return async event=>{
    event?.preventDefault();
    const target=event?.currentTarget;
    if(target) target.disabled=true;
    try{ await fn(event); }catch(e){ if(e.name!=='AbortError') toast(e.message); }
    finally{ if(target) target.disabled=false; }
  };
}
function logo() {
  document.querySelector('.brand').innerHTML='<svg viewBox="0 0 40 40" aria-hidden="true"><rect x="1" y="1" width="38" height="38" rx="12" fill="#4359ed"/><path fill="#ffffff" d="M19 6 Q20 18 32 19 Q20 20 19 33 Q18 20 6 19 Q18 18 19 6"/><path fill="#ffda75" d="M30 6l1.4 3.6L35 11l-3.6 1.4L30 16l-1.4-3.6L25 11l3.6-1.4z"/></svg>星奕解题';
}
logo();
