// Phone only transports images. Recognition, paper slicing and tutoring remain on the desktop.
const $ = id => document.getElementById(id);
const MiB = 1024 * 1024, MAX_QUEUE = 8;
const key = 'starplus.phone.pair.v1';
const newId = () => Array.from(crypto.getRandomValues(new Uint8Array(16)),
  b => b.toString(16).padStart(2, '0')).join('');
const getSaved = () => {
  try { return JSON.parse(sessionStorage.getItem(key)) || {}; }
  catch { return {}; }
};
const save = v => {
  try { if (v) sessionStorage.setItem(key, JSON.stringify(v)); else sessionStorage.removeItem(key); }
  catch { /* Private mode can still pair until this tab is closed. */ }
};
const saved = getSaved();
const code = location.hash.slice(1);
if (code) history.replaceState(null, '', location.pathname);
const deviceId = saved.deviceId || newId();
let session = code ? { code, deviceId } : saved;
const queue = [];
let ended = false, connection, joining = false, uploading = false, sent = 0;
let retries = 0, timer, heartbeat, uploadTimer, retryDelay = 1000, uploadController;
let connected = false, desktopOnline = false, pending = 0;
const mode = () => document.querySelector('input[name="mode"]:checked').value;
const status = (text, ready = false) => {
  $('connection').textContent = text;
  $('connection').classList.toggle('online', ready);
};
function render() {
  if (ended || !session.token) return;
  $('actions').hidden = false;
  const full = queue.length >= MAX_QUEUE;
  $('shoot').disabled = $('album').disabled = full;
  $('shootLabel').textContent = mode() === 'paper' ? '拍整张试卷' : sent || queue.length ? '再拍一张' : '拍照';
  $('hint').textContent = !desktopOnline
    ? '请保持电脑端开启，恢复连接后会自动续传。'
    : mode() === 'paper' ? '拍全试卷四角，发送后在电脑上选题。' : '对准题目拍摄，可连续发送多张照片。';
  const parts = [];
  if (sent) parts.push('已发送 ' + sent + ' 张');
  if (queue.length) parts.push((uploading ? '传送中 ' : '等待发送 ') + queue.length + ' 张');
  if (pending && !queue.length) parts.push('电脑待接收 ' + pending + ' 张');
  if (full) parts.push('请等候传送');
  $('progress').textContent = parts.join(' · ');
}
function expire(message = '连接已失效，请在电脑上重新扫码配对。') {
  ended = true;
  clearTimeout(timer); clearTimeout(heartbeat); clearTimeout(uploadTimer);
  uploadController?.abort(); connection?.close();
  session = {};
  save(null);
  $('actions').hidden = $('retry').hidden = true;
  $('rescan').hidden = false;
  status('未连接');
  $('hint').textContent = message + (queue.length ? ' 还有 ' + queue.length + ' 张未发送，请重新选择。' : '');
  queue.length = 0;
}
async function api(path, init = {}, timeout = 12000, controller = new AbortController()) {
  const abortTimer = setTimeout(() => controller.abort(), timeout);
  try {
    const response = await fetch('/api/pair/' + path, {
      ...init, signal: controller.signal, cache: 'no-store', credentials: path === 'join' ? 'same-origin' : 'omit',
      headers: { ...init.headers, ...(session.token ? { Authorization:'Bearer ' + session.token } : {}) },
    });
    if (!response.ok) throw Object.assign(new Error(), { status: response.status });
    return await response.json();
  } finally { clearTimeout(abortTimer); }
}
function online(data) {
  if (ended) return;
  connected = true;
  desktopOnline = !!data.online;
  pending = Number(data.pending_count) || 0;
  retries = 0;
  $('retry').hidden = true;
  status(desktopOnline ? '电脑已连接' : '等待电脑', desktopOnline);
  render();
  if (!uploadTimer) uploadNext();
}
function schedule() {
  if (ended) return;
  connected = desktopOnline = false;
  status('正在重连');
  if (!session.token) $('hint').textContent = '请检查 Wi-Fi 和电脑端，正在自动重试。';
  render();
  $('retry').hidden = !!session.token;
  clearTimeout(timer);
  timer = setTimeout(connect, Math.min(1000 * 2 ** retries++, 12000));
}
function monitor() {
  const socket = connection = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') +
    location.host + '/api/pair/ws');
  function watch(ms) {
    clearTimeout(heartbeat);
    heartbeat = setTimeout(() => {
      if (socket !== connection || ended) return;
      connection = null;
      socket.close();
      schedule();
    }, ms);
  }
  watch(12000);
  socket.onopen = () => {
    if (socket === connection) socket.send(JSON.stringify({ token: session.token }));
  };
  socket.onmessage = event => {
    if (socket !== connection || ended) return;
    try {
      const data = JSON.parse(event.data);
      if (typeof data.online !== 'boolean') return;
      watch(36000);
      online(data);
    } catch { /* Ignore invalid state frames and let the heartbeat recover. */ }
  };
  socket.onclose = event => {
    if (socket !== connection || ended) return;
    clearTimeout(heartbeat);
    connection = null;
    if (event.code === 4401) return expire();
    schedule();
  };
}
async function connect() {
  if (ended || joining || connection) return;
  clearTimeout(timer);
  if (!session.token && !session.code) return expire('请用手机扫描电脑上「手机拍照」的二维码。');
  joining = true;
  try {
    if (!session.token) {
      save(session);
      const answer = await api('join', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ code: session.code, device_id: deviceId }),
      });
      if (ended) return;
      if (!answer.phone_token) throw new Error();
      session = { deviceId, token: answer.phone_token };
      save(session);
    }
    if (!ended) monitor();
  } catch (err) {
    if ([400,401,403,404,409,410,422].includes(err.status)) {
      return expire(err.status === 409 ? '已有设备配对，请在电脑上重新生成二维码。' : undefined);
    }
    schedule();
  } finally { joining = false; }
}

// Decode with the browser's EXIF orientation, preserve small originals and bound canvas allocation.
async function prepare(file, paper) {
  if (!file.size || file.size > 64 * MiB || /svg|gif/i.test(file.type)) throw Error('不支持此图片，请改用 JPG 或 PNG。');
  const url = URL.createObjectURL(file), image = new Image(), canvas = document.createElement('canvas');
  try {
    image.src = url;
    await image.decode();
    const w = image.naturalWidth, h = image.naturalHeight;
    if (!w || !h) throw Error();
    const s = Math.min(1, (paper ? 4608 : 3200) / Math.max(w,h),
      Math.sqrt((paper ? 15000000 : 7800000) / (w*h)));
    if (s === 1 && file.size <= 4 * MiB && /^image\/(jpeg|png|webp)$/i.test(file.type)) return file;
    canvas.width = Math.max(1,Math.round(w*s));
    canvas.height = Math.max(1,Math.round(h*s));
    const ctx = canvas.getContext('2d',{alpha:false});
    ctx.fillStyle = '#fff';
    ctx.fillRect(0,0,canvas.width,canvas.height);
    ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(image,0,0,canvas.width,canvas.height);
    for (const quality of [paper ? .96 : .93, .86]) {
      const blob = await new Promise(resolve => canvas.toBlob(resolve,'image/jpeg',quality));
      if (blob?.size && blob.size <= 16 * MiB) return blob;
    }
    throw Error();
  } catch {
    throw Error('无法处理这张图片，请拍照或选择 JPG、PNG 图片。');
  } finally {
    canvas.width = canvas.height = 1;
    image.removeAttribute('src');
    URL.revokeObjectURL(url);
  }
}
function enqueue(files) {
  if (!session.token || ended || !files.length) return;
  const room = MAX_QUEUE - queue.length;
  $('notice').textContent = files.length > room ? '本次仅接收前 ' + room + ' 张，其余请稍后选择。' : '';
  for (const file of files.slice(0, room)) queue.push({ id: newId(), mode: mode(), file });
  render();
  if (!uploadTimer) uploadNext();
}
async function uploadNext() {
  if (uploading || !queue.length || !connected || ended) return;
  const item = queue[0];
  uploading = true;
  render();
  try {
    if (!item.blob) {
      try { item.blob = await prepare(item.file, item.mode === 'paper'); }
      catch (err) { queue.shift(); $('notice').textContent = err.message; return; }
      item.file = null;
    }
    if (ended || !connected) return;
    const data = new FormData();
    data.append('id', item.id);
    data.append('mode', item.mode);
    const ext = ({'image/png':'png','image/webp':'webp'})[item.blob.type] || 'jpg';
    data.append('file', item.blob, 'photo.' + ext);
    uploadController = new AbortController();
    const ack = await api('upload', { method:'POST', body:data }, 60000, uploadController);
    if (ended) return;
    if (!ack.ok || ack.id !== item.id) throw new Error();
    queue.shift();
    sent++;
    retryDelay = 1000;
  } catch (err) {
    if (ended) return;
    if ([401,403,409,410].includes(err.status)) return expire();
    if ([400,413,415,422].includes(err.status)) {
      queue.shift();
      $('notice').textContent = err.status === 413 ? '图片过大，请重新拍摄。' : '图片未发送，请换一张照片。';
    } else {
      const wait = err.status === 429 ? 3000 : retryDelay;
      retryDelay = Math.min(12000, retryDelay*2);
      uploadTimer = setTimeout(() => { uploadTimer = null; uploadNext(); }, wait);
    }
  } finally {
    uploading = false;
    uploadController = null;
    render();
    if (!uploadTimer) uploadNext();
  }
}
function reconnect() {
  if (ended || joining) return;
  if (connection?.readyState === WebSocket.OPEN) {
    connection.send('ping');
    clearTimeout(heartbeat);
    heartbeat = setTimeout(() => { connection?.close(); }, 9000);
  } else if (!connection) connect();
}
$('shoot').onclick = () => $('cameraFile').click();
$('album').onclick = () => $('albumFile').click();
for (const id of ['cameraFile','albumFile']) {
  $(id).onchange = event => {
    const files = Array.from(event.target.files || []);
    event.target.value = '';
    enqueue(files);
  };
}
for (const radio of document.querySelectorAll('input[name="mode"]')) radio.onchange = render;
$('retry').onclick = reconnect;
window.addEventListener('online', reconnect);
window.addEventListener('offline', () => {
  if (ended) return;
  const old = connection;
  connection = null;
  old?.close();
  schedule();
});
window.addEventListener('pageshow', e => { if (e.persisted) reconnect(); });
window.addEventListener('pagehide', () => { connection?.close(); });
document.addEventListener('visibilitychange', () => { if (!document.hidden) reconnect(); });
connect();
