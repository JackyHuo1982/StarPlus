/**
 * StarPlus 1.0 · 全屏高清屏幕截图与原图坐标框选工作台（原生 ESM，零外部依赖）
 *
 * 特性：
 * - 保留 100% 原始分辨率（naturalWidth × naturalHeight），不在预览阶段降采样
 * - 鼠标滚轮以指针为中心无极缩放（20% ~ 400%），右键/中键/空格+左键拖动平移
 * - 左键拖拽框选题目或绘制白色遮挡块（盖住姓名/学号），支持撤销与清空
 * - 集成浏览器 getDisplayMedia() 屏幕捕获：支持「一次授权、连续抓帧」与「3 秒延时抓帧」
 * - 导出直接从原图真实像素裁剪为 PNG（超大未裁剪图自动回退高质量 JPEG）
 */

function clamp(v, min, max) {
  return Math.max(min, Math.min(max, v));
}

function normalizeRect(a, b) {
  return {
    x: Math.min(a.x, b.x),
    y: Math.min(a.y, b.y),
    w: Math.abs(a.x - b.x),
    h: Math.abs(a.y - b.y),
  };
}

export function createFullscreenCropper({ els, showToast, onSubmitBlob, onCloseSync, onShareStateChange }) {
  const modal = els.modal;
  const stage = els.stage;
  const canvas = els.canvas;
  const ctx = canvas ? canvas.getContext('2d') : null;

  const state = {
    open: false,
    img: null,
    file: null,
    tool: 'crop', // 'crop' | 'mask'
    zoom: 1,
    panX: 0,
    panY: 0,
    viewW: 1280,
    viewH: 720,
    dpr: Math.min(window.devicePixelRatio || 1, 2),
    cropRect: null, // 原图像素坐标 { x, y, w, h }
    maskRects: [], // 原图像素坐标数组
    dragMode: null, // 'crop' | 'mask' | 'pan' | null
    dragStartScreen: null,
    dragStartPan: null,
    dragStartImg: null,
    dragCurImg: null,
    spaceDown: false,
    captureStream: null,
    captureVideo: null,
    lastFrameCanvas: null,
    lastFrameValid: false,
    lastFrameTimer: null,
    countdownTimer: null,
    countdownLeft: 0,
  };

  function isShareActive() {
    if (!state.captureStream) return false;
    return state.captureStream.getVideoTracks().some((t) => t.readyState === 'live');
  }

  function syncShareUi() {
    const active = isShareActive();
    if (els.btnRefreshFrame) els.btnRefreshFrame.classList.toggle('hidden', !active);
    if (els.btnDelayedFrame) els.btnDelayedFrame.classList.toggle('hidden', !active);
    if (els.btnStopShare) els.btnStopShare.classList.toggle('hidden', !active);
    if (els.shareHint) {
      els.shareHint.textContent = active
        ? '共享中：在 PDF/Word 点浏览器浮条「停止分享」会自动抓下最后一帧；也可点「刷新抓帧 / 3秒抓帧」'
        : '滚轮缩放 · 右键/空格+左键平移 · 左键框选单题 · Enter 提交解题';
    }
    if (typeof onShareStateChange === 'function') {
      onShareStateChange(active);
    }
  }

  function clearCountdown() {
    if (state.countdownTimer) {
      clearInterval(state.countdownTimer);
      state.countdownTimer = null;
    }
    state.countdownLeft = 0;
    if (els.btnDelayedFrame) {
      els.btnDelayedFrame.textContent = '⏱ 3秒抓帧';
      els.btnDelayedFrame.disabled = false;
    }
  }

  function startLastFrameCache() {
    stopLastFrameCache({ clearBuffer: true });
    if (!state.lastFrameCanvas) {
      state.lastFrameCanvas = document.createElement('canvas');
    }
    const captureOnce = () => {
      if (!isShareActive() || !state.captureVideo) return;
      const v = state.captureVideo;
      if (v.readyState < 2 || !v.videoWidth || !v.videoHeight) return;
      const buf = state.lastFrameCanvas;
      if (buf.width !== v.videoWidth || buf.height !== v.videoHeight) {
        buf.width = v.videoWidth;
        buf.height = v.videoHeight;
      }
      const bCtx = buf.getContext('2d');
      if (!bCtx) return;
      bCtx.drawImage(v, 0, 0, v.videoWidth, v.videoHeight);
      state.lastFrameValid = true;
    };
    captureOnce();
    state.lastFrameTimer = setInterval(captureOnce, 600);
  }

  function stopLastFrameCache({ clearBuffer = false } = {}) {
    if (state.lastFrameTimer) {
      clearInterval(state.lastFrameTimer);
      state.lastFrameTimer = null;
    }
    if (clearBuffer) {
      state.lastFrameValid = false;
      if (state.lastFrameCanvas) {
        state.lastFrameCanvas.width = 0;
        state.lastFrameCanvas.height = 0;
      }
    }
  }

  function openCanvasAsImage(srcCanvas, toastMsg) {
    const vw = srcCanvas.width;
    const vh = srcCanvas.height;
    if (!vw || !vh) return Promise.resolve(false);
    return new Promise((resolve) => {
      srcCanvas.toBlob((blob) => {
        if (!blob) return resolve(false);
        const file = new File([blob], `screen_capture_${Date.now()}.png`, { type: 'image/png' });
        const url = URL.createObjectURL(blob);
        const img = new Image();
        img.onload = () => {
          URL.revokeObjectURL(url);
          try {
            window.focus();
          } catch {
            // ignore focus block
          }
          openWithImage(img, file, { cropRect: null, maskRects: [] });
          if (toastMsg) {
            showToast(toastMsg.replace('{w}', String(vw)).replace('{h}', String(vh)), 'success');
          }
          resolve(true);
        };
        img.onerror = () => {
          URL.revokeObjectURL(url);
          resolve(false);
        };
        img.src = url;
      }, 'image/png');
    });
  }

  function stopScreenCapture({ silent = false, useLastFrame = false } = {}) {
    clearCountdown();
    // 若由浏览器原生浮条「停止分享」触发，先在内存快照中导出最后一帧再清空释放
    const shouldRestoreFrame = Boolean(useLastFrame && state.lastFrameValid && state.lastFrameCanvas && state.lastFrameCanvas.width > 0);
    let snapshotCanvas = null;
    if (shouldRestoreFrame) {
      snapshotCanvas = document.createElement('canvas');
      snapshotCanvas.width = state.lastFrameCanvas.width;
      snapshotCanvas.height = state.lastFrameCanvas.height;
      const sCtx = snapshotCanvas.getContext('2d');
      if (sCtx) {
        sCtx.drawImage(state.lastFrameCanvas, 0, 0);
      } else {
        snapshotCanvas = null;
      }
    }
    stopLastFrameCache({ clearBuffer: true });

    if (state.captureStream) {
      try {
        state.captureStream.getTracks().forEach((t) => t.stop());
      } catch {
        // ignore
      }
      state.captureStream = null;
    }
    if (state.captureVideo) {
      try {
        state.captureVideo.pause();
        state.captureVideo.srcObject = null;
      } catch {
        // ignore
      }
      state.captureVideo = null;
    }
    syncShareUi();
    if (snapshotCanvas) {
      openCanvasAsImage(snapshotCanvas, '已自动截下最后一帧（{w} × {h}），请框选题目解题').then(() => {
        snapshotCanvas.width = 0;
        snapshotCanvas.height = 0;
      });
      return;
    }
    if (!silent) {
      showToast('已结束屏幕共享');
    }
  }

  async function captureAndStopShare() {
    if (isShareActive()) {
      await grabFrameFromActiveStream();
      stopScreenCapture({ silent: true, useLastFrame: false });
      return;
    }
    if (state.lastFrameValid && state.lastFrameCanvas && state.lastFrameCanvas.width > 0) {
      stopScreenCapture({ silent: true, useLastFrame: true });
      return;
    }
    await startScreenCapture();
  }

  function resizeCanvas() {
    if (!stage || !canvas) return;
    const rect = stage.getBoundingClientRect();
    const w = Math.max(320, Math.round(rect.width || window.innerWidth));
    const h = Math.max(240, Math.round(rect.height || window.innerHeight - 110));
    state.viewW = w;
    state.viewH = h;
    state.dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(w * state.dpr);
    canvas.height = Math.round(h * state.dpr);
    canvas.style.width = `${w}px`;
    canvas.style.height = `${h}px`;
  }

  function fitToViewport() {
    if (!state.img) return;
    const pad = 28;
    const availW = Math.max(120, state.viewW - pad * 2);
    const availH = Math.max(120, state.viewH - pad * 2);
    const zx = availW / state.img.naturalWidth;
    const zy = availH / state.img.naturalHeight;
    state.zoom = clamp(Math.min(zx, zy), 0.2, 2.5);
    state.panX = (state.viewW - state.img.naturalWidth * state.zoom) * 0.5;
    state.panY = (state.viewH - state.img.naturalHeight * state.zoom) * 0.5;
    updateMetaUi();
    render();
  }

  function setZoomAt(nextZoom, anchorX = state.viewW * 0.5, anchorY = state.viewH * 0.5) {
    if (!state.img) return;
    const clamped = clamp(nextZoom, 0.2, 4.0);
    const imgX = (anchorX - state.panX) / state.zoom;
    const imgY = (anchorY - state.panY) / state.zoom;
    state.zoom = clamped;
    state.panX = anchorX - imgX * clamped;
    state.panY = anchorY - imgY * clamped;
    updateMetaUi();
    render();
  }

  function screenToImage(mx, my, { clampToImage = true } = {}) {
    if (!state.img) return { x: 0, y: 0 };
    let ix = (mx - state.panX) / state.zoom;
    let iy = (my - state.panY) / state.zoom;
    if (clampToImage) {
      ix = clamp(ix, 0, state.img.naturalWidth);
      iy = clamp(iy, 0, state.img.naturalHeight);
    }
    return { x: ix, y: iy };
  }

  function updateMetaUi() {
    if (els.zoomLabel) {
      els.zoomLabel.textContent = `${Math.round(state.zoom * 100)}%`;
    }
    if (els.dimLabel && state.img) {
      const base = `原图 ${state.img.naturalWidth} × ${state.img.naturalHeight}`;
      if (state.cropRect && state.cropRect.w > 10 && state.cropRect.h > 10) {
        const cw = Math.round(state.cropRect.w);
        const ch = Math.round(state.cropRect.h);
        els.dimLabel.textContent = `${base} · 选区 ${cw} × ${ch} px`;
      } else {
        els.dimLabel.textContent = `${base} · 尚未框选（将提交整张）`;
      }
    }
    if (els.btnUndoMask) {
      els.btnUndoMask.disabled = state.maskRects.length === 0;
    }
    if (els.btnSubmit) {
      els.btnSubmit.textContent =
        state.cropRect && state.cropRect.w > 10 && state.cropRect.h > 10
          ? '✅ 使用框选区域解题'
          : '✅ 提交整张图片解题';
    }
  }

  function setTool(tool) {
    state.tool = tool === 'mask' ? 'mask' : 'crop';
    if (els.toolBtns) {
      els.toolBtns.forEach((b) => b.classList.toggle('active', b.dataset.fsTool === state.tool));
    }
    if (canvas) {
      canvas.style.cursor = state.spaceDown ? 'grab' : 'crosshair';
    }
  }

  function drawCropOverlay(rectImg, isDragging = false) {
    const sx = state.panX + rectImg.x * state.zoom;
    const sy = state.panY + rectImg.y * state.zoom;
    const sw = rectImg.w * state.zoom;
    const sh = rectImg.h * state.zoom;
    const imgSx = state.panX;
    const imgSy = state.panY;
    const imgSw = state.img.naturalWidth * state.zoom;
    const imgSh = state.img.naturalHeight * state.zoom;

    // 暗罩仅覆盖图片区域内、选区外的部分
    ctx.save();
    ctx.fillStyle = 'rgba(2, 6, 23, 0.56)';
    ctx.fillRect(imgSx, imgSy, imgSw, Math.max(0, sy - imgSy));
    ctx.fillRect(imgSx, sy + sh, imgSw, Math.max(0, imgSy + imgSh - (sy + sh)));
    ctx.fillRect(imgSx, sy, Math.max(0, sx - imgSx), sh);
    ctx.fillRect(sx + sw, sy, Math.max(0, imgSx + imgSw - (sx + sw)), sh);

    const tooSmall = rectImg.w < 120 || rectImg.h < 60;
    const strokeColor = tooSmall ? '#f59e0b' : '#38bdf8';
    ctx.strokeStyle = strokeColor;
    ctx.lineWidth = isDragging ? 2 : 2.2;
    ctx.strokeRect(sx, sy, sw, sh);

    // 四角白色小锚点
    const hs = 6;
    ctx.fillStyle = '#ffffff';
    ctx.strokeStyle = strokeColor;
    ctx.lineWidth = 1.6;
    for (const [cx, cy] of [
      [sx, sy],
      [sx + sw, sy],
      [sx, sy + sh],
      [sx + sw, sy + sh],
    ]) {
      ctx.fillRect(cx - hs * 0.5, cy - hs * 0.5, hs, hs);
      ctx.strokeRect(cx - hs * 0.5, cy - hs * 0.5, hs, hs);
    }

    // 像素尺寸角标
    const cw = Math.round(rectImg.w);
    const ch = Math.round(rectImg.h);
    const label = tooSmall ? `${cw} × ${ch} px (选区偏小)` : `${cw} × ${ch} px`;
    ctx.font = '600 12px "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif';
    const tw = ctx.measureText(label).width;
    const pillW = tw + 14;
    const pillH = 22;
    let lx = sx;
    let ly = sy - pillH - 6;
    if (ly < 8) ly = sy + 6;
    if (lx + pillW > state.viewW - 8) lx = state.viewW - pillW - 8;
    ctx.fillStyle = tooSmall ? 'rgba(180, 83, 9, 0.92)' : 'rgba(15, 23, 42, 0.88)';
    ctx.beginPath();
    ctx.roundRect(lx, ly, pillW, pillH, 6);
    ctx.fill();
    ctx.fillStyle = '#f8fafc';
    ctx.textBaseline = 'middle';
    ctx.fillText(label, lx + 7, ly + pillH * 0.5 + 0.5);
    ctx.restore();
  }

  function render() {
    if (!ctx || !state.open) return;
    const w = state.viewW;
    const h = state.viewH;
    ctx.save();
    ctx.scale(state.dpr, state.dpr);

    // 深色工作台棋盘格底色
    ctx.fillStyle = '#090f1d';
    ctx.fillRect(0, 0, w, h);

    if (state.img) {
      const ix = state.panX;
      const iy = state.panY;
      const iw = state.img.naturalWidth * state.zoom;
      const ih = state.img.naturalHeight * state.zoom;

      // 柔和投影突出试卷边界
      ctx.save();
      ctx.shadowColor = 'rgba(0, 0, 0, 0.55)';
      ctx.shadowBlur = 24;
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(ix, iy, iw, ih);
      ctx.restore();

      ctx.imageSmoothingEnabled = state.zoom < 1.8;
      ctx.drawImage(state.img, ix, iy, iw, ih);

      // 已绘白色遮挡条
      ctx.fillStyle = '#ffffff';
      for (const r of state.maskRects) {
        ctx.fillRect(
          state.panX + r.x * state.zoom,
          state.panY + r.y * state.zoom,
          r.w * state.zoom,
          r.h * state.zoom
        );
      }

      // 当前拖拽中的遮挡或选框
      if (state.dragMode === 'mask' && state.dragStartImg && state.dragCurImg) {
        const r = normalizeRect(state.dragStartImg, state.dragCurImg);
        ctx.save();
        ctx.fillStyle = 'rgba(255, 255, 255, 0.86)';
        ctx.strokeStyle = '#64748b';
        ctx.lineWidth = 1.5;
        ctx.setLineDash([4, 3]);
        const sx = state.panX + r.x * state.zoom;
        const sy = state.panY + r.y * state.zoom;
        ctx.fillRect(sx, sy, r.w * state.zoom, r.h * state.zoom);
        ctx.strokeRect(sx, sy, r.w * state.zoom, r.h * state.zoom);
        ctx.restore();
      } else if (state.dragMode === 'crop' && state.dragStartImg && state.dragCurImg) {
        drawCropOverlay(normalizeRect(state.dragStartImg, state.dragCurImg), true);
      } else if (state.cropRect && state.cropRect.w > 10 && state.cropRect.h > 10) {
        drawCropOverlay(state.cropRect, false);
      }
    }

    ctx.restore();
  }

  function openWithImage(img, file = null, { cropRect = null, maskRects = [] } = {}) {
    if (!modal || !img) return;
    state.img = img;
    state.file = file;
    state.cropRect = cropRect ? { ...cropRect } : null;
    state.maskRects = Array.isArray(maskRects) ? maskRects.map((r) => ({ ...r })) : [];
    state.open = true;
    modal.classList.remove('hidden');
    document.body.classList.add('fs-crop-open');
    setTool('crop');
    syncShareUi();
    // 下一帧测量真实容器宽高并适应屏幕
    requestAnimationFrame(() => {
      resizeCanvas();
      fitToViewport();
    });
  }

  function closeModal({ syncBack = true } = {}) {
    if (!state.open) return;
    state.open = false;
    state.dragMode = null;
    clearCountdown();
    modal.classList.add('hidden');
    document.body.classList.remove('fs-crop-open');
    if (syncBack && typeof onCloseSync === 'function' && state.img) {
      onCloseSync({
        img: state.img,
        file: state.file,
        cropRect: state.cropRect,
        maskRects: state.maskRects,
      });
    }
  }

  function exportBlob() {
    return new Promise((resolve, reject) => {
      if (!state.img) return reject(new Error('未加载图片'));
      const img = state.img;

      const fullCanvas = document.createElement('canvas');
      fullCanvas.width = img.naturalWidth;
      fullCanvas.height = img.naturalHeight;
      const fCtx = fullCanvas.getContext('2d');
      fCtx.drawImage(img, 0, 0);

      fCtx.fillStyle = '#ffffff';
      for (const r of state.maskRects) {
        fCtx.fillRect(r.x, r.y, r.w, r.h);
      }

      let outCanvas = fullCanvas;
      const hasCrop = state.cropRect && state.cropRect.w > 10 && state.cropRect.h > 10;
      if (hasCrop) {
        const sx = Math.max(0, Math.round(state.cropRect.x));
        const sy = Math.max(0, Math.round(state.cropRect.y));
        const sw = Math.min(img.naturalWidth - sx, Math.round(state.cropRect.w));
        const sh = Math.min(img.naturalHeight - sy, Math.round(state.cropRect.h));
        if (sw > 4 && sh > 4) {
          outCanvas = document.createElement('canvas');
          outCanvas.width = sw;
          outCanvas.height = sh;
          outCanvas.getContext('2d').drawImage(fullCanvas, sx, sy, sw, sh, 0, 0, sw, sh);
        }
      }

      // 优先无损 PNG（公式下标与几何线条边缘锐利）；超大未裁剪图超过 4MB 自动回退高质量 JPEG
      outCanvas.toBlob(
        (pngBlob) => {
          if (!pngBlob) return reject(new Error('图片编码失败'));
          if (!hasCrop && pngBlob.size > 4 * 1024 * 1024) {
            outCanvas.toBlob(
              (jpgBlob) => {
                if (!jpgBlob) return resolve(pngBlob);
                resolve(jpgBlob);
              },
              'image/jpeg',
              0.92
            );
          } else {
            resolve(pngBlob);
          }
        },
        'image/png'
      );
    });
  }

  async function submitCurrent() {
    if (!state.img) return;
    try {
      const blob = await exportBlob();
      const ext = blob.type === 'image/jpeg' ? 'jpg' : 'png';
      closeModal({ syncBack: false });
      await onSubmitBlob(blob, `screen_crop_${Date.now()}.${ext}`);
    } catch (err) {
      showToast(`图片导出失败：${err.message}`, 'error');
    }
  }

  async function grabFrameFromActiveStream() {
    if (!isShareActive()) {
      await startScreenCapture();
      return;
    }
    const video = state.captureVideo;
    if (!video) {
      showToast('屏幕流未就绪，请重新授权', 'error');
      return;
    }
    if (video.readyState < 2 || !video.videoWidth) {
      await new Promise((res) => {
        const done = () => res();
        video.addEventListener('loadeddata', done, { once: true });
        setTimeout(done, 1200);
      });
    }
    const vw = video.videoWidth;
    const vh = video.videoHeight;
    if (!vw || !vh) {
      showToast('未能获取屏幕画面，请重试', 'error');
      return;
    }

    const tmp = document.createElement('canvas');
    tmp.width = vw;
    tmp.height = vh;
    tmp.getContext('2d').drawImage(video, 0, 0, vw, vh);

    const blob = await new Promise((res) => tmp.toBlob(res, 'image/png'));
    if (!blob) {
      showToast('抓帧失败，请重试', 'error');
      return;
    }
    const file = new File([blob], `screen_capture_${Date.now()}.png`, { type: 'image/png' });
    const url = URL.createObjectURL(blob);
    const img = new Image();
    img.onload = () => {
      URL.revokeObjectURL(url);
      openWithImage(img, file, { cropRect: null, maskRects: [] });
      showToast(`已抓取高清画面（${vw} × ${vh}），滚轮放大后框选题目即可`, 'success');
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      showToast('画面解码失败，请重试', 'error');
    };
    img.src = url;
  }

  async function startScreenCapture() {
    if (!navigator.mediaDevices || typeof navigator.mediaDevices.getDisplayMedia !== 'function') {
      showToast('当前浏览器不支持网页屏幕截图，请用 Win+Shift+S / Cmd+Shift+4 截图后 Ctrl+V 粘贴', 'error');
      return;
    }
    try {
      if (isShareActive()) {
        await grabFrameFromActiveStream();
        return;
      }
      const stream = await navigator.mediaDevices.getDisplayMedia({
        video: {
          cursor: 'never',
          width: { ideal: 3840 },
          height: { ideal: 2160 },
        },
        audio: false,
      });
      state.captureStream = stream;
      const track = stream.getVideoTracks()[0];
      if (track) {
        track.addEventListener('ended', () => {
          stopScreenCapture({ silent: true, useLastFrame: true });
        });
      }

      const video = document.createElement('video');
      video.srcObject = stream;
      video.muted = true;
      video.playsInline = true;
      state.captureVideo = video;
      await video.play();
      // 给浏览器首帧渲染一点缓冲时间
      await new Promise((res) => setTimeout(res, 180));
      startLastFrameCache();
      syncShareUi();
      await grabFrameFromActiveStream();
    } catch (err) {
      if (err && (err.name === 'NotAllowedError' || err.name === 'AbortError')) {
        showToast('已取消屏幕共享授权');
      } else {
        showToast(`屏幕截图失败：${err.message || err}`, 'error');
      }
      syncShareUi();
    }
  }

  function triggerDelayedGrab(seconds = 3) {
    if (!isShareActive()) {
      startScreenCapture();
      return;
    }
    clearCountdown();
    state.countdownLeft = seconds;
    if (els.btnDelayedFrame) {
      els.btnDelayedFrame.disabled = true;
      els.btnDelayedFrame.textContent = `⏱ ${state.countdownLeft}s 后抓帧`;
    }
    showToast(`请立刻切到 PDF/Word 窗口，${seconds} 秒后自动抓帧`);
    state.countdownTimer = setInterval(async () => {
      state.countdownLeft -= 1;
      if (state.countdownLeft > 0) {
        if (els.btnDelayedFrame) {
          els.btnDelayedFrame.textContent = `⏱ ${state.countdownLeft}s 后抓帧`;
        }
      } else {
        clearCountdown();
        await grabFrameFromActiveStream();
      }
    }, 1000);
  }

  // ---------- 事件绑定 ----------
  if (canvas) {
    canvas.addEventListener('contextmenu', (e) => e.preventDefault());

    canvas.addEventListener('pointerdown', (e) => {
      if (!state.open || !state.img) return;
      const rect = canvas.getBoundingClientRect();
      const mx = e.clientX - rect.left;
      const my = e.clientY - rect.top;

      if (e.button === 2 || e.button === 1 || (e.button === 0 && state.spaceDown)) {
        state.dragMode = 'pan';
        state.dragStartScreen = { x: e.clientX, y: e.clientY };
        state.dragStartPan = { x: state.panX, y: state.panY };
        canvas.style.cursor = 'grabbing';
      } else if (e.button === 0) {
        const pt = screenToImage(mx, my);
        state.dragMode = state.tool;
        state.dragStartImg = pt;
        state.dragCurImg = pt;
      } else {
        return;
      }
      try {
        canvas.setPointerCapture(e.pointerId);
      } catch {
        // ignore
      }
    });

    canvas.addEventListener('pointermove', (e) => {
      if (!state.open || !state.dragMode) return;
      if (state.dragMode === 'pan') {
        state.panX = state.dragStartPan.x + (e.clientX - state.dragStartScreen.x);
        state.panY = state.dragStartPan.y + (e.clientY - state.dragStartScreen.y);
        render();
        return;
      }
      const rect = canvas.getBoundingClientRect();
      state.dragCurImg = screenToImage(e.clientX - rect.left, e.clientY - rect.top);
      render();
    });

    const endDrag = (e) => {
      if (!state.dragMode) return;
      const mode = state.dragMode;
      state.dragMode = null;
      canvas.style.cursor = state.spaceDown ? 'grab' : 'crosshair';
      try {
        canvas.releasePointerCapture(e.pointerId);
      } catch {
        // ignore
      }
      if ((mode === 'crop' || mode === 'mask') && state.dragStartImg && state.dragCurImg) {
        const r = normalizeRect(state.dragStartImg, state.dragCurImg);
        if (r.w > 10 && r.h > 10) {
          if (mode === 'mask') {
            state.maskRects.push(r);
          } else {
            state.cropRect = r;
          }
        }
        state.dragStartImg = null;
        state.dragCurImg = null;
        updateMetaUi();
        render();
      }
    };
    canvas.addEventListener('pointerup', endDrag);
    canvas.addEventListener('pointercancel', endDrag);

    canvas.addEventListener(
      'wheel',
      (e) => {
        if (!state.open || !state.img) return;
        e.preventDefault();
        const rect = canvas.getBoundingClientRect();
        const mx = e.clientX - rect.left;
        const my = e.clientY - rect.top;
        const factor = e.deltaY > 0 ? 0.88 : 1.14;
        setZoomAt(state.zoom * factor, mx, my);
      },
      { passive: false }
    );
  }

  window.addEventListener('resize', () => {
    if (!state.open) return;
    resizeCanvas();
    render();
  });

  window.addEventListener('keydown', (e) => {
    if (!state.open) return;
    if (e.code === 'Space' && !e.repeat) {
      e.preventDefault();
      state.spaceDown = true;
      if (canvas && !state.dragMode) canvas.style.cursor = 'grab';
    } else if (e.key === 'Escape') {
      closeModal({ syncBack: true });
    } else if (e.key === 'Enter' && !e.shiftKey && !e.ctrlKey && !e.metaKey) {
      const tag = (e.target && e.target.tagName) || '';
      if (tag !== 'BUTTON' && tag !== 'TEXTAREA' && tag !== 'INPUT') {
        e.preventDefault();
        submitCurrent();
      }
    }
  });
  window.addEventListener('keyup', (e) => {
    if (e.code === 'Space') {
      state.spaceDown = false;
      if (canvas && !state.dragMode) canvas.style.cursor = 'crosshair';
    }
  });

  if (els.toolBtns) {
    els.toolBtns.forEach((b) => {
      b.addEventListener('click', () => setTool(b.dataset.fsTool));
    });
  }
  if (els.btnZoomIn) els.btnZoomIn.addEventListener('click', () => setZoomAt(state.zoom * 1.25));
  if (els.btnZoomOut) els.btnZoomOut.addEventListener('click', () => setZoomAt(state.zoom * 0.8));
  if (els.btnZoomFit) els.btnZoomFit.addEventListener('click', () => fitToViewport());
  if (els.btnZoom100) els.btnZoom100.addEventListener('click', () => setZoomAt(1));
  if (els.btnUndoMask) {
    els.btnUndoMask.addEventListener('click', () => {
      state.maskRects.pop();
      updateMetaUi();
      render();
    });
  }
  if (els.btnReset) {
    els.btnReset.addEventListener('click', () => {
      state.cropRect = null;
      state.maskRects = [];
      fitToViewport();
    });
  }
  if (els.btnClose) els.btnClose.addEventListener('click', () => closeModal({ syncBack: true }));
  if (els.btnSubmit) els.btnSubmit.addEventListener('click', () => submitCurrent());
  if (els.btnRefreshFrame) els.btnRefreshFrame.addEventListener('click', () => grabFrameFromActiveStream());
  if (els.btnDelayedFrame) els.btnDelayedFrame.addEventListener('click', () => triggerDelayedGrab(3));
  if (els.btnStopShare) els.btnStopShare.addEventListener('click', () => stopScreenCapture());

  window.addEventListener('beforeunload', () => stopScreenCapture({ silent: true, useLastFrame: false }));

  return {
    openWithImage,
    closeModal,
    startScreenCapture,
    grabFrameFromActiveStream,
    captureAndStopShare,
    triggerDelayedGrab,
    stopScreenCapture,
    isShareActive,
    isOpen: () => state.open,
  };
}
