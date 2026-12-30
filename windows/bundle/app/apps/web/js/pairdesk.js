const sessionKey = 'starplus.pair.desktop.v1';
const $ = id => document.getElementById(id);

function drawQr(canvas, url) {
  const qr = globalThis.qrcode(0, 'M');
  qr.addData(url);
  qr.make();
  const n = qr.getModuleCount(), cell = 8;
  canvas.width = canvas.height = (n + 8) * cell;
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#fff';
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = '#0b1734';
  for (let r = 0; r < n; ++r) {
    for (let c = 0; c < n; ++c) {
      if (qr.isDark(r, c)) ctx.fillRect((c + 4) * cell, (r + 4) * cell, cell, cell);
    }
  }
}

export function initPairDesk({ busy, occupied, previewing = () => false, start, notify }) {
  if (!['127.0.0.1','localhost','[::1]'].includes(location.hostname)) return;
  const button = $('btnPairPhone'), dialog = $('phonePairDialog'), inbox = $('phoneInbox');
  const picker = $('phoneAddress'), qr = $('phoneQr');
  button.hidden = false;
  let token = '', state = {}, socket, retryTimer, watchdog, attempts = 0;
  let working = false, connected = false, failed = '', urls = [], paused = false;
  let claimed = new Set(), parked = '', claim = null;
  try { token = sessionStorage.getItem(sessionKey) || ''; } catch {}

  function setToken(value) {
    token = value;
    try {
      if (value) sessionStorage.setItem(sessionKey, value);
      else sessionStorage.removeItem(sessionKey);
    } catch {}
  }

  async function api(path, body) {
    const headers = {};
    if (token) headers.Authorization = 'Bearer ' + token;
    if (body) headers['Content-Type'] = 'application/json';
    const response = await fetch('/api/pair/' + path, {
      method: body ? 'POST' : 'GET', headers, cache: 'no-store',
      body: body ? JSON.stringify(body) : undefined, signal: AbortSignal.timeout(25000)
    });
    if (!response.ok) {
      if (response.status === 401) expire();
      const detail = (await response.json().catch(() => ({}))).detail;
      throw new Error(typeof detail === 'string' ? detail : '连接失败，请检查家庭网络后重试。');
    }
    return path.startsWith('image/') ? response.blob() : response.json();
  }

  function showQr() {
    try {
      drawQr(qr, urls[Number(picker.value) || 0]);
      qr.hidden = false;
    } catch {
      qr.hidden = true;
      failed = '二维码生成失败，请刷新电脑页面重试。';
      $('phoneError').textContent = failed;
      $('phoneError').hidden = false;
    }
  }

  function expiry() {
    if ($('phoneScan').hidden) return;
    const seconds = Math.ceil(state.expires_at - Date.now() / 1000);
    if (seconds <= 0) { expire(); return; }
    $('phoneExpiry').textContent = '请在 ' + Math.floor(seconds / 60) + ':' +
      String(seconds % 60).padStart(2,'0') + ' 内扫码';
  }

  function pending() {
    return (state.pending || []).filter(item => !claimed.has(item.id));
  }

  function render() {
    const list = pending();
    const status = !token ? (working ? '正在生成二维码…' : '需要重新配对') :
      !connected ? '正在连接电脑服务…' : !state.paired ? '等待手机扫码' :
      state.online ? '手机已连接' : '手机已离线，等待自动重连';
    inbox.hidden = !token && !failed;
    inbox.textContent = list.length ? '待接收 ' + list.length + ' 张' :
      !token ? '重新配对' : !connected ? '重连中' :
      !state.paired ? '等待扫码' : state.online ? '手机已连接' : '手机离线';
    inbox.classList.toggle('pair-pending', !!list.length);
    const online = !!(connected && state.paired && state.online);
    inbox.classList.toggle('pair-online', online);
    $('phoneStatus').classList.toggle('pair-online', online);
    $('phoneStatus').textContent = status;
    const choices = token && !state.paired ? state.urls?.length ? state.urls :
      state.url ? [state.url] : [] : [];
    if (choices.join('|') !== urls.join('|')) {
      urls = choices.slice();
      picker.replaceChildren(...urls.map((url, i) => new Option(new URL(url).host, String(i))));
      if (urls.length) showQr();
      else qr.width = 0;
    }
    $('phoneScan').hidden = !urls.length;
    $('phoneChoose').hidden = urls.length < 2;
    $('phoneHint').hidden = !state.paired;
    const hint = $('phoneHint');
    hint.classList.toggle('pair-preview-warning', Boolean(list.length && previewing()));
    hint.textContent = list.length ?
      '待接收 ' + list.length + ' 张，下一张为' + (list[0].mode === 'paper' ? '整卷' : '自动识别') +
      (previewing() ? '。接收后将放弃当前预览和裁剪调整。' : '。接收后可在电脑上预览和裁剪。') :
      '手机拍照后，请在电脑上检查图片并确认。连续拍摄的照片会按顺序排队。';
    $('phoneError').textContent = failed;
    $('phoneError').hidden = !failed;
    $('phoneRetry').hidden = !!token || working;
    const back = $('phoneBack');
    back.hidden = !state.paired || !!list.length;
    back.textContent = previewing() ? '返回预览' : '返回辅导';
    back.disabled = working;
    $('phoneRevoke').hidden = !token;
    $('phoneRevoke').textContent = state.paired ? '断开配对' : '取消配对';
    $('phoneReceive').hidden = !list.length;
    $('phoneReceive').textContent = working ? '正在接收…' : '接收下一张';
    $('phoneRevoke').disabled = $('phoneReceive').disabled = $('phoneClose').disabled = working;
    expiry();
  }

  function disconnect() {
    clearTimeout(retryTimer);
    clearTimeout(watchdog);
    connected = false;
    const old = socket;
    socket = null;
    old?.close();
  }

  function reset() {
    disconnect();
    setToken('');
    state = {};
    attempts = 0;
    parked = failed = '';
    claimed.clear();
    claim = null;
  }

  function expire() {
    reset();
    failed = '配对已失效，请重新扫码。';
    render();
  }

  function reconnect() {
    disconnect();
    if (!token || paused) return;
    retryTimer = setTimeout(connect, Math.min(12000, 600 * 2 ** Math.min(attempts++, 5)));
    render();
  }

  function connect() {
    disconnect();
    if (!token || paused) return;
    const wsUrl = new URL('/api/pair/ws', location.href);
    wsUrl.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const ws = socket = new WebSocket(wsUrl);
    watchdog = setTimeout(reconnect, 12000);
    ws.onopen = () => { if (socket === ws) ws.send(JSON.stringify({token})); };
    ws.onmessage = event => {
      if (socket !== ws) return;
      let next;
      try { next = JSON.parse(event.data); } catch { return; }
      if (!Array.isArray(next?.pending)) return;
      clearTimeout(watchdog);
      watchdog = setTimeout(reconnect, 40000);
      attempts = 0;
      connected = true;
      state = next;
      render();
      const head = pending()[0];
      if (!head || parked === head.id || working) return;
      // 只在空闲首页预览首张。之后的照片保留在服务端，心跳或重连不会替用户换图。
      parked = head.id;
      if (!busy() && !previewing() && !occupied() && !failed) void receive(false);
      else if (!dialog.open) notify('手机照片已排队，点击顶部「待接收」查看。');
    };
    ws.onclose = event => {
      if (socket !== ws) return;
      if (event.code === 4401) expire();
      else reconnect();
    };
  }

  async function create() {
    if (token || working) return;
    working = true;
    failed = '';
    render();
    try {
      const {desktop_token, ...data} = await api('create', {});
      setToken(desktop_token);
      state = data;
      connect();
    } catch (err) { failed = err.message; }
    finally { working = false; render(); }
  }

  async function receive(manual) {
    const head = pending()[0];
    if (working || !head) return;
    if (busy()) {
      if (manual) {
        failed = '请先结束当前操作，再接收下一张。';
        render();
      }
      return;
    }
    const wasPreviewing = previewing();
    const replace = wasPreviewing || occupied();
    if (replace && (!manual || !confirm(wasPreviewing
      ? '放弃当前图片预览和所有裁剪调整，接收下一张照片？'
      : '接收这张手机照片并离开当前题目或试卷？'))) return;
    working = true;
    failed = '';
    const active = token;
    if (!dialog.open) dialog.showModal();
    render();
    try {
      const blob = await api('image/' + encodeURIComponent(head.id));
      if (!blob.type.startsWith('image/')) throw new Error('无法读取照片，请重新拍摄。');
      const file = new File([blob], 'phone.' + blob.type.split('/')[1], {type: blob.type});
      const img = new Image();
      img.src = URL.createObjectURL(file);
      try { await img.decode(); } finally { URL.revokeObjectURL(img.src); }
      if (active !== token || busy() || (!wasPreviewing && previewing()) || (!replace && occupied())) return;
      // 回执只代表已领取照片，进入预览后仍然由用户确认是否开始辅导。
      if (claim?.id !== head.id) claim = {id: head.id, claim_id: crypto.randomUUID()};
      let receipt;
      try { receipt = await api('ack', claim); }
      catch (err) {
        if (active !== token) throw err;
        receipt = await api('ack', claim);
      }
      if (active !== token) return;
      claimed.add(head.id);
      if (claimed.size > 128) claimed.delete(claimed.values().next().value);
      parked = pending()[0]?.id || '';
      if (!receipt.accepted) return;
      dialog.close();
      await start(file, head.mode);
    } catch (err) { failed = err.message || '接收失败，请重试。'; }
    finally { working = false; render(); }
  }

  async function revoke() {
    if (!token || working || (pending().length && !confirm('断开后待接收的照片将清除，继续吗？'))) return;
    working = true;
    render();
    try {
      await api('revoke', {});
      reset();
      dialog.close();
    } catch (err) { failed = err.message; }
    finally { working = false; render(); }
  }

  function open() {
    if (!dialog.open) dialog.showModal();
    if (!token) void create();
    else render();
  }
  button.onclick = inbox.onclick = open;
  picker.onchange = showQr;
  $('phoneBack').onclick = $('phoneClose').onclick = () => dialog.close();
  $('phoneReceive').onclick = () => receive(true);
  $('phoneRetry').onclick = create;
  $('phoneRevoke').onclick = revoke;
  dialog.oncancel = event => { if (working) event.preventDefault(); };
  window.addEventListener('pagehide', () => { paused = true; disconnect(); });
  window.addEventListener('pageshow', () => { if (paused) { paused = false; connect(); } });
  window.addEventListener('online', connect);
  setInterval(expiry, 1000);
  if (token) { render(); connect(); }
}
