(()=>{/** Coordinates always refer to the upright source file; zoom is presentation only. */
const clamp = (x, min, max) => Math.max(min, Math.min(max, x));
const copy = items => items.map(q => ({ ...q, regions: q.regions.map(r => r.slice()) }));
const same = (a,b) => a && b && JSON.stringify(a.regions) === JSON.stringify(b.regions);
const rect = (a,b) => [Math.min(a.x,b.x),Math.min(a.y,b.y),Math.max(a.x,b.x),Math.max(a.y,b.y)];
const valid = r => Array.isArray(r) && r.length === 4 && r.every(Number.isFinite)
  && r[0] >= 0 && r[1] >= 0 && r[2] <= 1000 && r[3] <= 1000 && r[2] > r[0] && r[3] > r[1];
const statusText = { idle: '待辅导', busy: '生成中', done: '已完成', error: '请检查选框' };

function compose(image, regions, canvas, maxEdge) {
  const w = image.naturalWidth, h = image.naturalHeight;
  const pieces = regions.map(([l,t,r,b]) => {
    const x = Math.floor(l*w/1000), y = Math.floor(t*h/1000);
    return { x, y, width: Math.ceil(r*w/1000)-x, height: Math.ceil(b*h/1000)-y };
  });
  const width = Math.max(...pieces.map(p => p.width)), gap = Math.ceil(width * .018);
  const height = pieces.reduce((sum,p) => sum+p.height+gap, -gap);
  const ratio = Math.min(1, maxEdge/Math.max(width,height), Math.sqrt(12000000/(width*height)));
  canvas.width = Math.ceil(width*ratio);
  canvas.height = Math.ceil(height*ratio);
  const ctx = canvas.getContext('2d', { alpha:false });
  if (!ctx) throw new Error('画布不可用');
  ctx.fillStyle = '#fff';
  ctx.fillRect(0,0,canvas.width,canvas.height);
  ctx.imageSmoothingQuality = 'high';
  let top = 0;
  for (const p of pieces) {
    ctx.drawImage(image,p.x,p.y,p.width,p.height,0,Math.round(top*ratio),Math.ceil(p.width*ratio),Math.ceil(p.height*ratio));
    top += p.height+gap;
  }
}

async function croppedFile(image, q) {
  const canvas = document.createElement('canvas');
  try {
    compose(image,q.regions,canvas,4096);
    const blob = await new Promise(resolve => canvas.toBlob(resolve,'image/jpeg',.96));
    if (!blob?.size) throw new Error('裁剪失败');
    return new File([blob], 'question.jpg', {type:blob.type});
  } finally {
    canvas.width = canvas.height = 1;
  }
}

async function createPaperEditor(container, file, questions, callbacks = {}) {
  const image = new Image();
  image.alt = '试卷原图';
  image.draggable = false;
  const url = URL.createObjectURL(file);
  image.src = url;
  try { await image.decode(); }
  catch { URL.revokeObjectURL(url); throw new Error('无法打开试卷，请重新选择图片'); }

  const root = document.createElement('section');
  root.className = 'pe';
  root.innerHTML = `
    <div class="pe-head">
      <strong></strong>
      <div class="pe-zoom">
        <button type="button" data-act="pan" title="拖动试卷，不移动选框">平移</button>
        <button type="button" data-act="minus" aria-label="缩小试卷">−</button>
        <button type="button" data-act="fit" title="恢复整页" aria-label="恢复整页">100%</button>
        <button type="button" data-act="plus" aria-label="放大试卷">＋</button>
      </div>
    </div>
    <div class="pe-list" role="group" aria-label="选择试题"></div>
    <div class="pe-stage" tabindex="0" role="group" aria-label="试卷选框，双击放大，拖动空白处平移">
      <div class="pe-sheet"></div>
    </div>
    <div class="pe-tools">
      <button type="button" data-act="draw">手动框选</button>
      <button type="button" data-act="merge">合并</button>
      <button type="button" data-act="split">拆分</button>
      <button type="button" data-act="delete">删除</button>
      <button type="button" data-act="undo">撤销</button>
    </div>
    <div class="pe-tip" role="status"></div>
    <div class="pe-empty">
      <svg viewBox="0 0 64 64" width="56" height="56" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" fill="none" aria-hidden="true">
        <path d="M17 7H8v9M47 7h9v9M17 57H8v-9M47 57h9v-9"/>
        <rect x="17" y="15" width="30" height="34" rx="4" fill="currentColor" fill-opacity=".08"/>
        <path d="M24 24h16M24 31h16M24 38h8"/>
      </svg>
      <strong>试题预览</strong>
      <span></span>
    </div>
    <div class="pe-selection" hidden>
      <div class="pe-action">
        <span></span>
        <button type="button" data-act="solve">开始辅导</button>
      </div>
      <button type="button" data-act="preview" aria-label="放大查看裁剪结果">
        <canvas></canvas><span><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="10" cy="10" r="7"/><path d="m15 15 6 6M7 10h6m-3-3v6"/></svg>放大预览</span>
      </button>
      <p class="pe-note">请确认选框包含完整题干、配图与小问。</p>
    </div>
    <dialog aria-label="试题高清预览">
      <div class="pe-head"><strong>高清预览</strong><button type="button" data-act="close">关闭</button></div>
      <canvas></canvas>
    </dialog>`;
  const $ = s => root.querySelector(s);
  const btn = action => $('[data-act="'+action+'"]');
  const stage = $('.pe-stage'), sheet = $('.pe-sheet'), tip = $('.pe-tip'), dialog = $('dialog');
  const history = [], statuses = new Map(), touches = new Map();
  const ids = new Set();
  let serial = 0;
  function newId() {
    while (ids.has('manual-'+(++serial))) { /* avoid server ids */ }
    const id = 'manual-'+serial;
    ids.add(id);
    return id;
  }
  let items = questions.map((q,i) => {
    const id = !q.id || ids.has(String(q.id)) ? newId() : String(q.id);
    ids.add(id);
    return { ...q, id, number:String(q.number || i+1),
      regions:(q.regions || []).filter(valid).map(r=>r.slice()) };
  }).filter(q=>q.regions.length);
  let selected = null, mode = '', locked = false, preparing = false, destroyed = false;
  let zoom = 1, left = 0, top = 0, width = 0, height = 0, drag = null;
  const current = () => items.find(q=>q.id===selected);
  const blocked = () => locked || preparing;
  const state = q => statuses.get(q.id) || 'idle';
  function layout(x=left,y=top) {
    const w = stage.clientWidth, h = stage.clientHeight;
    if (!w || !h) return;
    const fit = Math.min((w-24)/image.naturalWidth, (h-26)/image.naturalHeight);
    width = image.naturalWidth*fit*zoom;
    height = image.naturalHeight*fit*zoom;
    left = width<w-24 ? (w-width)/2 : clamp(x,w-width-12,12);
    top = height<h-26 ? (h-height)/2 : clamp(y,h-height-13,13);
    Object.assign(sheet.style,{left:left+'px',top:top+'px',width:width+'px',height:height+'px'});
    btn('fit').textContent = Math.round(zoom*100)+'%';
    btn('minus').disabled = zoom<=1;
    btn('plus').disabled = zoom>=8;
  }
  function scale(z,x=stage.clientWidth/2,y=stage.clientHeight/2) {
    const prev = zoom;
    zoom = clamp(z,1,8);
    layout(x-(x-left)*zoom/prev,y-(y-top)*zoom/prev);
  }
  function place(box,[l,t,r,b]) {
    Object.assign(box.style,{left:l/10+'%',top:t/10+'%',width:(r-l)/10+'%',height:(b-t)/10+'%'});
  }
  function drawBoxes() {
    sheet.querySelectorAll('.pe-box').forEach(el=>el.remove());
    for (const q of items) q.regions.forEach((region,i) => {
      const box = document.createElement('div');
      box.className = 'pe-box';
      box.dataset.id = q.id;
      box.dataset.idx = i;
      box.dataset.state = state(q);
      place(box,region);
      const tag = document.createElement('span');
      tag.textContent = q.number+(q.regions.length>1?'·'+(i+1):'');
      box.append(tag);
      if (selected === q.id) {
        box.classList.add('pe-active');
        if (!blocked() && !mode) for (const corner of ['nw','ne','sw','se']) {
          const handle = document.createElement('i');
          handle.dataset.corner = corner;
          box.append(handle);
        }
      }
      sheet.append(box);
    });
  }
  function render(updatePreview = true) {
    const q = current(), disabled = blocked();
    $('.pe-head strong').textContent = '共 '+items.length+' 题';
    const list = $('.pe-list');
    const chips = items.map(item=>{
      const chip = document.createElement('button');
      chip.type = 'button';
      chip.dataset.id = item.id;
      chip.dataset.state = state(item);
      chip.textContent = item.number + ({busy:' …',done:' ✓',error:' !'}[state(item)] || '');
      chip.setAttribute('aria-label','第 '+item.number+' 题，'+statusText[state(item)]);
      chip.setAttribute('aria-pressed',String(item===q));
      chip.disabled = disabled;
      return chip;
    });
    list.replaceChildren(...chips);
    const chip = chips[items.indexOf(q)];
    if (chip) {
      const dx = chip.getBoundingClientRect().left-list.getBoundingClientRect().left;
      if (dx<0 || dx+chip.offsetWidth>list.clientWidth) list.scrollLeft += dx-list.clientWidth/2;
    }
    drawBoxes();
    stage.dataset.mode = mode;
    for (const key of ['pan','draw','merge','split']) btn(key).setAttribute('aria-pressed',String(key===mode));
    btn('draw').disabled = disabled;
    btn('merge').disabled = disabled || !q || items.length<2;
    btn('split').disabled = btn('delete').disabled = disabled || !q;
    btn('undo').disabled = disabled || !history.length;
    tip.textContent = disabled ? '正在处理，请稍候' : ({
      pan:'拖动查看试卷，再点「平移」退出',
      draw:'在试卷上拖出一个选框，再点「手动框选」取消',
      merge:'再选一道题，按选择顺序上下拼接',
      split:'点选框内要分开的位置，沿水平方向拆分'
    }[mode] || (q ? '拖动选框或四角调整范围，双击放大' :
      items.length ? '点击题号或蓝框预览，双击放大试卷' : '点击「手动框选」添加试题'));
    $('.pe-empty').hidden = !!q;
    $('.pe-empty span').textContent = items.length ? '点击题号或试卷上的选框，查看裁剪结果。' : '请先在试卷上手动框选一道题。';
    $('.pe-selection').hidden = !q;
    if (!q) return;
    $('.pe-action span').textContent = '第 '+q.number+' 题 · '+statusText[state(q)];
    btn('solve').disabled = disabled || !!mode || state(q)==='busy';
    btn('solve').textContent = preparing ? '裁剪中…' : ({busy:'辅导中…',done:'查看辅导',error:'重新辅导'}[state(q)] || '开始辅导');
    if (updatePreview) {
      try { compose(image,q.regions,$('.pe-selection canvas'),1200); }
      catch { tip.textContent = '预览失败，请重新框选'; }
    }
  }
  function select(id, {notify = true} = {}) {
    if (destroyed) return;
    if (touches.size) cancel();
    selected = items.some(q=>q.id===String(id)) ? String(id) : null;
    mode = '';
    render();
    if (notify) callbacks.onSelect?.(current() ? copy([current()])[0] : null);
  }
  function change(next,id,undo=false) {
    if (!undo) {
      history.push({items,selected});
      if (history.length>30) history.shift();
    }
    for (const old of items) if (!same(old,next.find(q=>q.id===old.id))) statuses.delete(old.id);
    items = next;
    callbacks.onChange?.(copy(items));
    select(id);
  }
  function pick(id) {
    const q = current(), other = items.find(item=>item.id===id);
    if (blocked() || !other) return;
    if (mode==='merge' && q && other!==q) {
      const regions = [...q.regions,...other.regions].filter((r,i,a)=>a.findIndex(x=>x.every((v,k)=>v===r[k]))===i);
      change(items.filter(item=>item!==other).map(item=>item===q?{...q,regions}:item),q.id);
    } else select(id);
  }
  function split(regions) {
    const q = current();
    const parts = regions.map((r,i)=>i ? {id:newId(), number:q.number+'·'+(i+1), regions:[r]} : {...q,regions:[r]});
    change(items.flatMap(item=>item===q ? parts : [item]),q.id);
  }
  async function solve() {
    if (blocked() || !current() || mode) return;
    if (state(current())==='done') return select(selected);
    const [q] = copy([current()]);
    preparing = true;
    render(false);
    try {
      const crop = await croppedFile(image,q);
      if (destroyed || q.id!==selected || locked) return;
      preparing = false;
      render(false);
      await callbacks.onSolve?.(q,crop);
    } catch {
      if (destroyed) return;
      preparing = false;
      render(false);
      tip.textContent = '未能开始辅导，请检查选框并重试';
    }
  }
  root.addEventListener('click',e=>{
    const button = e.target.closest('button');
    if (!button || button.disabled) return;
    if (button.dataset.id) {
      pick(button.dataset.id);
      if (zoom>1 && current()) {
        const [l,t,r,b] = current().regions[0];
        layout(stage.clientWidth/2-width*(l+r)/2000,stage.clientHeight/2-height*(t+b)/2000);
      }
      return;
    }
    const q = current(), action = button.dataset.act;
    switch (action) {
      case 'minus': scale(zoom/1.4); break;
      case 'fit': scale(1); break;
      case 'plus': scale(zoom*1.4); break;
      case 'split':
        if (q.regions.length>1) { split(q.regions); break; }
        mode = mode===action?'':action;
        render(false);
        break;
      case 'merge':
      case 'pan':
      case 'draw':
        mode = mode===action?'':action;
        render(false);
        break;
      case 'delete': change(items.filter(item=>item!==q),null); break;
      case 'undo': {
        const last = history.pop();
        change(last.items,last.selected,true);
        break;
      }
      case 'solve': void solve(); break;
      case 'preview':
        try { compose(image,q.regions,$('dialog canvas'),4096); dialog.showModal(); }
        catch { tip.textContent = '无法打开大图，请检查图片尺寸'; }
        break;
      case 'close': dialog.close(); break;
    }
  });
  dialog.addEventListener('close',()=>{ $('dialog canvas').width = 1; });
  // Pointer capture keeps the drag alive outside a box. A second finger cancels
  // any draft edit and begins a pinch gesture in viewport coordinates.
  function localPoint(e) {
    const bounds = stage.getBoundingClientRect();
    return {x:e.clientX-bounds.left, y:e.clientY-bounds.top};
  }
  function normalized(p) {
    return {x:clamp((p.x-left)/width*1000,0,1000), y:clamp((p.y-top)/height*1000,0,1000)};
  }
  function pair() {
    const [a,b] = [...touches.values()];
    return {x:(a.x+b.x)/2,y:(a.y+b.y)/2,d:Math.max(Math.hypot(a.x-b.x,a.y-b.y),1)};
  }
  function cancel() {
    touches.clear();
    drag = null;
    drawBoxes();
  }
  stage.addEventListener('pointerdown',e=>{
    if (e.button!==0 || !width) return;
    const p = localPoint(e);
    stage.setPointerCapture(e.pointerId);
    touches.set(e.pointerId,p);
    if (touches.size>=2) {
      drag = {type:'pinch',start:pair(),zoom,left,top};
      drawBoxes();
      return;
    }
    const box = e.target.closest('.pe-box');
    const id = box?.dataset.id;
    const index = Number(box?.dataset.idx);
    const region = items.find(q=>q.id===id)?.regions[index];
    const start = normalized(p);
    let type = 'pan';
    if (!blocked()) {
      if (mode==='draw') type = 'draw';
      else if (mode==='split' && id===selected) type = 'split';
      else if (!mode && id===selected) type = e.target.dataset.corner || 'move';
    }
    drag = {type,box,id,index,region,start,p,left,top};
    if (type==='draw') {
      drag.box = document.createElement('div');
      drag.box.className = 'pe-box pe-active';
      place(drag.box,rect(start,start));
      sheet.append(drag.box);
    }
  });
  function move(e) {
    if (!touches.has(e.pointerId) || !drag) return;
    const p = localPoint(e), d = drag;
    touches.set(e.pointerId,p);
    if (d.type==='pinch') {
      const mid = pair();
      zoom = clamp(d.zoom*mid.d/d.start.d,1,8);
      layout(mid.x-(d.start.x-d.left)*zoom/d.zoom,mid.y-(d.start.y-d.top)*zoom/d.zoom);
      return;
    }
    if (!d.moved && Math.hypot(p.x-d.p.x,p.y-d.p.y)<4) return;
    d.moved = true;
    if (d.type==='pan') return layout(d.left+p.x-d.p.x,d.top+p.y-d.p.y);
    if (d.type==='split') return;
    const point = normalized(p);
    if (d.type==='draw') d.next = rect(d.start,point);
    else {
      const [l,t,r,b] = d.region;
      if (d.type==='move') {
        const dx = clamp(point.x-d.start.x,-l,1000-r), dy = clamp(point.y-d.start.y,-t,1000-b);
        d.next = [l+dx,t+dy,r+dx,b+dy];
      } else {
        const w = d.type.endsWith('w'), n = d.type.startsWith('n');
        d.next = [w?Math.min(point.x,r-4):l,n?Math.min(point.y,b-4):t,
          w?r:Math.max(point.x,l+4),n?b:Math.max(point.y,t+4)];
      }
    }
    place(d.box,d.next);
  }
  stage.addEventListener('pointermove',move);
  stage.addEventListener('pointerup',e=>{
    if (!touches.has(e.pointerId)) return;
    move(e);
    touches.delete(e.pointerId);
    const d = drag;
    drag = null;
    if (!d || d.type==='pinch' || blocked()) return;
    if (d.type==='split') {
      const [l,t,r,b] = d.region, y = normalized(localPoint(e)).y;
      if (y<=t+4 || y>=b-4) { tip.textContent = '请在选框内部选择拆分线'; return; }
      split([[l,t,r,y],[l,y,r,b]]);
    } else if (d.type==='draw') {
      if (!valid(d.next) || d.next[2]-d.next[0]<5 || d.next[3]-d.next[1]<5) {
        drawBoxes();
        tip.textContent = '选框太小，请拖动框选完整试题';
        return;
      }
      const id = newId();
      change([...items,{id,number:'补'+serial,regions:[d.next]}],id);
    } else if (d.next && valid(d.next)) {
      const next = copy(items);
      next.find(q=>q.id===d.id).regions[d.index] = d.next;
      change(next,d.id);
    } else if (!d.moved && d.id && mode!=='pan') pick(d.id);
    else if (!d.moved && !mode) select(null);
    else if (d.next) drawBoxes();
  });
  stage.addEventListener('pointercancel', cancel);
  stage.addEventListener('lostpointercapture',e=>{ if (touches.has(e.pointerId)) cancel(); });
  stage.addEventListener('wheel',e=>{
    if (touches.size || e.ctrlKey) return;
    if (zoom===1 && e.deltaY>0) return;
    e.preventDefault();
    const p = localPoint(e);
    scale(zoom*(e.deltaY<0?1.15:1/1.15),p.x,p.y);
  },{passive:false});
  stage.addEventListener('dblclick',e=>{
    if (mode) return;
    const p = localPoint(e);
    scale(zoom>1 ? 1 : 2.5,p.x,p.y);
  });
  root.addEventListener('keydown',e=>{
    if (e.key==='Escape' && !dialog.open) { cancel(); mode=''; render(false); }
  });
  sheet.append(image);
  // The session owner clears the host before calling. A previous asynchronous
  // decode must never remove a newer session's editor.
  container.append(root);
  const observer = new ResizeObserver(()=>layout());
  observer.observe(stage);
  layout();
  render();

  return {
    select,
    getQuestions:()=>copy(items),
    setStatus(id,status) {
      if (destroyed || !Object.hasOwn(statusText,status)) return;
      statuses.set(String(id),status);
      render(false);
    },
    setLocked(value) {
      if (destroyed) return;
      locked = !!value;
      mode = '';
      cancel();
      render(false);
    },
    destroy() {
      if (destroyed) return;
      destroyed = true;
      observer.disconnect();
      if (dialog.open) dialog.close();
      root.remove();
      image.removeAttribute('src');
      URL.revokeObjectURL(url);
    }
  };
}

Object.assign(window,{createPaperEditor})})();
(()=>{// Work entirely in EXIF-corrected display coordinates. Fail closed to the
// original file if the visible page cannot be separated from the background.
const distance = ([x,y], [u,v]) => Math.hypot(x-u,y-v);
const clamp = (x,hi) => Math.max(0,Math.min(hi,x));

// Fit a line y=ax+b to border crossings. Sample well-separated pairs,
// then refit the largest consensus; headings, fingers and shadows are outliers.
function borderLine(points, length) {
  const stride = Math.max(1, Math.floor(points.length/32));
  let best = null, top = length * 0.40;
  for (let i=0; i<points.length; i+=stride) {
    const [x,y] = points[i];
    for (let j=i+stride; j<points.length; j+=stride) {
      const [u,v] = points[j];
      if (u-x < length*.28) continue;
      const a=(v-y)/(u-x), b=y-a*x;
      if (Math.abs(a)>.45) continue;
      let count=0,sx=0,sy=0,sxx=0,sxy=0;
      for (const [p,q] of points) {
        if (Math.abs(q-a*p-b)>2.4) continue;
        count++; sx+=p; sy+=q; sxx+=p*p; sxy+=p*q;
      }
      if (count<=top) continue;
      const slope=(sxy*count-sx*sy)/(sxx*count-sx*sx);
      best=[slope,(sy-slope*sx)/count];
      top=count;
    }
  }
  return best;
}

function findSheet({data,width:w,height:h}) {
  const gray=new Uint8Array(w*h), hist=new Uint32Array(256), edge=new Uint32Array(256);
  let edgeN=0;
  for(let y=0; y<h; y++) for(let x=0; x<w; x++) {
    const i=y*w+x, j=i*4;
    const value=(data[j]*77+data[j+1]*150+data[j+2]*29)>>8;
    gray[i]=value;
    hist[value]++;
    if(x<3 || y<3 || x>=w-3 || y>=h-3) {edge[value]++;edgeN++;}
  }
  function percentile(bins,n) {
    for(let i=0;i<256;i++) if((n-=bins[i])<=0) return i;
    return 255;
  }
  const white=percentile(hist,w*h*.8), dark=percentile(edge,edgeN*.75);
  if(white<135 || white-dark<38) return null;
  const cut=(white+dark)/2;
  function scan(horizontal,reverse) {
    const len=horizontal?w:h, depth=horizontal?h:w, points=[];
    for(let i=0;i<len;i++) {
      let run=0;
      for(let k=0;k<depth*.46;k++) {
        const d=reverse?depth-1-k:k;
        const lum=gray[horizontal?d*w+i:i*w+d];
        run=lum>cut?run+1:0;
        if(run===4) {
          if(k>=7) points.push([i,d+(reverse?3:-3)]);
          break;
        }
      }
    }
    return borderLine(points,len);
  }
  const top=scan(true,false), bottom=scan(true,true), left=scan(false,false), right=scan(false,true);
  if(!top || !bottom || !left || !right) return null;
  function intersect([a,b],[c,d]) {
    const x=(d+c*b)/(1-c*a);
    return [x,a*x+b];
  }
  const corners=[intersect(top,left),intersect(top,right),intersect(bottom,right),intersect(bottom,left)];
  if(corners.some(([x,y])=>x<4||y<4||x>w-5||y>h-5))return null;
  const [t,r,b,l]=corners.map((p,i)=>distance(p,corners[(i+1)%4]));
  const ratio=Math.max(t+b,l+r)/Math.min(t+b,l+r);
  if(ratio<1.20 || ratio>1.65 || Math.abs(t-b)>.24*Math.max(t,b) || Math.abs(l-r)>.24*Math.max(l,r))return null;
  let area=0;
  for(let i=0;i<4;i++) {
    const [x,y]=corners[i], [u,v]=corners[(i+1)%4], len=distance([x,y],[u,v]);
    area+=x*v-y*u;
    // Each of the four paper edges must have a bright interior AND darker exterior.
    const nx=(y-v)/len, ny=(u-x)/len;
    let good=0;
    for(let j=1;j<=48;j++) {
      const cx=x+(u-x)*j/49, cy=y+(v-y)*j/49;
      const sample=k=>gray[Math.round(cy+k*ny)*w+Math.round(cx+k*nx)];
      if(sample(4)>cut && sample(-4)<cut && sample(4)-sample(-4)>26) good++;
    }
    if(good<39)return null;
  }
  if(area<.74*w*h)return null;
  return corners;
}

// Inverse homography maps every destination pixel to the source quadrilateral.
// Bilinear interpolation preserves small indices without triangle seams.
function projector([[x,y],[u,v],[p,q],[s,t]]) {
  const dx=u-p,dy=v-q,ex=s-p,ey=t-q,fx=x-u+p-s,fy=y-v+q-t;
  const det=dx*ey-dy*ex;
  const g=(fx*ey-fy*ex)/det, h=(dx*fy-dy*fx)/det;
  return [u*(1+g)-x,s*(1+h)-x,x,v*(1+g)-y,t*(1+h)-y,y,g,h];
}

async function warp(canvas, corners) {
  const {width:w,height:h}=canvas;
  const source=canvas.getContext('2d').getImageData(0,0,w,h).data;
  const [a,b,c,d,e,f,g,k]=projector(corners);
  const width=Math.max(distance(corners[0],corners[1]),distance(corners[2],corners[3]));
  const height=Math.max(distance(corners[0],corners[3]),distance(corners[1],corners[2]));
  const scale=Math.min(1,3840/Math.max(width,height),Math.sqrt(10000000/(width*height)));
  const W=canvas.width=Math.round(width*scale), H=canvas.height=Math.round(height*scale);
  const ctx=canvas.getContext('2d');
  let lastYield=performance.now();
  for(let row=0;row<H;row+=64) {
    const part=ctx.createImageData(W,Math.min(64,H-row)), dst=part.data;
    let i=0;
    for(let j=row;j<row+part.height;j++) {
      const v=j/(H-1), bx=b*v+c, by=e*v+f, z=k*v+1;
      for(let x=0;x<W;x++) {
        const u=x/(W-1), inv=1/(g*u+z);
        const sx=clamp((a*u+bx)*inv,w-1.001),sy=clamp((d*u+by)*inv,h-1.001);
        const ix=sx|0,iy=sy|0,tx=sx-ix,ty=sy-iy;
        let pos=(iy*w+ix)*4;
        for(let ch=0;ch<3;ch++,pos++) {
          const lo=source[pos]*(1-tx)+source[pos+4]*tx;
          const hi=source[pos+w*4]*(1-tx)+source[pos+w*4+4]*tx;
          dst[i++]=lo*(1-ty)+hi*ty;
        }
        dst[i++]=255;
      }
    }
    ctx.putImageData(part,0,row);
    if(performance.now()-lastYield>20){
      await new Promise(resolve=>setTimeout(resolve,0));
      lastYield=performance.now();
    }
  }
}

async function rectifyPaper(file) {
  if(!file || file.size>32*1024*1024 || !/^image\/(jpeg|png|webp)$/i.test(file.type))return file;
  const url=URL.createObjectURL(file), img=new Image(), canvas=document.createElement('canvas');
  try {
    // HTMLImageElement and drawImage both honour EXIF orientation in modern browsers.
    img.src=url;
    await img.decode();
    const w=img.naturalWidth,h=img.naturalHeight;
    if(Math.min(w,h)<540 || w*h>52000000 || Math.max(w,h)>2.05*Math.min(w,h))return file;
    const ctx=canvas.getContext('2d',{willReadFrequently:true});
    function draw(scale) {
      canvas.width=Math.round(w*scale);
      canvas.height=Math.round(h*scale);
      ctx.fillStyle='#fff';
      ctx.fillRect(0,0,canvas.width,canvas.height);
      ctx.imageSmoothingQuality='high';
      ctx.drawImage(img,0,0,canvas.width,canvas.height);
    }
    draw(Math.min(1,560/Math.max(w,h)));
    const pw=canvas.width, ph=canvas.height;
    const corners=findSheet(ctx.getImageData(0,0,pw,ph));
    if(!corners)return file;
    draw(Math.min(1,4000/Math.max(w,h),Math.sqrt(11500000/(w*h))));
    img.removeAttribute('src');
    // Leave a slight safety margin for thin lines near the sheet boundary.
    const cx=corners.reduce((n,p)=>n+p[0],0)/4,cy=corners.reduce((n,p)=>n+p[1],0)/4;
    await warp(canvas,corners.map(([x,y])=>[
      (x+.5+(x-cx)*.01)*canvas.width/pw,
      (y+.5+(y-cy)*.01)*canvas.height/ph
    ]));
    const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',.96));
    if(!blob?.size)return file;
    return new File([blob],'paper.jpg',{type:blob.type,lastModified:file.lastModified});
  } catch {
    return file;
  } finally {
    URL.revokeObjectURL(url);
    canvas.width=canvas.height=1;
    img.removeAttribute('src');
  }
}

// Refine one page at preview scale; all output coordinates still refer to
// the full upright source. No OCR. A dark stroke must differ from nearby
// background as well as its global paper colour (shadows and phone noise).
function refineRegions({data,width:w,height:h}, regions) {
  const gray=new Uint8Array(w*h), ink=new Uint8Array(w*h);
  const unit=Math.min(w,h);
  const radius=Math.max(3,Math.round(unit*.006));
  const pad=Math.max(3,Math.round(unit*.006));
  for(let i=0,j=0;i<gray.length;i++,j+=4)
    gray[i]=(data[j]*77+data[j+1]*150+data[j+2]*29)>>8;
  for(let y=0;y<h;y++)for(let x=0;x<w;x++) {
    const p=y*w+x, v=gray[p];
    if(v>=220)continue;
    const max=Math.max(gray[p-Math.min(x,radius)],gray[p+Math.min(w-1-x,radius)],
      gray[p-Math.min(y,radius)*w],gray[p+Math.min(h-1-y,radius)*w]);
    if(max-v>=32)ink[p]=1;
  }
  const dims=[w,h,w,h];
  const boxes=regions.map(r=>r.map((n,i)=>clamp(Math.round(n*dims[i]/1000),dims[i])));
  const result=boxes.map(r=>r.slice());
  function adjust(index,side) {
    const axis=side%2, cross=1-axis, sign=side<2?-1:1;
    const rect=result[index], origin=boxes[index], start=origin[side];
    const span=origin[axis+2]-origin[axis];
    let limit=Math.min(Math.round(dims[axis]*.045),Math.max(4*pad,Math.round(span*.32)),
      sign>0?dims[axis]-start:start);
    // Stop at the gutter halfway to the next question. Repeated shared
    // passages use identical coordinates and never act as neighbours.
    for(const other of boxes) {
      if(other===origin)continue;
      const overlap=Math.min(origin[cross+2],other[cross+2])-Math.max(origin[cross],other[cross]);
      if(overlap<=0)continue;
      const gap=sign*(other[(side+2)%4]-start);
      if(gap>=0) limit=Math.min(limit,Math.floor(gap/2-dims[axis]/1000));
      else if(other[axis]<start && other[axis+2]>start) limit=0;
    }
    if(limit<1)return;
    const n=rect[cross+2]-rect[cross];
    const stride=axis===1?1:w;
    const band=Math.max(2,Math.min(pad,limit));
    let last=-band, best=0, longest=0;
    for(let offset=-band;offset<limit;offset++) {
      const at=start+(sign===1?offset:-offset-1);
      if(at<0 || at>=dims[axis])continue;
      let pos=axis===1?at*w+rect[0]:rect[1]*w+at;
      let hits=0;
      for(let i=0;i<n && hits<2;i++,pos+=stride)hits+=ink[pos];
      if(hits>=2)last=offset+1;
      else {
        const gap=offset+1-last;
        if(gap>longest) {
          longest=gap;
          best=Math.max(0,last+Math.ceil(gap/2));
        }
        if(gap>=2*band)break;
      }
    }
    // Never extend to an arbitrary hard limit through a dense printed area.
    if(longest>=band && best>0)rect[side]=start+sign*best;
  }
  for(let i=0;i<boxes.length;i++) {
    for(const side of [1,3,0,2,1,3])adjust(i,side);
  }
  return result.map((rect,i)=>rect.map((value,j)=>{
    if(value===boxes[i][j])return regions[i][j];
    const n=value*1000/dims[j];
    return j<2?Math.floor(n):Math.ceil(n);
  }));
}

async function refineBoxes(file,questions) {
  const copy=questions.map(q=>({...q,regions:q.regions.map(r=>r.slice())}));
  const regions=copy.flatMap(q=>q.regions);
  if(!file || !regions.length || regions.length>192 ||
    regions.some(r=>r.length!==4 || !r.every(Number.isFinite)))return copy;
  const url=URL.createObjectURL(file), img=new Image(), canvas=document.createElement('canvas');
  try {
    img.src=url;
    await img.decode();
    const w=img.naturalWidth,h=img.naturalHeight;
    const scale=Math.min(1,2200/Math.max(w,h),Math.sqrt(3300000/(w*h)));
    canvas.width=Math.round(w*scale);
    canvas.height=Math.round(h*scale);
    const ctx=canvas.getContext('2d',{willReadFrequently:true});
    ctx.fillStyle='#fff';
    ctx.fillRect(0,0,canvas.width,canvas.height);
    ctx.drawImage(img,0,0,canvas.width,canvas.height);
    const corrected=refineRegions(ctx.getImageData(0,0,canvas.width,canvas.height),regions);
    let i=0;
    for(const q of copy)q.regions=q.regions.map(()=>corrected[i++]);
    return copy;
  } catch {
    return copy;
  } finally {
    URL.revokeObjectURL(url);
    canvas.width=canvas.height=1;
    img.removeAttribute('src');
  }
}



Object.assign(window,{rectifyPaper,refineBoxes})})();
