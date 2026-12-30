/**
 * StarPlus 1.0 学生端主逻辑（原生 ESM）
 * - 多账号/访客切换（X-User-Id / Bearer Token），支持微信 web-view URL 参数透传
 * - 拍照/选图/拖放/粘贴 + 轻量 Canvas 框选裁剪与涂抹遮挡
 * - POST /api/v2/assets -> POST /api/v2/solve/stream & /api/v2/solve/text/stream
 * - 独立 DOM 节点树增量渲染（严禁整区重绘，严禁 solve_done 覆盖 step-explain）
 * - 一题多解版本切换、整题追问、错题本与今日复习、2x 海报导出、整题纠错工单
 */

import { streamPostSse } from './sse.js';
import { renderIntoElement, renderStemHtml, escapeHtml, groupStepsBySubQuestion } from './render.js?v=20261221i';
import { StepExplainController } from './step_explain.js?v=20261221d';
import { exportSolutionPoster } from './poster.js?v=20261221i';
import { initAtlasAndQbank } from './atlas.js?v=20261223a';
import { createFullscreenCropper } from './fs_cropper.js?v=20261222aa';

const SUBJECT_MAP = {
  math: '数学',
  physics: '物理',
  chemistry: '化学',
  chinese: '语文',
  english: '英语',
  biology: '生物',
  history: '历史',
  geography: '地理',
  politics: '道法/政治',
  science: '科学',
};

const GRADE_MAP = {
  primary: '小学',
  junior_high: '初中',
  high_school: '高中',
};

const QUESTION_TYPE_MAP = {
  choice: '选择题',
  multiple_choice: '多选题',
  fill: '填空题',
  fill_blank: '填空题',
  equation: '方程题',
  proof: '证明题',
  calculation: '计算题',
  application: '应用题',
  solution: '解答题',
  short_answer: '简答题',
  essay: '论述/作文题',
  reading: '阅读理解',
  experiment: '实验题',
  judge: '判断题',
  true_false: '判断题',
  comprehensive: '综合题',
  general: '解答题',
};

function formatQuestionType(qtype) {
  if (!qtype) return '';
  const key = String(qtype).trim().toLowerCase();
  return QUESTION_TYPE_MAP[key] || qtype;
}

const VERIFY_LABELS = {
  verified_pass: '✓ 独立验算通过',
  verified_conflict: '⚠️ 验算发现冲突，请复核',
  unsupported: 'ℹ 未自动验算（题型暂不支持）',
  timeout: '⏱ 验算超时，请人工复核',
};

function makeUuid() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `req_${Date.now()}_${Math.random().toString(16).slice(2, 10)}`;
}

// ---------- 全局状态 ----------
const state = {
  user: loadInitialUser(),
  selectedFile: null,
  cropTool: 'crop',
  cropImage: null,
  cropRect: null,
  maskRects: [],

  activeAbort: null,
  isStreaming: false,

  // 当前解法版本快照列表（支持一题多解切换）
  versions: [],
  activeVersionIdx: -1,
  // 正在接收流的版本对象
  currentRun: null,

  mistakesTab: 'all',
};

function loadInitialUser() {
  const params = new URLSearchParams(window.location.search);
  const qUser = params.get('user_id');
  const qToken = params.get('token');
  if (qUser) {
    const u = { userId: qUser.trim(), token: (qToken || '').trim() };
    localStorage.setItem('sp_user_auth', JSON.stringify(u));
    return u;
  }
  try {
    const saved = JSON.parse(localStorage.getItem('sp_user_auth') || 'null');
    if (saved && saved.userId) return saved;
  } catch {
    // ignore
  }
  return { userId: 'student_a', token: '' };
}

function getAuthHeaders() {
  const headers = {};
  if (state.user.userId) {
    headers['X-User-Id'] = state.user.userId;
  }
  if (state.user.token) {
    headers['Authorization'] = `Bearer ${state.user.token}`;
  }
  return headers;
}

function createEmptyRun() {
  return {
    solveId: null,
    parentSolveId: null,
    revision: 1,
    assetId: null,
    label: '解法 1',
    perception: null,
    stemMd: '',
    diagrams: [],
    examPoints: [],
    examPointsVersion: '',
    ideaMd: '',
    steps: new Map(), // stepId -> { index, stepId, text, frozen }
    stepOrder: [],
    answerMd: '',
    verifyStatus: null,
    verifySummary: '',
    pitfalls: [],
    relatedQuestions: [],
    followups: [],
    status: 'pending',
  };
}

// ---------- DOM 引用 ----------
const $ = (id) => document.getElementById(id);

const els = {
  btnUserSwitch: $('btnUserSwitch'),
  userDot: $('userDot'),
  userLabel: $('userLabel'),
  btnOpenMistakes: $('btnOpenMistakes'),
  solveMode: $('solveMode'),
  uploadZone: $('uploadZone'),
  btnPickCamera: $('btnPickCamera'),
  btnPickFile: $('btnPickFile'),
  btnScreenCapture: $('btnScreenCapture'),
  btnDirectText: $('btnDirectText'),
  fileInputCamera: $('fileInputCamera'),
  fileInputGallery: $('fileInputGallery'),
  optionsBadge: $('optionsBadge'),
  screenShareBar: $('screenShareBar'),
  btnBarGrabFrame: $('btnBarGrabFrame'),
  btnBarDelayedGrab: $('btnBarDelayedGrab'),
  btnBarStopShare: $('btnBarStopShare'),

  cropperPanel: $('cropperPanel'),
  cropCanvas: $('cropCanvas'),
  cropHint: $('cropHint'),
  btnOpenFsCrop: $('btnOpenFsCrop'),
  btnCropReset: $('btnCropReset'),
  btnCancelCrop: $('btnCancelCrop'),
  btnSubmitRaw: $('btnSubmitRaw'),
  btnSubmitCropped: $('btnSubmitCropped'),

  directTextPanel: $('directTextPanel'),
  directTextInput: $('directTextInput'),
  btnCancelDirectText: $('btnCancelDirectText'),
  btnSubmitDirectText: $('btnSubmitDirectText'),

  statusBar: $('statusBar'),
  statusSpinner: $('statusSpinner'),
  statusText: $('statusText'),
  btnCancelSolve: $('btnCancelSolve'),
  versionTabsBar: $('versionTabsBar'),
  solutionRoot: $('solutionRoot'),

  perceptionTags: $('perceptionTags'),
  stemDisplay: $('stemDisplay'),
  btnToggleStemEdit: $('btnToggleStemEdit'),
  stemEditorWrap: $('stemEditorWrap'),
  stemTextarea: $('stemTextarea'),
  btnCancelStemEdit: $('btnCancelStemEdit'),
  btnSubmitStemEdit: $('btnSubmitStemEdit'),
  diagramsGrid: $('diagramsGrid'),
  confirmBanner: $('confirmBanner'),

  examPointsCard: $('exam-points-card'),
  examPointsVersion: $('examPointsVersion'),
  examPointsBody: $('examPointsBody'),

  ideaSection: $('idea-section'),
  ideaBody: $('ideaBody'),

  stepsContainer: $('steps-container'),
  stepsList: $('stepsList'),

  answerSection: $('answer-section'),
  verifyBadge: $('verifyBadge'),
  answerBody: $('answerBody'),

  pitfallsSection: $('pitfalls-section'),
  pitfallsList: $('pitfallsList'),

  followupSection: $('followup-section'),
  followupHistory: $('followupHistory'),

  relatedSection: $('related-questions'),
  relatedList: $('relatedList'),
  solutionLayout: $('solutionLayout'),

  practiceModal: $('practiceModal'),
  practiceModalTitle: $('practiceModalTitle'),
  practiceModalMeta: $('practiceModalMeta'),
  practiceStemBox: $('practiceStemBox'),
  practiceDraftInput: $('practiceDraftInput'),
  btnPracticeAiSolve: $('btnPracticeAiSolve'),

  bottomActionBar: $('bottomActionBar'),
  btnNextQuestion: $('btnNextQuestion'),
  btnRetryMethod: $('btnRetryMethod'),
  btnOpenFollowup: $('btnOpenFollowup'),
  btnSaveMistake: $('btnSaveMistake'),
  chkPosterDiagrams: $('chkPosterDiagrams'),
  btnExportPoster: $('btnExportPoster'),
  btnOpenTicket: $('btnOpenTicket'),

  posterStage: $('posterStage'),

  userModal: $('userModal'),
  presetUserSelect: $('presetUserSelect'),
  customUserId: $('customUserId'),
  customBearerToken: $('customBearerToken'),
  btnSaveUser: $('btnSaveUser'),

  followupModal: $('followupModal'),
  followupInput: $('followupInput'),
  btnSubmitFollowup: $('btnSubmitFollowup'),

  ticketModal: $('ticketModal'),
  ticketCategory: $('ticketCategory'),
  ticketDetail: $('ticketDetail'),
  btnSubmitTicket: $('btnSubmitTicket'),

  mistakesDrawer: $('mistakesDrawer'),
  tabMistakesAll: $('tabMistakesAll'),
  tabMistakesToday: $('tabMistakesToday'),
  btnRefreshMistakes: $('btnRefreshMistakes'),
  mistakesList: $('mistakesList'),

  toastContainer: $('toastContainer'),
};

// ---------- Toast ----------
function showToast(message, type = 'info') {
  const div = document.createElement('div');
  div.className = `toast ${type}`;
  div.textContent = message;
  els.toastContainer.appendChild(div);
  setTimeout(() => {
    div.remove();
  }, 3600);
}

// ---------- 状态条与顶部「拍照解题」导航呼吸点 ----------
function syncNavSolveBadge(mode = 'idle', tooltip = '') {
  const badge = $('navSolveBadge');
  if (!badge) return;
  const navBtn = badge.closest('.nav-view-btn');
  badge.classList.remove('hidden', 'is-busy', 'is-done', 'is-warn');
  if (mode === 'busy') {
    badge.classList.add('is-busy');
  } else if (mode === 'done') {
    badge.classList.add('is-done');
  } else if (mode === 'warn') {
    badge.classList.add('is-warn');
  } else {
    badge.classList.add('hidden');
  }
  if (navBtn) {
    if (tooltip) navBtn.title = tooltip;
    else navBtn.removeAttribute('title');
  }
}

function setStatus(text, { tone = 'info', loading = false, canCancel = false } = {}) {
  els.statusBar.classList.remove('hidden', 'warning', 'error', 'success');
  if (tone !== 'info') els.statusBar.classList.add(tone);
  els.statusBar.classList.toggle('is-streaming', Boolean(loading));
  els.statusSpinner.classList.toggle('hidden', !loading);
  els.statusText.textContent = text;
  els.btnCancelSolve.classList.toggle('hidden', !canCancel);

  const inOtherView = Boolean($('solveWorkspace')?.classList.contains('hidden'));
  if (loading) {
    syncNavSolveBadge('busy', '后台正在解题中，点击查看进度');
  } else if (inOtherView && tone === 'success') {
    syncNavSolveBadge('done', '后台解题已完成，点击查看解答');
  } else if (inOtherView && (tone === 'warning' || tone === 'error')) {
    syncNavSolveBadge('warn', '后台解题有状态更新，点击查看');
  } else {
    syncNavSolveBadge('idle');
  }
}

function hideStatus() {
  els.statusBar.classList.remove('is-streaming');
  els.statusBar.classList.add('hidden');
  syncNavSolveBadge('idle');
}

// ---------- 单步子流控制器 ----------
const stepExplainCtrl = new StepExplainController({
  getAuthHeaders,
  getOwnerKey: () => state.user.userId || 'guest',
  onToast: showToast,
});

// ---------- 初始化用户信息与模型配置 ----------
function renderUserBadge() {
  const uid = state.user.userId || 'guest';
  els.userLabel.textContent = uid;
  els.userDot.classList.toggle('guest', uid === 'guest');
  if (typeof document !== 'undefined') {
    document.cookie = `sp_guest_id=${encodeURIComponent(uid)}; path=/; SameSite=Lax`;
  }
}

async function fetchOptions() {
  try {
    const resp = await fetch('/api/options', { headers: getAuthHeaders() });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    const models = data?.models || data || {};
    const parts = ['vision', 'coach', 'diagram', 'embedding']
      .map((k) => {
        const val = models[k];
        const name = typeof val === 'string' ? val : (val?.model_name || val?.model || '');
        return name ? `${k}:${name}` : null;
      })
      .filter(Boolean);
    if (els.optionsBadge) {
      els.optionsBadge.textContent = '';
    }
  } catch {
    if (els.optionsBadge) {
      els.optionsBadge.textContent = '';
    }
  }
}

// ---------- 裁剪与遮挡 Canvas 工具 ----------
let isPointerDown = false;
let pointerStart = null;
let pointerCurrent = null;

function openCropperForFile(file) {
  if (!file || !file.type.startsWith('image/')) {
    showToast('请选择有效的图片文件', 'error');
    return;
  }
  state.selectedFile = file;
  state.cropRect = null;
  state.maskRects = [];
  els.directTextPanel.classList.add('hidden');
  els.cropperPanel.classList.remove('hidden');

  const url = URL.createObjectURL(file);
  const img = new Image();
  img.onload = () => {
    URL.revokeObjectURL(url);
    state.cropImage = img;
    const maxW = 860;
    const scale = Math.min(1, maxW / img.naturalWidth);
    els.cropCanvas.width = Math.round(img.naturalWidth * scale);
    els.cropCanvas.height = Math.round(img.naturalHeight * scale);
    // 手机触屏默认预置居中高亮选框，拍完照即可微调四角或直接点「开始解题」
    if (window.innerWidth <= 768) {
      const cw = els.cropCanvas.width;
      const ch = els.cropCanvas.height;
      state.cropRect = {
        x: Math.round(cw * 0.06),
        y: Math.round(ch * 0.16),
        w: Math.round(cw * 0.88),
        h: Math.round(ch * 0.62),
      };
    }
    redrawCropCanvas();
  };
  img.onerror = () => {
    URL.revokeObjectURL(url);
    showToast('图片读取失败，请重新选择', 'error');
  };
  img.src = url;
}

function redrawCropCanvas() {
  const canvas = els.cropCanvas;
  const ctx = canvas.getContext('2d');
  if (!ctx || !state.cropImage) return;

  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(state.cropImage, 0, 0, canvas.width, canvas.height);

  // 已绘制的白色遮挡条（盖住姓名学号）
  ctx.fillStyle = '#ffffff';
  for (const r of state.maskRects) {
    ctx.fillRect(r.x, r.y, r.w, r.h);
  }

  // 当前拖拽中的预览框
  if (isPointerDown && cropDragMode === 'new' && pointerStart && pointerCurrent) {
    const r = normalizeRect(pointerStart, pointerCurrent);
    if (state.cropTool === 'mask') {
      ctx.fillStyle = 'rgba(255,255,255,0.85)';
      ctx.fillRect(r.x, r.y, r.w, r.h);
      ctx.strokeStyle = '#64748b';
      ctx.strokeRect(r.x, r.y, r.w, r.h);
    } else {
      drawCropOverlay(ctx, canvas.width, canvas.height, r);
    }
  } else if (state.cropRect) {
    drawCropOverlay(ctx, canvas.width, canvas.height, state.cropRect);
  }
}

function drawCropOverlay(ctx, w, h, rect) {
  ctx.save();
  ctx.fillStyle = 'rgba(15, 23, 42, 0.48)';
  ctx.fillRect(0, 0, w, rect.y);
  ctx.fillRect(0, rect.y + rect.h, w, h - (rect.y + rect.h));
  ctx.fillRect(0, rect.y, rect.x, rect.h);
  ctx.fillRect(rect.x + rect.w, rect.y, w - (rect.x + rect.w), rect.h);

  // 三分参考虚线
  ctx.strokeStyle = 'rgba(255, 255, 255, 0.25)';
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(rect.x + rect.w / 3, rect.y);
  ctx.lineTo(rect.x + rect.w / 3, rect.y + rect.h);
  ctx.moveTo(rect.x + (rect.w * 2) / 3, rect.y);
  ctx.lineTo(rect.x + (rect.w * 2) / 3, rect.y + rect.h);
  ctx.moveTo(rect.x, rect.y + rect.h / 3);
  ctx.lineTo(rect.x + rect.w, rect.y + rect.h / 3);
  ctx.moveTo(rect.x, rect.y + (rect.h * 2) / 3);
  ctx.lineTo(rect.x + rect.w, rect.y + (rect.h * 2) / 3);
  ctx.stroke();

  // 选框边框
  ctx.strokeStyle = '#38bdf8';
  ctx.lineWidth = Math.max(2, Math.round(w / 320));
  ctx.strokeRect(rect.x, rect.y, rect.w, rect.h);

  // 醒目四角 L 形大把手（触屏拖拽直观易抓）
  const arm = Math.max(16, Math.min(28, Math.round(Math.min(rect.w, rect.h) * 0.25)));
  const thick = Math.max(4, Math.round(w / 140));
  ctx.strokeStyle = '#ffffff';
  ctx.lineWidth = thick + 2;
  ctx.lineCap = 'square';
  const corners = [
    [rect.x, rect.y, 1, 1],
    [rect.x + rect.w, rect.y, -1, 1],
    [rect.x, rect.y + rect.h, 1, -1],
    [rect.x + rect.w, rect.y + rect.h, -1, -1],
  ];
  for (const [cx, cy, dx, dy] of corners) {
    ctx.beginPath();
    ctx.moveTo(cx + dx * arm, cy);
    ctx.lineTo(cx, cy);
    ctx.lineTo(cx, cy + dy * arm);
    ctx.stroke();
  }
  ctx.strokeStyle = '#38bdf8';
  ctx.lineWidth = thick;
  for (const [cx, cy, dx, dy] of corners) {
    ctx.beginPath();
    ctx.moveTo(cx + dx * arm, cy);
    ctx.lineTo(cx, cy);
    ctx.lineTo(cx, cy + dy * arm);
    ctx.stroke();
  }
  ctx.restore();
}

let cropDragMode = 'new'; // 'new' | 'move' | 'nw' | 'ne' | 'sw' | 'se'
let cropDragOrigRect = null;

function hitTestCropHandle(pt) {
  const r = state.cropRect;
  if (!r || state.cropTool === 'mask') return 'new';
  const domRect = els.cropCanvas.getBoundingClientRect();
  const pxPerCss = domRect.width > 0 ? els.cropCanvas.width / domRect.width : 1;
  // 28 CSS px 半径 = 56x56px 触控大热区
  const hitR = Math.max(24, 28 * pxPerCss);
  const corners = [
    ['nw', r.x, r.y],
    ['ne', r.x + r.w, r.y],
    ['sw', r.x, r.y + r.h],
    ['se', r.x + r.w, r.y + r.h],
  ];
  let bestMode = null;
  let bestDist = Infinity;
  for (const [mode, cx, cy] of corners) {
    const d = Math.hypot(pt.x - cx, pt.y - cy);
    if (d <= hitR && d < bestDist) {
      bestDist = d;
      bestMode = mode;
    }
  }
  if (bestMode) return bestMode;
  if (pt.x >= r.x && pt.x <= r.x + r.w && pt.y >= r.y && pt.y <= r.y + r.h) {
    return 'move';
  }
  return 'new';
}

function rotateCropImage90() {
  if (!state.cropImage) return;
  const src = state.cropImage;
  const off = document.createElement('canvas');
  off.width = src.naturalHeight;
  off.height = src.naturalWidth;
  const oCtx = off.getContext('2d');
  oCtx.translate(off.width / 2, off.height / 2);
  oCtx.rotate(Math.PI / 2);
  oCtx.drawImage(src, -src.naturalWidth / 2, -src.naturalHeight / 2);
  const rotated = new Image();
  rotated.onload = () => {
    state.cropImage = rotated;
    state.maskRects = [];
    const maxW = 860;
    const scale = Math.min(1, maxW / rotated.naturalWidth);
    els.cropCanvas.width = Math.round(rotated.naturalWidth * scale);
    els.cropCanvas.height = Math.round(rotated.naturalHeight * scale);
    if (window.innerWidth <= 768) {
      const cw = els.cropCanvas.width;
      const ch = els.cropCanvas.height;
      state.cropRect = {
        x: Math.round(cw * 0.06),
        y: Math.round(ch * 0.16),
        w: Math.round(cw * 0.88),
        h: Math.round(ch * 0.62),
      };
    } else {
      state.cropRect = null;
    }
    redrawCropCanvas();
  };
  rotated.src = off.toDataURL('image/jpeg', 0.94);
}

function normalizeRect(a, b) {
  const x = Math.min(a.x, b.x);
  const y = Math.min(a.y, b.y);
  const w = Math.abs(a.x - b.x);
  const h = Math.abs(a.y - b.y);
  return { x, y, w, h };
}

function getCanvasPoint(evt) {
  const rect = els.cropCanvas.getBoundingClientRect();
  const scaleX = els.cropCanvas.width / rect.width;
  const scaleY = els.cropCanvas.height / rect.height;
  return {
    x: Math.max(0, Math.min(els.cropCanvas.width, (evt.clientX - rect.left) * scaleX)),
    y: Math.max(0, Math.min(els.cropCanvas.height, (evt.clientY - rect.top) * scaleY)),
  };
}

function exportProcessedBlob() {
  return new Promise((resolve, reject) => {
    if (!state.cropImage) return reject(new Error('未加载图片'));
    const img = state.cropImage;
    const scaleX = img.naturalWidth / els.cropCanvas.width;
    const scaleY = img.naturalHeight / els.cropCanvas.height;

    const fullCanvas = document.createElement('canvas');
    fullCanvas.width = img.naturalWidth;
    fullCanvas.height = img.naturalHeight;
    const fCtx = fullCanvas.getContext('2d');
    fCtx.drawImage(img, 0, 0);

    // 写入白色遮挡区域
    fCtx.fillStyle = '#ffffff';
    for (const r of state.maskRects) {
      fCtx.fillRect(r.x * scaleX, r.y * scaleY, r.w * scaleX, r.h * scaleY);
    }

    let outCanvas = fullCanvas;
    if (state.cropRect && state.cropRect.w > 10 && state.cropRect.h > 10) {
      const sx = Math.round(state.cropRect.x * scaleX);
      const sy = Math.round(state.cropRect.y * scaleY);
      const sw = Math.round(state.cropRect.w * scaleX);
      const sh = Math.round(state.cropRect.h * scaleY);
      outCanvas = document.createElement('canvas');
      outCanvas.width = sw;
      outCanvas.height = sh;
      outCanvas.getContext('2d').drawImage(fullCanvas, sx, sy, sw, sh, 0, 0, sw, sh);
    }

    outCanvas.toBlob(
      (blob) => {
        if (!blob) return reject(new Error('图片编码失败'));
        resolve(blob);
      },
      'image/jpeg',
      0.92
    );
  });
}

// ---------- 上传资产与启动主解题流 ----------
async function uploadAssetAndSolve(fileOrBlob, filename = 'question.jpg') {
  cancelActiveStream(false);
  stepExplainCtrl.abortAllAndClear();

  setStatus('正在上传并安全预处理图片（去 EXIF / 校验）...', { loading: true });

  const form = new FormData();
  form.append('file', fileOrBlob, filename);

  let assetId;
  try {
    const resp = await fetch('/api/v2/assets', {
      method: 'POST',
      headers: getAuthHeaders(),
      body: form,
    });
    if (!resp.ok) {
      const errText = await resp.text().catch(() => '');
      throw new Error(errText || `上传失败 (HTTP ${resp.status})`);
    }
    const data = await resp.json();
    assetId = data.asset_id || data.id;
    if (!assetId) throw new Error('服务端未返回 asset_id');
  } catch (err) {
    setStatus(`图片上传失败：${err.message}`, { tone: 'error' });
    showToast(`上传失败：${err.message}`, 'error');
    return;
  }

  els.cropperPanel.classList.add('hidden');
  state.versions = [];
  state.activeVersionIdx = -1;

  const run = createEmptyRun();
  run.assetId = assetId;
  run.label = '解法 1';
  state.versions.push(run);
  state.activeVersionIdx = 0;
  state.currentRun = run;

  prepareSolutionDomForRun(run);
  renderVersionTabs();

  const requestId = `solve_${makeUuid()}`;
  const mode = els.solveMode.value || 'concurrent';
  await consumeSolveStream('/api/v2/solve/stream', {
    asset_id: assetId,
    request_id: requestId,
    mode,
  }, run);
}

/**
 * 发起纯文本/修订重解/一题多解/整题追问
 */
async function startTextSolve({ stemMd, parentSolveId = null, sourceRevision = 1, action = 'text_re_solve', followupQuestion = '' }) {
  cancelActiveStream(false);

  let run;
  if (action === 'retry_method') {
    const prev = getActiveRun();
    run = createEmptyRun();
    run.parentSolveId = prev?.solveId || parentSolveId;
    run.assetId = prev?.assetId || null;
    run.perception = prev?.perception ? { ...prev.perception } : null;
    run.stemMd = prev?.stemMd || stemMd;
    run.diagrams = prev?.diagrams ? [...prev.diagrams] : [];
    run.examPoints = prev?.examPoints ? [...prev.examPoints] : [];
    run.examPointsVersion = prev?.examPointsVersion || '';
    run.label = `解法 ${state.versions.length + 1}`;
    state.versions.push(run);
    state.activeVersionIdx = state.versions.length - 1;
    state.currentRun = run;
    stepExplainCtrl.abortAllAndClear();
    prepareSolutionDomForRun(run);
    renderVersionTabs();
  } else if (action === 'followup') {
    // 整题追问保留当前主解答，在追问记录区流式追加回复
    const activeRun = getActiveRun();
    if (!activeRun) return;
    await runFollowupStream(activeRun, followupQuestion);
    return;
  } else {
    // 新题干或修订题干重解：取消旧子流并清空旧结果
    stepExplainCtrl.abortAllAndClear();
    state.versions = [];
    run = createEmptyRun();
    run.parentSolveId = parentSolveId;
    run.stemMd = stemMd;
    run.label = '解法 1';
    state.versions.push(run);
    state.activeVersionIdx = 0;
    state.currentRun = run;
    prepareSolutionDomForRun(run);
    renderVersionTabs();
  }

  const body = {
    request_id: `txt_${makeUuid()}`,
    stem_md: stemMd,
    action,
    mode: els.solveMode.value || 'concurrent',
  };
  if (parentSolveId) body.parent_solve_id = parentSolveId;
  if (sourceRevision) body.source_revision = sourceRevision;

  await consumeSolveStream('/api/v2/solve/text/stream', body, run);
}

function reportClientTimingSilently(run) {
  if (!run || !run.solveId || !run._timing || run._timing.reported) return;
  run._timing.reported = true;
  const t = run._timing;
  const payload = {};
  for (const k of [
    'image_process_ms',
    'first_event_ms',
    'stem_received_ms',
    'first_visible_ms',
    'full_answer_ms',
    'stream_end_ms',
  ]) {
    if (typeof t[k] === 'number' && Number.isFinite(t[k]) && t[k] >= 0) {
      payload[k] = Number(t[k].toFixed(1));
    }
  }
  if (Object.keys(payload).length === 0) return;
  fetch(`/api/v2/solves/${encodeURIComponent(run.solveId)}/client-timing`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
    body: JSON.stringify(payload),
    keepalive: true,
  }).catch(() => {});
}

/**
 * 消费主解题 SSE 流（/api/v2/solve/stream 或 /api/v2/solve/text/stream）
 */
async function consumeSolveStream(url, body, run) {
  const abortController = new AbortController();
  state.activeAbort = abortController;
  state.isStreaming = true;
  run._timing = {
    t0: typeof performance !== 'undefined' ? performance.now() : Date.now(),
    image_process_ms: typeof state.lastImageProcessMs === 'number' ? state.lastImageProcessMs : null,
    first_event_ms: null,
    stem_received_ms: null,
    first_visible_ms: null,
    full_answer_ms: null,
    stream_end_ms: null,
    reported: false,
  };
  state.lastImageProcessMs = null;
  els.bottomActionBar.classList.add('hidden');
  setStatus('正在连接解题引擎...', { loading: true, canCancel: true });

  try {
    await streamPostSse({
      url,
      body,
      headers: getAuthHeaders(),
      signal: abortController.signal,
      maxReconnects: 2,
      onReconnect: ({ attempt }) => {
        setStatus(`网络短暂波动，正在断点续传（第 ${attempt} 次重试）...`, {
          tone: 'warning',
          loading: true,
          canCancel: true,
        });
      },
      onEvent: ({ event, data }) => {
        handleMainSseEvent(event, data, run);
      },
    });
  } catch (err) {
    if (err?.name === 'AbortError' || abortController.signal.aborted) {
      setStatus('已取消本轮解题。', { tone: 'warning' });
    } else {
      // 断流时优先尝试回查一次快照
      if (run.solveId) {
        const recovered = await tryRecoverSnapshot(run.solveId, run);
        if (recovered) {
          setStatus('连接中断，已从服务端恢复最新快照。', { tone: 'success' });
          els.bottomActionBar.classList.remove('hidden');
          return;
        }
      }
      setStatus(`解题连接中断：${err.message || '请稍后重试'}`, { tone: 'error' });
      showToast(err.message || '解题流异常', 'error');
    }
  } finally {
    if (state.activeAbort === abortController) {
      state.activeAbort = null;
      state.isStreaming = false;
    }
    els.btnCancelSolve.classList.add('hidden');
    if (run.solveId || run.stemMd) {
      els.bottomActionBar.classList.remove('hidden');
    }
  }
}

/**
 * 严格按独立 DOM 节点分发主 SSE 事件（绝不整区重绘，绝不覆盖 step-explain）
 */
function handleMainSseEvent(event, data, run) {
  const payload = data && typeof data === 'object' ? data : {};
  const isVisible = getActiveRun() === run;
  const nowPerf = typeof performance !== 'undefined' ? performance.now() : Date.now();
  if (run._timing && run._timing.first_event_ms === null) {
    run._timing.first_event_ms = Math.max(0, nowPerf - run._timing.t0);
  }

  switch (event) {
    case 'solve_started': {
      run.solveId = payload.solve_id || run.solveId;
      run.revision = Number(payload.revision || run.revision || 1);
      setStatus('已建档，正在进行视觉感知与双路并发准备...', { loading: true, canCancel: true });
      break;
    }

    case 'perception_done': {
      if (run._timing && run._timing.stem_received_ms === null) {
        run._timing.stem_received_ms = Math.max(0, nowPerf - run._timing.t0);
      }
      run.perception = payload;
      run.stemMd = payload.stem_md || run.stemMd;
      if (Array.isArray(payload.cropped_diagrams) && payload.cropped_diagrams.length > 0) {
        run.diagrams = payload.cropped_diagrams;
      }
      if (isVisible) {
        renderPerceptionPanel(run);
      }
      if (payload.is_question === false) {
        setStatus('未检测到有效试题，请重新上传清晰题目照片。', { tone: 'warning' });
      } else {
        setStatus('题面已识别，正在并发求解与检索标准考点...', { loading: true, canCancel: true });
      }
      break;
    }

    case 'diagram_ready': {
      const list = payload.cropped_diagrams || payload.diagrams || [];
      if (Array.isArray(list) && list.length > 0) {
        run.diagrams = list;
        if (isVisible) renderDiagramsGrid(run.diagrams);
      }
      break;
    }

    case 'needs_confirmation': {
      run.needsConfirmation = payload;
      if (isVisible) renderConfirmBanner(payload);
      setStatus('题面存在模糊或缺失条件，请确认或修订题干后重解。', { tone: 'warning' });
      break;
    }

    case 'exam_points_ready': {
      run.examPoints = Array.isArray(payload.exam_points) ? payload.exam_points : [];
      run.examPointsVersion = payload.source_version || '';
      run.retrievalStatus = payload.retrieval_status || (run.examPoints.length ? 'ok' : 'empty');
      if (isVisible) renderExamPointsCard(run);
      break;
    }

    case 'related_questions': {
      run.relatedQuestions = Array.isArray(payload.items) ? payload.items : [];
      if (isVisible) renderRelatedQuestions(run.relatedQuestions);
      break;
    }

    case 'llm_chunk': {
      handleLlmChunk(payload, run, isVisible);
      break;
    }

    case 'verify_done': {
      run.verifyStatus = payload.verification_status || 'unsupported';
      run.verifySummary = payload.summary || '';
      if (isVisible) renderVerifyBadge(run.verifyStatus, run.verifySummary);
      break;
    }

    case 'llm_reset': {
      const oldRev = Number(payload.old_revision ?? run.revision);
      const newRev = Number(payload.new_revision ?? (run.revision + 1));
      stepExplainCtrl.abortAllAndClear(run.solveId, oldRev);
      run.revision = newRev;
      run.ideaMd = '';
      run.steps.clear();
      run.stepOrder = [];
      run.answerMd = '';
      run.pitfalls = [];
      if (isVisible) {
        clearSolutionBodyNodes();
      }
      setStatus(`验算触发重算（版本 v${newRev}），正在重新生成解答...`, {
        tone: 'warning',
        loading: true,
        canCancel: true,
      });
      break;
    }

    case 'warning': {
      const msg = payload.message || '局部服务降级，不影响主解答';
      showToast(`提示：${msg}`, 'info');
      break;
    }

    case 'solve_done': {
      if (run._timing) {
        const endElapsed = Math.max(0, nowPerf - run._timing.t0);
        if (run._timing.full_answer_ms === null) run._timing.full_answer_ms = endElapsed;
        run._timing.stream_end_ms = endElapsed;
        reportClientTimingSilently(run);
      }
      run.status = payload.status || 'completed';
      if (payload.retrieval_status) {
        run.retrievalStatus = payload.retrieval_status;
        if (isVisible && (!run.examPoints || run.examPoints.length === 0)) {
          renderExamPointsCard(run);
        }
      }
      if (payload.verification_status && !run.verifyStatus) {
        run.verifyStatus = payload.verification_status;
        if (isVisible) renderVerifyBadge(run.verifyStatus, '');
      }
      if (isVisible && run.pitfalls.length > 0) {
        renderPitfallsList(run.pitfalls, { streaming: false });
      }
      // 严禁在此覆盖或重绘已展开的 step-explain 子节点！
      if (run.status === 'completed') {
        setStatus('解答已完成。可随时点击任意步骤进行四级理解反馈，或换种解法。', { tone: 'success' });
      } else if (run.status === 'needs_confirmation') {
        setStatus('等待确认题干条件。', { tone: 'warning' });
      } else if (run.status === 'cancelled') {
        setStatus('本轮解题已取消。', { tone: 'warning' });
      } else {
        setStatus(`解题结束（${payload.error_code || run.status}）`, { tone: 'error' });
      }
      els.bottomActionBar.classList.remove('hidden');
      break;
    }

    default:
      break;
  }
}

/**
 * 增量更新四个解答栏目；steps 内按 step_id 独立挂载 step-card，绝不整区重绘
 */
function handleLlmChunk(payload, run, isVisible) {
  const section = payload.section;
  const delta = payload.delta ?? '';
  const phase = payload.phase || 'delta';
  if (run._timing) {
    const nowPerf = typeof performance !== 'undefined' ? performance.now() : Date.now();
    if (delta && run._timing.first_visible_ms === null) {
      run._timing.first_visible_ms = Math.max(0, nowPerf - run._timing.t0);
    }
    if (section === 'answer' && phase === 'done') {
      run._timing.full_answer_ms = Math.max(0, nowPerf - run._timing.t0);
    }
  }

  if (section === 'idea') {
    run.ideaMd += delta;
    if (isVisible) {
      els.ideaSection.classList.remove('hidden');
      renderIntoElement(els.ideaBody, run.ideaMd, { streaming: phase !== 'done' });
    }
    return;
  }

  if (section === 'steps') {
    const idx = Number.isFinite(Number(payload.index)) ? Number(payload.index) : run.stepOrder.length;
    const stepId = payload.step_id || `s${idx + 1}`;
    let stepObj = run.steps.get(stepId);
    if (!stepObj) {
      stepObj = { index: idx, stepId, text: '', frozen: false };
      run.steps.set(stepId, stepObj);
      run.stepOrder.push(stepId);
    }
    if (delta) {
      stepObj.text += delta;
    }
    if (phase === 'done') {
      stepObj.frozen = true;
    }

    if (isVisible) {
      els.stepsContainer.classList.remove('hidden');
      updateSingleStepDom(run, stepObj);
    }
    return;
  }

  if (section === 'answer') {
    run.answerMd += delta;
    if (isVisible) {
      els.answerSection.classList.remove('hidden');
      renderIntoElement(els.answerBody, run.answerMd, { streaming: phase !== 'done' });
    }
    return;
  }

  if (section === 'pitfalls') {
    const idx = Number.isFinite(Number(payload.index)) ? Number(payload.index) : 0;
    while (run.pitfalls.length <= idx) run.pitfalls.push('');
    run.pitfalls[idx] += delta;
    if (isVisible) {
      renderPitfallsList(run.pitfalls, { streaming: phase !== 'done' });
    }
  }
}

/**
 * 确保单条 step-card 已创建（若已存在则原地复用，绝不销毁重建，保护已展开的 step-explain）
 */
function ensureStepCard(stepObj) {
  let card = els.stepsList.querySelector(`.step-card[data-step-id="${CSS.escape(stepObj.stepId)}"]`);
  if (!card) {
    card = document.createElement('article');
    card.className = 'step-card';
    card.dataset.stepId = stepObj.stepId;
    card.innerHTML = `
      <div class="step-header">
        <span class="step-index-badge">步骤 ${stepObj.index + 1}</span>
        <span class="step-status-pill">生成中...</span>
      </div>
      <div class="step-body"></div>
      <div class="step-feedback hidden"></div>
      <div class="step-explain hidden"></div>
    `;
  }
  return card;
}

/**
 * 按小问同步步骤卡片的分组容器布局（仅原地移动 DOM 节点与更新编号，绝不重绘兄弟步骤或 step-explain）
 */
function syncStepsLayoutAndRender(run, targetStepId = null) {
  const orderedSteps = run.stepOrder.map((sid) => run.steps.get(sid)).filter(Boolean);
  const grouped = groupStepsBySubQuestion(orderedSteps);

  if (!grouped.isMulti) {
    // 单问题：移除可能残留的小问导航/分组壳，保持扁平步骤列表
    const nav = els.stepsList.querySelector(':scope > .subq-nav');
    if (nav) nav.remove();
    const itemList = grouped.groups[0]?.items || [];
    for (const item of itemList) {
      const card = ensureStepCard(item.step);
      if (card.parentElement !== els.stepsList) {
        els.stepsList.appendChild(card);
      }
      const badgeEl = card.querySelector('.step-index-badge');
      if (badgeEl) badgeEl.textContent = `步骤 ${item.localIndex + 1}`;
      if (!targetStepId || item.step.stepId === targetStepId) {
        renderSingleStepCardContent(run, card, item.step, item.displayText);
      }
    }
    els.stepsList.querySelectorAll(':scope > .subq-group').forEach((g) => g.remove());
    return;
  }

  // 多小问题：顶部快捷切换栏（>=2 个小问时展示）
  let navEl = els.stepsList.querySelector(':scope > .subq-nav');
  if (grouped.groups.length >= 2) {
    if (!navEl) {
      navEl = document.createElement('div');
      navEl.className = 'subq-nav';
      els.stepsList.prepend(navEl);
    }
    const navKey = grouped.groups.map((g) => `${g.key}:${g.items.length}`).join('|');
    if (navEl.dataset.navKey !== navKey) {
      navEl.dataset.navKey = navKey;
      navEl.innerHTML = grouped.groups
        .map(
          (g) => `
            <button type="button" class="subq-nav-btn" data-target-subq="${escapeHtml(g.key)}">
              <span>${escapeHtml(g.label)}</span>
              <span class="subq-nav-count">${g.items.length}步</span>
            </button>
          `
        )
        .join('');
      navEl.querySelectorAll('.subq-nav-btn').forEach((btn) => {
        btn.addEventListener('click', () => {
          const groupEl = els.stepsList.querySelector(
            `:scope > .subq-group[data-subq-key="${CSS.escape(btn.dataset.targetSubq)}"]`
          );
          if (groupEl) {
            groupEl.classList.remove('collapsed');
            const toggleBtn = groupEl.querySelector('.subq-toggle');
            if (toggleBtn) toggleBtn.textContent = '收起';
            groupEl.scrollIntoView({ behavior: 'smooth', block: 'start' });
          }
        });
      });
    }
  } else if (navEl) {
    navEl.remove();
  }

  // 按小问创建/复用 .subq-group 分组容器
  const activeGroupKeys = new Set();
  for (const group of grouped.groups) {
    activeGroupKeys.add(group.key);
    let groupEl = els.stepsList.querySelector(
      `:scope > .subq-group[data-subq-key="${CSS.escape(group.key)}"]`
    );
    if (!groupEl) {
      groupEl = document.createElement('section');
      groupEl.className = group.isSubLevel ? 'subq-group subq-child' : 'subq-group';
      groupEl.dataset.subqKey = group.key;
      groupEl.innerHTML = `
        <div class="subq-group-header">
          <div class="subq-group-title-wrap">
            <span class="subq-badge">${escapeHtml(group.label)}</span>
            <span class="subq-count"></span>
          </div>
          <button type="button" class="subq-toggle" aria-expanded="true">收起</button>
        </div>
        <div class="subq-steps-list"></div>
      `;
      const toggleBtn = groupEl.querySelector('.subq-toggle');
      toggleBtn.addEventListener('click', () => {
        const collapsed = groupEl.classList.toggle('collapsed');
        toggleBtn.textContent = collapsed ? '展开' : '收起';
        toggleBtn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
      });
      els.stepsList.appendChild(groupEl);
    }

    const countEl = groupEl.querySelector('.subq-count');
    if (countEl) countEl.textContent = `共 ${group.items.length} 步`;
    const bodyListEl = groupEl.querySelector('.subq-steps-list');

    for (const item of group.items) {
      const card = ensureStepCard(item.step);
      if (card.parentElement !== bodyListEl) {
        bodyListEl.appendChild(card);
      }
      const badgeEl = card.querySelector('.step-index-badge');
      if (badgeEl) badgeEl.textContent = `步骤 ${item.localIndex + 1}`;
      // 若之前未剥离前缀而现在刚归入多小问分组，允许刷新一次干净正文（不破坏 step-explain）
      const prevDisplay = card.dataset.renderedDisplay || '';
      const needCleanRefresh = card.dataset.frozen === '1' && prevDisplay !== item.displayText;
      if (!targetStepId || item.step.stepId === targetStepId || needCleanRefresh) {
        renderSingleStepCardContent(run, card, item.step, item.displayText, needCleanRefresh);
      }
    }
  }

  // 清理不再使用的空分组
  els.stepsList.querySelectorAll(':scope > .subq-group').forEach((g) => {
    if (!activeGroupKeys.has(g.dataset.subqKey)) g.remove();
  });
}

function renderSingleStepCardContent(run, card, stepObj, displayText, forceBodyRefresh = false) {
  const bodyEl = card.querySelector('.step-body');
  const pillEl = card.querySelector('.step-status-pill');

  if (card.dataset.frozen !== '1' || forceBodyRefresh) {
    renderIntoElement(bodyEl, displayText, { streaming: !stepObj.frozen });
    card.dataset.renderedDisplay = displayText;
  }

  if (card.dataset.frozen !== '1' && stepObj.frozen) {
    card.dataset.frozen = '1';
    if (pillEl) {
      pillEl.textContent = '已完成';
      pillEl.classList.add('frozen');
    }
    stepExplainCtrl.mountFeedbackBar(card, {
      solveId: run.solveId || 'local',
      revision: run.revision,
      stepId: stepObj.stepId,
      getStepBody: () => stepObj.text,
    });
  }
}

/**
 * 仅更新目标 step-card[data-step-id] 的 step-body；绝不触碰兄弟步骤或 step-explain
 */
function updateSingleStepDom(run, stepObj) {
  syncStepsLayoutAndRender(run, stepObj.stepId);
}

// ---------- 各独立区域渲染函数 ----------
function prepareSolutionDomForRun(run) {
  els.solutionRoot.classList.remove('hidden');
  clearSolutionBodyNodes();
  els.perceptionTags.innerHTML = '';
  els.stemDisplay.innerHTML = run.stemMd ? renderStemHtml(run.stemMd) : '<span style="color:#94a3b8;">正在识别题干...</span>';
  els.stemEditorWrap.classList.add('hidden');
  els.diagramsGrid.classList.add('hidden');
  els.diagramsGrid.innerHTML = '';
  els.confirmBanner.classList.add('hidden');
  els.examPointsCard.classList.add('hidden');
  els.examPointsBody.innerHTML = '';
  els.relatedSection.classList.add('hidden');
  els.relatedList.innerHTML = '';
  syncAsideVisibility();
  els.followupSection.classList.add('hidden');
  els.followupHistory.innerHTML = '';

  if (run.perception) renderPerceptionPanel(run);
  if (run.diagrams.length) renderDiagramsGrid(run.diagrams);
  if (run.examPoints.length) renderExamPointsCard(run);
}

function clearSolutionBodyNodes() {
  els.ideaSection.classList.add('hidden');
  els.ideaBody.innerHTML = '';
  els.stepsContainer.classList.add('hidden');
  els.stepsList.innerHTML = '';
  els.answerSection.classList.add('hidden');
  els.answerBody.innerHTML = '';
  els.verifyBadge.classList.add('hidden');
  els.pitfallsSection.classList.add('hidden');
  els.pitfallsList.innerHTML = '';
}

function renderPerceptionPanel(run) {
  const p = run.perception || {};
  const tags = [];
  if (p.subject) tags.push(`<span class="tag tag-blue">${escapeHtml(SUBJECT_MAP[p.subject] || p.subject)}</span>`);
  if (p.grade) tags.push(`<span class="tag">${escapeHtml(GRADE_MAP[p.grade] || p.grade)}</span>`);
  if (p.question_type) tags.push(`<span class="tag">${escapeHtml(formatQuestionType(p.question_type))}</span>`);
  if (p.has_diagram) tags.push(`<span class="tag tag-amber">含配图</span>`);
  els.perceptionTags.innerHTML = tags.join('');

  renderIntoElement(els.stemDisplay, run.stemMd || '（未识别到题干文字）');
  els.stemTextarea.value = run.stemMd || '';

  if (run.diagrams.length > 0) {
    renderDiagramsGrid(run.diagrams);
  }
}

function renderDiagramsGrid(diagrams) {
  if (!diagrams || diagrams.length === 0) {
    els.diagramsGrid.classList.add('hidden');
    return;
  }
  els.diagramsGrid.classList.remove('hidden');
  els.diagramsGrid.innerHTML = diagrams
    .map((item, idx) => {
      const url = typeof item === 'string' ? item : (item.url || item.bleached_url || item.raw_url || '');
      const caption = typeof item === 'object' && item.bleached === false ? `原题裁图 ${idx + 1}` : `干净配图 ${idx + 1}`;
      if (!url) return '';
      const isApiAsset = url.startsWith('/api/v2/assets/');
      const imgAttr = isApiAsset
        ? `data-auth-src="${escapeHtml(url)}"`
        : `src="${escapeHtml(url)}" crossorigin="anonymous"`;
      return `
        <div class="diagram-item">
          <img ${imgAttr} alt="${escapeHtml(caption)}" />
          <div class="diagram-caption">${escapeHtml(caption)}</div>
        </div>
      `;
    })
    .join('');
  if (typeof hydrateAuthImages === 'function') hydrateAuthImages(els.diagramsGrid);
}

function renderConfirmBanner(payload) {
  const reason = payload?.reason || '题面存在模糊或缺失条件';
  const details = Array.isArray(payload?.missing_details) ? payload.missing_details.join('；') : '';
  const spans = Array.isArray(payload?.uncertain_spans) ? payload.uncertain_spans.join('、') : '';
  els.confirmBanner.classList.remove('hidden');
  els.confirmBanner.innerHTML = `
    <strong>⚠️ 需要确认题面信息</strong>
    <div>${renderStemHtml(reason)}</div>
    ${spans ? `<div style="margin-top:4px;">存疑片段：${renderStemHtml(spans)}</div>` : ''}
    ${details ? `<div style="margin-top:4px;">缺失说明：${renderStemHtml(details)}</div>` : ''}
    <div style="margin-top:6px;">请点击上方“修订题干并重解”补充条件，或重新拍照裁剪。</div>
  `;
}

function syncAsideVisibility() {
  if (!els.solutionLayout) return;
  const epHidden = els.examPointsCard.classList.contains('hidden');
  const relHidden = els.relatedSection.classList.contains('hidden');
  els.solutionLayout.classList.toggle('aside-empty', epHidden && relHidden);
}

function renderExamPointsCard(run) {
  if (!run.examPoints || run.examPoints.length === 0) {
    const rs = run.retrievalStatus || '';
    if (rs === 'timeout' || rs === 'error' || rs === 'empty') {
      els.examPointsCard.classList.remove('hidden');
      const tipMap = {
        timeout: '标准考点检索超时，已优先展示完整解答（不影响本次解题）',
        error: '标准考点检索暂时不可用，已优先展示完整解答',
        empty: '当前题面暂未匹配到标准考点，可尝试修订题干后重新求解',
      };
      if (els.examPointsVersion) {
        els.examPointsVersion.textContent = rs === 'timeout' ? '检索超时降级' : '未命中';
      }
      els.examPointsBody.innerHTML = `<div class="ep-box"><h4>推荐考点</h4><div class="ep-empty-hint" style="color:var(--text-muted,#64748b);font-size:13px;padding:2px 0;">${escapeHtml(tipMap[rs] || tipMap.empty)}</div></div>`;
      syncAsideVisibility();
      return;
    }
    els.examPointsCard.classList.add('hidden');
    syncAsideVisibility();
    return;
  }
  els.examPointsCard.classList.remove('hidden');
  syncAsideVisibility();
  if (els.examPointsVersion) {
    els.examPointsVersion.textContent = '';
  }

  const tips = [];
  const pitfalls = [];
  const knowledgeNodes = [];
  const seenKnCodes = new Set();
  const textbookRefs = [];
  const seenTbKeys = new Set();
  for (const ep of run.examPoints) {
    const epKns = Array.isArray(ep.knowledge_nodes) ? ep.knowledge_nodes : [];
    const primaryKn = epKns[0] || null;
    for (const kn of epKns) {
      if (kn && kn.code && !seenKnCodes.has(kn.code)) {
        seenKnCodes.add(kn.code);
        knowledgeNodes.push(kn);
      }
    }
    const epTbs = Array.isArray(ep.textbook_refs) ? ep.textbook_refs : [];
    for (const ref of epTbs) {
      if (!ref || typeof ref !== 'object' || textbookRefs.length >= 3) continue;
      const key = `${ref.edition || ''}|${ref.grade || ''}|${ref.volume || ''}|${ref.chapter_title || ''}`;
      if (seenTbKeys.has(key)) continue;
      seenTbKeys.add(key);
      textbookRefs.push(ref);
    }
    if (Array.isArray(ep.general_tips)) {
      for (const t of ep.general_tips) {
        tips.push({
          text: t,
          kn: primaryKn,
          epCode: ep.code || '',
          epSubject: ep.subject || run.perception?.subject || '',
          epGrade: ep.grade_level || run.perception?.grade || '',
        });
      }
    }
    if (Array.isArray(ep.common_pitfalls)) pitfalls.push(...ep.common_pitfalls);
  }

  const knListHtml = knowledgeNodes
    .map((kn, idx) => {
      const nodeType = kn.node_type || 'concept';
      const icon = nodeType === 'experiment' ? '🧪' : nodeType === 'skill' ? '🛠' : '☄';
      const typeCls =
        nodeType === 'experiment'
          ? 'kn-type-experiment'
          : nodeType === 'skill'
            ? 'kn-type-skill'
            : 'kn-type-concept';
      const titleText =
        nodeType === 'experiment'
          ? '教材实验 · 点击进入知识星河查看器材/步骤/现象/结论与验证关系'
          : nodeType === 'skill'
            ? '解题技能 · 点击进入知识星河查看方法说明与关联概念'
            : '点击进入知识星河（3D 知识图谱）查看先修与后继';
      return (
        `<li><button type="button" class="ep-jump-link kn-jump-link ${typeCls}" data-kn-idx="${idx}" title="${titleText}">` +
        `<span class="kn-type-ico" aria-hidden="true">${icon}</span> ${escapeHtml(kn.name)}${
          kn.code ? ` <span class="kn-code-hint">${escapeHtml(kn.code)}</span>` : ''
        }</button></li>`
      );
    })
    .join('');

  const tipListHtml = tips
    .map((item, idx) => {
      if (item.kn) {
        return `<li><button type="button" class="ep-jump-link tip-jump-link" data-tip-idx="${idx}" title="点击在知识星河中定位关联知识点：${escapeHtml(item.kn.name)}">${renderStemHtml(item.text)}</button></li>`;
      }
      return `<li>${renderStemHtml(item.text)}</li>`;
    })
    .join('');

  const tbPillsHtml = textbookRefs
    .map((ref) => {
      const edition = ref.edition ? String(ref.edition).trim() : '';
      const gradeNum = Number(ref.grade);
      const rawVol = ref.volume ? String(ref.volume).trim() : '';
      const shortVol = rawVol.replace(/册$/, '');
      const gv = Number.isFinite(gradeNum) && gradeNum > 0 ? `${gradeNum}${shortVol}` : shortVol;
      const head = [edition, gv].filter(Boolean).join('·');
      const chapter = ref.chapter_title ? String(ref.chapter_title).trim() : '';
      const pageNo =
        ref.page_no !== null &&
        ref.page_no !== undefined &&
        Number.isFinite(Number(ref.page_no)) &&
        Number(ref.page_no) > 0
          ? `P${Number(ref.page_no)}`
          : '';
      const text = [head, chapter, pageNo].filter(Boolean).join(' ');
      if (!text) return '';
      const revBadge = ref.is_revised_2022 === true ? ' <span class="ep-tb-rev">2022修订</span>' : '';
      const rawUrl = typeof ref.kebiao_url === 'string' ? ref.kebiao_url.trim() : '';
      const safeUrl = /^https:\/\/[^\s"'<>]+$/i.test(rawUrl) ? rawUrl : '';
      if (safeUrl) {
        return `<a class="ep-tb-pill" href="${escapeHtml(safeUrl)}" target="_blank" rel="noopener noreferrer" title="打开课标教材目录">📘 ${escapeHtml(text)}${revBadge} ↗</a>`;
      }
      return `<span class="ep-tb-pill">📘 ${escapeHtml(text)}${revBadge}</span>`;
    })
    .filter(Boolean)
    .join('');

  const hasRelatedKnowledge = knowledgeNodes.length > 0 || tips.length > 0 || Boolean(tbPillsHtml);

  els.examPointsBody.innerHTML = `
    <div class="ep-detail-grid">
      <div class="ep-box">
        <h4>推荐考点</h4>
        <ul>
          ${run.examPoints
            .map(
              (ep, idx) =>
                `<li><button type="button" class="ep-jump-link" data-ep-idx="${idx}" title="点击在考点星云中查看该考点">${escapeHtml(ep.name)}${
                  ep.code ? ` <span style="color:var(--text-muted);font-size:12px;">${escapeHtml(ep.code)}</span>` : ''
                }</button></li>`
            )
            .join('')}
        </ul>
      </div>
      ${hasRelatedKnowledge ? `<div class="ep-box"><h4>相关知识点</h4>${knowledgeNodes.length || tips.length ? `<ul>${knListHtml}${tipListHtml}</ul>` : ''}${tbPillsHtml ? `<div class="ep-tb-row">${tbPillsHtml}</div>` : ''}</div>` : ''}
      ${pitfalls.length ? `<div class="ep-box"><h4>通用易错点</h4><ul>${pitfalls.map((p) => `<li>${renderStemHtml(p)}</li>`).join('')}</ul></div>` : ''}
    </div>
  `;

  els.examPointsBody.querySelectorAll('.ep-jump-link[data-ep-idx]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const idx = Number(btn.dataset.epIdx);
      const ep = run.examPoints[idx];
      if (!ep || !atlasCtrl || typeof atlasCtrl.openStarfieldByExamPoint !== 'function') return;
      const key = ep.code || ep.name || '';
      const subj = ep.subject || run.perception?.subject || '';
      const grade = ep.grade_level || run.perception?.grade || '';
      atlasCtrl.openStarfieldByExamPoint(key, subj, grade);
      window.scrollTo({ top: 0, behavior: 'smooth' });
    });
  });

  els.examPointsBody.querySelectorAll('.kn-jump-link').forEach((btn) => {
    btn.addEventListener('click', () => {
      const idx = Number(btn.dataset.knIdx);
      const kn = knowledgeNodes[idx];
      if (!kn || !atlasCtrl || typeof atlasCtrl.openGalaxyByNode !== 'function') return;
      atlasCtrl.openGalaxyByNode(
        kn.code,
        kn.subject || run.perception?.subject || '',
        kn.grade_level || run.perception?.grade || ''
      );
      window.scrollTo({ top: 0, behavior: 'smooth' });
    });
  });

  els.examPointsBody.querySelectorAll('.tip-jump-link').forEach((btn) => {
    btn.addEventListener('click', () => {
      const idx = Number(btn.dataset.tipIdx);
      const item = tips[idx];
      if (!item || !item.kn || !atlasCtrl || typeof atlasCtrl.openGalaxyByNode !== 'function') return;
      atlasCtrl.openGalaxyByNode(
        item.kn.code,
        item.kn.subject || item.epSubject || '',
        item.kn.grade_level || item.epGrade || ''
      );
      window.scrollTo({ top: 0, behavior: 'smooth' });
    });
  });
}

function renderVerifyBadge(status, summary) {
  if (!status) {
    els.verifyBadge.classList.add('hidden');
    return;
  }
  els.verifyBadge.className = `verify-badge ${status}`;
  els.verifyBadge.textContent = VERIFY_LABELS[status] || status;
  if (summary) els.verifyBadge.title = summary;
  els.verifyBadge.classList.remove('hidden');
}

function renderPitfallsList(pitfalls, opts = {}) {
  const { streaming = false } = opts;
  const valid = (pitfalls || []).filter((p) => String(p || '').trim());
  if (valid.length === 0) {
    els.pitfallsSection.classList.add('hidden');
    return;
  }
  els.pitfallsSection.classList.remove('hidden');
  els.pitfallsList.innerHTML = valid.map((p) => `<li>${renderStemHtml(p, { streaming })}</li>`).join('');
}

let activePracticeQuestion = null;

function openPracticeModal(q, idx) {
  if (!q || !els.practiceModal) return;
  activePracticeQuestion = q;
  if (els.practiceModalTitle) {
    els.practiceModalTitle.textContent = `举一反三练习 · 第 ${idx + 1} 题`;
  }
  if (els.practiceModalMeta) {
    const tags = [];
    if (q.subject) tags.push(`<span class="tag tag-blue">${escapeHtml(SUBJECT_MAP[q.subject] || q.subject)}</span>`);
    if (q.grade_level) tags.push(`<span class="tag">${escapeHtml(GRADE_MAP[q.grade_level] || q.grade_level)}</span>`);
    if (q.question_type) tags.push(`<span class="tag">${escapeHtml(formatQuestionType(q.question_type))}</span>`);
    if (q.difficulty) tags.push(`<span class="tag tag-amber">难度 ${escapeHtml(String(q.difficulty))}</span>`);
    els.practiceModalMeta.innerHTML = tags.join('');
  }
  if (els.practiceStemBox) {
    renderIntoElement(els.practiceStemBox, q.stem_md || q.stem || '（无题干内容）');
  }
  if (els.practiceDraftInput) {
    els.practiceDraftInput.value = '';
  }
  els.practiceModal.classList.remove('hidden');
}

function renderRelatedQuestions(items) {
  if (!items || items.length === 0) {
    els.relatedSection.classList.add('hidden');
    syncAsideVisibility();
    return;
  }
  els.relatedSection.classList.remove('hidden');
  syncAsideVisibility();
  els.relatedList.innerHTML = items
    .map(
      (q, i) => `
        <div class="related-item practice-card" role="button" tabindex="0" data-practice-idx="${i}">
          <div class="practice-card-head">
            <span>练习 ${i + 1}${q.difficulty ? ` · 难度 ${escapeHtml(String(q.difficulty))}` : ''}</span>
            <span class="practice-card-cta">练习 / AI 解题 →</span>
          </div>
          <div class="practice-card-stem">${renderStemHtml(q.stem_md || q.stem || '')}</div>
        </div>
      `
    )
    .join('');

  els.relatedList.querySelectorAll('.practice-card').forEach((card) => {
    const idx = Number(card.dataset.practiceIdx);
    const q = items[idx];
    const open = () => openPracticeModal(q, idx);
    card.addEventListener('click', open);
    card.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        open();
      }
    });
  });
}

function renderFollowups(run) {
  if (!run.followups || run.followups.length === 0) {
    els.followupSection.classList.add('hidden');
    return;
  }
  els.followupSection.classList.remove('hidden');
  els.followupHistory.innerHTML = run.followups
    .map(
      (f) => `
        <div class="followup-item">
          <div class="followup-q">追问：${renderStemHtml(f.question)}</div>
          <div class="followup-a">${renderStemHtml(f.answer || '生成中...', { streaming: !f.done })}</div>
        </div>
      `
    )
    .join('');
}

// ---------- 一题多解版本切换 ----------
function getActiveRun() {
  if (state.activeVersionIdx < 0 || state.activeVersionIdx >= state.versions.length) return null;
  return state.versions[state.activeVersionIdx];
}

function renderVersionTabs() {
  if (state.versions.length <= 1) {
    els.versionTabsBar.classList.add('hidden');
    return;
  }
  els.versionTabsBar.classList.remove('hidden');
  els.versionTabsBar.innerHTML = state.versions
    .map(
      (v, idx) =>
        `<button type="button" class="version-tab ${idx === state.activeVersionIdx ? 'active' : ''}" data-ver-idx="${idx}">${escapeHtml(v.label)}</button>`
    )
    .join('');

  els.versionTabsBar.querySelectorAll('.version-tab').forEach((btn) => {
    btn.addEventListener('click', () => {
      const idx = Number(btn.dataset.verIdx);
      switchToVersion(idx);
    });
  });
}

function switchToVersion(idx) {
  if (idx < 0 || idx >= state.versions.length) return;
  state.activeVersionIdx = idx;
  renderVersionTabs();
  const run = state.versions[idx];
  prepareSolutionDomForRun(run);
  if (run.ideaMd) {
    els.ideaSection.classList.remove('hidden');
    renderIntoElement(els.ideaBody, run.ideaMd);
  }
  if (run.stepOrder.length > 0) {
    els.stepsContainer.classList.remove('hidden');
    for (const sid of run.stepOrder) {
      const s = run.steps.get(sid);
      if (s) updateSingleStepDom(run, s);
    }
  }
  if (run.answerMd) {
    els.answerSection.classList.remove('hidden');
    renderIntoElement(els.answerBody, run.answerMd);
  }
  renderVerifyBadge(run.verifyStatus, run.verifySummary);
  renderPitfallsList(run.pitfalls);
  renderRelatedQuestions(run.relatedQuestions);
  renderFollowups(run);
}

// ---------- 整题追问 ----------
async function runFollowupStream(run, questionText) {
  const item = { question: questionText, answer: '', done: false };
  run.followups.push(item);
  renderFollowups(run);
  els.followupSection.scrollIntoView({ behavior: 'smooth', block: 'nearest' });

  const abortController = new AbortController();
  state.activeAbort = abortController;
  setStatus('正在回答整题追问...', { loading: true, canCancel: true });

  try {
    await streamPostSse({
      url: '/api/v2/solve/text/stream',
      body: {
        parent_solve_id: run.solveId,
        source_revision: run.revision,
        stem_md: `${run.stemMd}\n\n【学生追问】${questionText}`,
        followup_text: questionText,
        followup_question: questionText,
        action: 'followup',
        request_id: `fu_${makeUuid()}`,
      },
      headers: getAuthHeaders(),
      signal: abortController.signal,
      maxReconnects: 1,
      onEvent: ({ event, data }) => {
        if (event === 'llm_chunk') {
          const delta = data?.delta ?? '';
          if (delta) {
            item.answer += delta;
            renderFollowups(run);
          }
        } else if (event === 'solve_done') {
          item.done = true;
          renderFollowups(run);
          setStatus('追问回答已完成。', { tone: 'success' });
        }
      },
    });
  } catch (err) {
    if (err?.name !== 'AbortError') {
      item.answer = item.answer || `追问失败：${err.message}`;
      item.done = true;
      renderFollowups(run);
      setStatus(`追问失败：${err.message}`, { tone: 'error' });
    }
  } finally {
    if (!item.done) {
      item.done = true;
      renderFollowups(run);
    }
    if (state.activeAbort === abortController) state.activeAbort = null;
  }
}

// ---------- 取消解题与快照恢复 ----------
async function cancelActiveStream(notifyServer = true) {
  if (state.activeAbort) {
    state.activeAbort.abort();
    state.activeAbort = null;
  }
  state.isStreaming = false;
  const run = state.currentRun;
  if (notifyServer && run?.solveId) {
    try {
      await fetch(`/api/v2/solves/${encodeURIComponent(run.solveId)}/cancel`, {
        method: 'POST',
        headers: getAuthHeaders(),
      });
    } catch {
      // ignore
    }
  }
}

async function tryRecoverSnapshot(solveId, run) {
  try {
    const resp = await fetch(`/api/v2/solves/${encodeURIComponent(solveId)}`, {
      headers: getAuthHeaders(),
    });
    if (!resp.ok) return false;
    const snap = await resp.json();
    const snapStem = snap.stem_md || snap.perception?.stem_md;
    if (snapStem) run.stemMd = snapStem;
    if (snap.perception && Object.keys(snap.perception).length > 0) run.perception = snap.perception;
    if (snap.idea_md || snap.idea) run.ideaMd = snap.idea_md || snap.idea;
    if (snap.answer_md || snap.answer) run.answerMd = snap.answer_md || snap.answer;
    if (snap.verification_status) run.verifyStatus = snap.verification_status;
    if (Array.isArray(snap.pitfalls)) run.pitfalls = snap.pitfalls;
    if (Array.isArray(snap.exam_points)) run.examPoints = snap.exam_points;
    if (Array.isArray(snap.related_questions)) run.relatedQuestions = snap.related_questions;
    if (Array.isArray(snap.cropped_diagrams)) run.diagrams = snap.cropped_diagrams;
    if (snap.frozen_steps && typeof snap.frozen_steps === 'object') {
      Object.entries(snap.frozen_steps).forEach(([sid, val], idx) => {
        const text = typeof val === 'string' ? val : (val?.text || val?.body || '');
        if (!run.steps.has(sid)) run.stepOrder.push(sid);
        run.steps.set(sid, { index: val?.index ?? idx, stepId: sid, text, frozen: true });
      });
    }
    switchToVersion(state.activeVersionIdx);
    return true;
  } catch {
    return false;
  }
}

// ---------- 错题本与今日复习 ----------
const authImgBlobCache = new Map();

function getAuthCacheKey(url) {
  return `${state.user?.userId || state.user?.token || 'anon'}|${url}`;
}

function openImageLightbox(src, caption = '错题配图') {
  let modal = $('starplusImgLightbox');
  if (!modal) {
    modal = document.createElement('div');
    modal.id = 'starplusImgLightbox';
    modal.className = 'img-lightbox hidden';
    modal.setAttribute('role', 'dialog');
    modal.setAttribute('aria-modal', 'true');
    modal.innerHTML = `
      <div class="img-lightbox-inner">
        <button type="button" class="img-lightbox-close" aria-label="关闭大图">✕</button>
        <img class="img-lightbox-img" alt="" />
        <div class="img-lightbox-cap"></div>
      </div>
    `;
    modal.addEventListener('click', (e) => {
      if (e.target === modal || e.target.classList.contains('img-lightbox-close')) {
        modal.classList.add('hidden');
      }
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && modal && !modal.classList.contains('hidden')) {
        modal.classList.add('hidden');
      }
    });
    document.body.appendChild(modal);
  }
  const img = modal.querySelector('.img-lightbox-img');
  const cap = modal.querySelector('.img-lightbox-cap');
  if (img) {
    img.src = src;
    img.alt = caption;
  }
  if (cap) cap.textContent = caption;
  modal.classList.remove('hidden');
}

function getMistakeMediaItems(m) {
  const refs = Array.isArray(m?.diagram_refs) ? m.diagram_refs : [];
  const items = [];
  refs.forEach((d, idx) => {
    const url = typeof d === 'string' ? d : (d?.url || d?.bleached_url || d?.raw_url || '');
    if (url) {
      items.push({
        url,
        caption: typeof d === 'object' && d.bleached === false ? `原题裁图 ${idx + 1}` : `插图 ${idx + 1}`,
      });
    }
  });
  if (items.length === 0 && m?.original_media_key) {
    const rawKey = String(m.original_media_key).trim();
    const url = rawKey.startsWith('/api/') ? rawKey : `/api/v2/assets/${rawKey}`;
    items.push({ url, caption: '原题图' });
  }
  return items;
}

function buildMistakeMediaHtml(m, { compact = false } = {}) {
  const items = getMistakeMediaItems(m);
  if (!items.length) return '';
  return `
    <div class="mistake-media-row${compact ? ' is-compact' : ''}">
      ${items
        .map(
          (it) => `
        <button type="button" class="mistake-thumb" data-img-url="${escapeHtml(it.url)}" data-img-cap="${escapeHtml(it.caption)}" title="点击放大查看${escapeHtml(it.caption)}">
          <img data-auth-src="${escapeHtml(it.url)}" alt="${escapeHtml(it.caption)}" />
          <span class="mistake-thumb-cap">${escapeHtml(it.caption)}</span>
        </button>`
        )
        .join('')}
    </div>
  `;
}

async function hydrateAuthImages(container) {
  if (!container) return;
  const imgs = container.querySelectorAll('img[data-auth-src]');
  for (const img of imgs) {
    const url = img.dataset.authSrc;
    if (!url) continue;
    const thumb = img.closest('.mistake-thumb');
    const cacheKey = getAuthCacheKey(url);
    let blobUrl = authImgBlobCache.get(cacheKey);
    if (!blobUrl) {
      try {
        const resp = await fetch(url, { headers: getAuthHeaders() });
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const blob = await resp.blob();
        blobUrl = URL.createObjectURL(blob);
        // 限制前端 Blob 缓存最多 80 条，淘汰时主动 revokeObjectURL 防内存泄漏
        if (authImgBlobCache.size >= 80) {
          const oldestKey = authImgBlobCache.keys().next().value;
          const oldestUrl = authImgBlobCache.get(oldestKey);
          authImgBlobCache.delete(oldestKey);
          if (oldestUrl) {
            try { URL.revokeObjectURL(oldestUrl); } catch { /* ignore */ }
          }
        }
        authImgBlobCache.set(cacheKey, blobUrl);
      } catch {
        if (thumb) {
          thumb.classList.add('is-broken');
          thumb.disabled = true;
          const cap = thumb.querySelector('.mistake-thumb-cap');
          if (cap) cap.textContent = '图片已失效';
        }
        continue;
      }
    }
    img.src = blobUrl;
    if (thumb && !thumb.dataset.lightboxBound) {
      thumb.dataset.lightboxBound = '1';
      thumb.addEventListener('click', () => {
        openImageLightbox(blobUrl, thumb.dataset.imgCap || '错题配图');
      });
    }
  }
}

async function loadMistakes() {
  const url = state.mistakesTab === 'today' ? '/api/v2/reviews/today' : '/api/v2/mistakes';
  els.mistakesList.innerHTML = '<p style="color:#64748b;font-size:13.5px;">正在加载...</p>';
  try {
    const resp = await fetch(url, { headers: getAuthHeaders() });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    const items = Array.isArray(data) ? data : (data.items || data.mistakes || []);
    if (items.length === 0) {
      els.mistakesList.innerHTML = `<p style="color:#64748b;font-size:13.5px;">${
        state.mistakesTab === 'today' ? '今日暂无到期复习错题。' : '暂无收藏错题。'
      }</p>`;
      return;
    }

    els.mistakesList.innerHTML = items
      .map((m) => {
        const id = m.id || m.mistake_id;
        const stem = m.display_stem_md || m.private_stem_md || m.stem_md || m.stem || '（无题干）';
        const mastery = m.mastery_level ?? 0;
        const nextReview = m.next_review_at ? String(m.next_review_at).slice(0, 10) : '未排期';
        return `
          <div class="mistake-card" data-mistake-id="${escapeHtml(String(id))}">
            <div class="mistake-meta">
              <span>掌握度：Lv.${escapeHtml(String(mastery))}</span>
              <span>下次复习：${escapeHtml(nextReview)}</span>
            </div>
            <div style="font-size:14px;margin-bottom:8px;">${renderStemHtml(stem)}</div>
            ${buildMistakeMediaHtml(m, { compact: true })}
            <div style="display:flex;gap:6px;justify-content:flex-end;">
              <button type="button" class="btn btn-sm btn-attempt" data-id="${escapeHtml(String(id))}" data-correct="true">✓ 独立做对</button>
              <button type="button" class="btn btn-sm btn-attempt" data-id="${escapeHtml(String(id))}" data-correct="false">✕ 仍需巩固</button>
            </div>
          </div>
        `;
      })
      .join('');

    els.mistakesList.querySelectorAll('.btn-attempt').forEach((btn) => {
      btn.addEventListener('click', () => recordMistakeAttempt(btn.dataset.id, btn.dataset.correct === 'true'));
    });
    hydrateAuthImages(els.mistakesList);
  } catch (err) {
    els.mistakesList.innerHTML = `<p style="color:#b91c1c;font-size:13.5px;">加载失败：${escapeHtml(err.message)}</p>`;
  }
}

async function saveCurrentToMistakes() {
  const run = getActiveRun();
  if (!run || !run.stemMd) {
    showToast('当前没有可收藏的题目', 'error');
    return;
  }
  try {
    const resp = await fetch('/api/v2/mistakes', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...getAuthHeaders(),
      },
      body: JSON.stringify({
        solve_id: run.solveId || null,
        private_stem_md: run.stemMd,
        original_media_key: run.assetId ? `/api/v2/assets/${run.assetId}` : null,
        diagram_refs: Array.isArray(run.diagrams) ? run.diagrams : [],
        error_source: 'self_reported',
      }),
    });
    if (!resp.ok) {
      const txt = await resp.text().catch(() => '');
      throw new Error(txt || `HTTP ${resp.status}`);
    }
    showToast('已收藏到个人错题本', 'success');
    if (typeof loadDailyReview === 'function') loadDailyReview();
  } catch (err) {
    showToast(`收藏失败：${err.message}`, 'error');
  }
}

async function recordMistakeAttempt(mistakeId, isCorrect) {
  try {
    const resp = await fetch(`/api/v2/mistakes/${encodeURIComponent(mistakeId)}/attempts`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...getAuthHeaders(),
      },
      body: JSON.stringify({
        submitted_answer: isCorrect ? '独立做对' : '仍需巩固',
        is_correct: isCorrect,
        used_hint: false,
        time_spent_sec: 0,
      }),
    });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    showToast(isCorrect ? '已记录做对，延长复习间隔' : '已记录错题练习，将缩短复习间隔', 'success');
    loadMistakes();
  } catch (err) {
    showToast(`提交作答记录失败：${err.message}`, 'error');
  }
}

// ---------- 提交纠错工单 ----------
async function submitFeedbackTicket() {
  const run = getActiveRun();
  if (!run?.solveId) {
    showToast('请先完成一次解题后再提交纠错工单', 'error');
    return;
  }
  const category = els.ticketCategory.value;
  const detail = els.ticketDetail.value.trim();
  if (!detail) {
    showToast('请填写具体问题描述', 'error');
    return;
  }
  try {
    const resp = await fetch(`/api/v2/solves/${encodeURIComponent(run.solveId)}/feedback`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...getAuthHeaders(),
      },
      body: JSON.stringify({
        category,
        detail,
        revision: run.revision,
      }),
    });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    els.ticketDetail.value = '';
    els.ticketModal.classList.add('hidden');
    showToast('纠错工单已提交，教研团队将在后台核查', 'success');
  } catch (err) {
    showToast(`工单提交失败：${err.message}`, 'error');
  }
}

// ---------- 导出 2x 海报 ----------
async function handleExportPoster() {
  const run = getActiveRun();
  if (!run) return;
  els.btnExportPoster.disabled = true;
  const origText = els.btnExportPoster.textContent;
  els.btnExportPoster.textContent = '正在导出 2x PNG...';
  try {
    const p = run.perception || {};
    const metaTags = [
      p.subject ? (SUBJECT_MAP[p.subject] || p.subject) : '',
      p.grade ? (GRADE_MAP[p.grade] || p.grade) : '',
      p.question_type ? formatQuestionType(p.question_type) : '',
      run.label,
    ].filter(Boolean);

    const stepsArr = run.stepOrder
      .map((sid) => run.steps.get(sid))
      .filter(Boolean)
      .map((s) => ({ stepId: s.stepId, text: s.text }));

    const diagramUrls = (run.diagrams || [])
      .map((d) => (typeof d === 'string' ? d : (d.url || d.bleached_url || d.raw_url || '')))
      .filter(Boolean);

    await exportSolutionPoster({
      stageEl: els.posterStage,
      stemMd: run.stemMd,
      metaTags,
      examPoints: run.examPoints,
      ideaMd: run.ideaMd,
      steps: stepsArr,
      answerMd: run.answerMd,
      pitfalls: run.pitfalls.filter(Boolean),
      verifyLabel: run.verifyStatus ? (VERIFY_LABELS[run.verifyStatus] || run.verifyStatus) : '',
      includeDiagrams: els.chkPosterDiagrams.checked,
      diagramUrls,
      authHeaders: getAuthHeaders(),
      solveId: run.solveId || 'starplus',
      revision: run.revision,
    });
    showToast('2x 高清长图已导出（含显式 AI 标识）', 'success');
  } catch (err) {
    showToast(`导出失败：${err.message}`, 'error');
  } finally {
    els.btnExportPoster.disabled = false;
    els.btnExportPoster.textContent = origText;
  }
}

// ---------- 事件绑定 ----------
function bindEvents() {
  // 上传方式：拍照 / 相册（由原生 <label for> 直接触发，避免移动端拦截隐藏 input.click()）/ 拖放 / 剪贴板粘贴
  els.uploadZone.addEventListener('click', (e) => {
    if (e.target.closest('button, label, input')) return;
    els.fileInputGallery.click();
  });
  els.fileInputCamera.addEventListener('change', (e) => {
    const f = e.target.files?.[0];
    if (f) openCropperForFile(f);
    e.target.value = '';
  });
  els.fileInputGallery.addEventListener('change', (e) => {
    const f = e.target.files?.[0];
    if (f) openCropperForFile(f);
    e.target.value = '';
  });

  // 拖放
  els.uploadZone.addEventListener('dragover', (e) => {
    e.preventDefault();
    els.uploadZone.classList.add('dragover');
  });
  els.uploadZone.addEventListener('dragleave', () => {
    els.uploadZone.classList.remove('dragover');
  });
  els.uploadZone.addEventListener('drop', (e) => {
    e.preventDefault();
    els.uploadZone.classList.remove('dragover');
    const f = e.dataTransfer?.files?.[0];
    if (f) openCropperForFile(f);
  });

  // 剪贴板粘贴图片
  document.addEventListener('paste', (e) => {
    const items = e.clipboardData?.items;
    if (!items) return;
    for (const item of items) {
      if (item.type && item.type.startsWith('image/')) {
        const f = item.getAsFile();
        if (f) {
          e.preventDefault();
          openCropperForFile(f);
          showToast('已从剪贴板读取题目图片');
          break;
        }
      }
    }
  });

  // 裁剪工具切换与指针绘制
  document.querySelectorAll('.tool-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.cropTool = btn.dataset.tool;
      document.querySelectorAll('.tool-btn').forEach((b) => b.classList.toggle('active', b === btn));
      els.cropHint.textContent =
        state.cropTool === 'crop'
          ? '在图上拖拽框选题目区域'
          : '在图上拖拽绘制白色遮挡块，遮盖姓名或无关内容';
    });
  });

  els.cropCanvas.addEventListener('pointerdown', (e) => {
    e.preventDefault();
    isPointerDown = true;
    els.cropCanvas.setPointerCapture(e.pointerId);
    pointerStart = getCanvasPoint(e);
    pointerCurrent = pointerStart;
    cropDragMode = hitTestCropHandle(pointerStart);
    cropDragOrigRect = state.cropRect ? { ...state.cropRect } : null;
  });
  els.cropCanvas.addEventListener('pointermove', (e) => {
    if (!isPointerDown) return;
    e.preventDefault();
    pointerCurrent = getCanvasPoint(e);
    const cw = els.cropCanvas.width;
    const ch = els.cropCanvas.height;
    const minSize = Math.max(36, Math.round(Math.min(cw, ch) * 0.08));

    if (cropDragMode === 'move' && cropDragOrigRect) {
      const dx = pointerCurrent.x - pointerStart.x;
      const dy = pointerCurrent.y - pointerStart.y;
      const nx = Math.max(0, Math.min(cw - cropDragOrigRect.w, cropDragOrigRect.x + dx));
      const ny = Math.max(0, Math.min(ch - cropDragOrigRect.h, cropDragOrigRect.y + dy));
      state.cropRect = { x: Math.round(nx), y: Math.round(ny), w: cropDragOrigRect.w, h: cropDragOrigRect.h };
    } else if (cropDragOrigRect && ['nw', 'ne', 'sw', 'se'].includes(cropDragMode)) {
      let x1 = cropDragOrigRect.x;
      let y1 = cropDragOrigRect.y;
      let x2 = cropDragOrigRect.x + cropDragOrigRect.w;
      let y2 = cropDragOrigRect.y + cropDragOrigRect.h;
      if (cropDragMode.includes('w')) x1 = Math.max(0, Math.min(x2 - minSize, pointerCurrent.x));
      if (cropDragMode.includes('e')) x2 = Math.min(cw, Math.max(x1 + minSize, pointerCurrent.x));
      if (cropDragMode.includes('n')) y1 = Math.max(0, Math.min(y2 - minSize, pointerCurrent.y));
      if (cropDragMode.includes('s')) y2 = Math.min(ch, Math.max(y1 + minSize, pointerCurrent.y));
      state.cropRect = {
        x: Math.round(x1),
        y: Math.round(y1),
        w: Math.round(x2 - x1),
        h: Math.round(y2 - y1),
      };
    }
    redrawCropCanvas();
  });
  els.cropCanvas.addEventListener('pointerup', (e) => {
    if (!isPointerDown) return;
    isPointerDown = false;
    pointerCurrent = getCanvasPoint(e);
    if (cropDragMode === 'new') {
      const r = normalizeRect(pointerStart, pointerCurrent);
      if (r.w > 12 && r.h > 12) {
        if (state.cropTool === 'mask') {
          state.maskRects.push(r);
        } else {
          state.cropRect = r;
        }
      }
    }
    cropDragMode = 'new';
    cropDragOrigRect = null;
    redrawCropCanvas();
  });

  const btnCropRotate = $('btnCropRotate');
  if (btnCropRotate) {
    btnCropRotate.addEventListener('click', rotateCropImage90);
  }
  els.btnCropReset.addEventListener('click', () => {
    state.maskRects = [];
    if (window.innerWidth <= 768 && els.cropCanvas.width && els.cropCanvas.height) {
      state.cropRect = { x: 0, y: 0, w: els.cropCanvas.width, h: els.cropCanvas.height };
    } else {
      state.cropRect = null;
    }
    redrawCropCanvas();
  });
  if (els.btnOpenFsCrop) {
    els.btnOpenFsCrop.addEventListener('click', () => {
      if (!state.cropImage || !els.cropCanvas.width || !els.cropCanvas.height) {
        showToast('请先选择或粘贴一张题目图片', 'error');
        return;
      }
      const scaleX = state.cropImage.naturalWidth / els.cropCanvas.width;
      const scaleY = state.cropImage.naturalHeight / els.cropCanvas.height;
      const imgCrop = state.cropRect
        ? {
            x: state.cropRect.x * scaleX,
            y: state.cropRect.y * scaleY,
            w: state.cropRect.w * scaleX,
            h: state.cropRect.h * scaleY,
          }
        : null;
      const imgMasks = state.maskRects.map((r) => ({
        x: r.x * scaleX,
        y: r.y * scaleY,
        w: r.w * scaleX,
        h: r.h * scaleY,
      }));
      fsCropper.openWithImage(state.cropImage, state.selectedFile, {
        cropRect: imgCrop,
        maskRects: imgMasks,
      });
    });
  }
  if (els.btnScreenCapture) {
    els.btnScreenCapture.addEventListener('click', (e) => {
      e.stopPropagation();
      fsCropper.startScreenCapture();
    });
  }
  if (els.btnBarGrabFrame) {
    els.btnBarGrabFrame.addEventListener('click', () => fsCropper.grabFrameFromActiveStream());
  }
  if (els.btnBarDelayedGrab) {
    els.btnBarDelayedGrab.addEventListener('click', () => fsCropper.triggerDelayedGrab(3));
  }
  if (els.btnBarStopShare) {
    els.btnBarStopShare.addEventListener('click', () => fsCropper.captureAndStopShare());
  }
  els.btnCancelCrop.addEventListener('click', () => {
    els.cropperPanel.classList.add('hidden');
    state.selectedFile = null;
  });
  els.btnSubmitRaw.addEventListener('click', () => {
    if (state.selectedFile) {
      uploadAssetAndSolve(state.selectedFile, state.selectedFile.name || 'question.jpg');
    }
  });
  els.btnSubmitCropped.addEventListener('click', async () => {
    try {
      const blob = await exportProcessedBlob();
      await uploadAssetAndSolve(blob, 'cropped_question.jpg');
    } catch (err) {
      showToast(`图片处理失败：${err.message}`, 'error');
    }
  });

  // 仅输入文字题干
  els.btnDirectText.addEventListener('click', (e) => {
    e.stopPropagation();
    els.cropperPanel.classList.add('hidden');
    els.directTextPanel.classList.remove('hidden');
    els.directTextInput.dispatchEvent(new Event('input'));
    els.directTextInput.focus();
  });

  // 底部快捷示例胶囊：一键填入规范 LaTeX 示例题并展开实时公式预览
  const quickSamplesEl = $('homeQuickSamples');
  if (quickSamplesEl) {
    quickSamplesEl.addEventListener('click', (e) => {
      const pill = e.target.closest('.quick-sample-pill');
      if (!pill) return;
      const sampleStem = (pill.dataset.sampleStem || '').trim();
      if (!sampleStem) return;
      els.cropperPanel.classList.add('hidden');
      els.directTextPanel.classList.remove('hidden');
      els.directTextInput.value = sampleStem;
      els.directTextInput.dispatchEvent(new Event('input'));
      els.directTextInput.focus();
      els.directTextPanel.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      showToast('已填入示例题，点击「开始解题」立即体验', 'info');
    });
  }
  els.btnCancelDirectText.addEventListener('click', () => {
    els.directTextPanel.classList.add('hidden');
  });
  els.btnSubmitDirectText.addEventListener('click', () => {
    const txt = els.directTextInput.value.trim();
    if (!txt) {
      showToast('请输入题目文字', 'error');
      return;
    }
    els.directTextPanel.classList.add('hidden');
    startTextSolve({ stemMd: txt, action: 'text_re_solve' });
  });

  // 取消解题
  els.btnCancelSolve.addEventListener('click', () => cancelActiveStream(true));

  // 修订题干并重解
  els.btnToggleStemEdit.addEventListener('click', () => {
    const run = getActiveRun();
    els.stemTextarea.value = run?.stemMd || '';
    els.stemEditorWrap.classList.toggle('hidden');
    if (!els.stemEditorWrap.classList.contains('hidden')) {
      els.stemTextarea.dispatchEvent(new Event('input'));
    }
  });
  els.btnCancelStemEdit.addEventListener('click', () => {
    els.stemEditorWrap.classList.add('hidden');
  });
  els.btnSubmitStemEdit.addEventListener('click', () => {
    const newStem = els.stemTextarea.value.trim();
    if (!newStem) {
      showToast('题干不能为空', 'error');
      return;
    }
    const run = getActiveRun();
    els.stemEditorWrap.classList.add('hidden');
    startTextSolve({
      stemMd: newStem,
      parentSolveId: run?.solveId || null,
      sourceRevision: run?.revision || 1,
      action: 'text_re_solve',
    });
  });

  // 底部动作栏
  if (els.btnNextQuestion) {
    els.btnNextQuestion.addEventListener('click', () => {
      if (els.uploadCard) {
        els.uploadCard.scrollIntoView({ behavior: 'smooth', block: 'start' });
      } else {
        window.scrollTo({ top: 0, behavior: 'smooth' });
      }
      if (els.uploadZone) {
        els.uploadZone.classList.add('dragover');
        els.uploadZone.focus({ preventScroll: true });
        setTimeout(() => els.uploadZone.classList.remove('dragover'), 900);
      }
    });
  }
  els.btnRetryMethod.addEventListener('click', () => {
    const run = getActiveRun();
    if (!run?.stemMd) return;
    startTextSolve({
      stemMd: run.stemMd,
      parentSolveId: run.solveId,
      sourceRevision: run.revision,
      action: 'retry_method',
    });
  });
  els.btnOpenFollowup.addEventListener('click', () => {
    els.followupInput.value = '';
    els.followupModal.classList.remove('hidden');
    els.followupInput.focus();
  });
  els.btnSubmitFollowup.addEventListener('click', () => {
    const q = els.followupInput.value.trim();
    if (!q) {
      showToast('请输入追问内容', 'error');
      return;
    }
    els.followupModal.classList.add('hidden');
    startTextSolve({ action: 'followup', followupQuestion: q, stemMd: '' });
  });
  els.btnSaveMistake.addEventListener('click', saveCurrentToMistakes);
  els.btnExportPoster.addEventListener('click', handleExportPoster);
  els.btnOpenTicket.addEventListener('click', () => {
    els.ticketModal.classList.remove('hidden');
  });
  els.btnSubmitTicket.addEventListener('click', submitFeedbackTicket);

  // 账号切换弹窗
  els.btnUserSwitch.addEventListener('click', () => {
    const preset = ['student_a', 'student_b', 'guest'].includes(state.user.userId)
      ? state.user.userId
      : 'custom';
    els.presetUserSelect.value = preset;
    els.customUserId.value = state.user.userId || '';
    els.customBearerToken.value = state.user.token || '';
    els.userModal.classList.remove('hidden');
  });
  els.presetUserSelect.addEventListener('change', () => {
    const val = els.presetUserSelect.value;
    if (val !== 'custom') {
      els.customUserId.value = val;
    }
  });
  els.btnSaveUser.addEventListener('click', () => {
    const uid = els.customUserId.value.trim() || 'guest';
    const token = els.customBearerToken.value.trim();
    state.user = { userId: uid, token };
    localStorage.setItem('sp_user_auth', JSON.stringify(state.user));
    renderUserBadge();
    els.userModal.classList.add('hidden');
    showToast(`已切换身份为 ${uid}`, 'success');
  });

  // 错题本抽屉
  els.btnOpenMistakes.addEventListener('click', () => {
    els.mistakesDrawer.classList.remove('hidden');
    loadMistakes();
  });
  els.tabMistakesAll.addEventListener('click', () => {
    state.mistakesTab = 'all';
    els.tabMistakesAll.classList.add('btn-primary');
    els.tabMistakesToday.classList.remove('btn-primary');
    loadMistakes();
  });
  els.tabMistakesToday.addEventListener('click', () => {
    state.mistakesTab = 'today';
    els.tabMistakesToday.classList.add('btn-primary');
    els.tabMistakesAll.classList.remove('btn-primary');
    loadMistakes();
  });
  els.btnRefreshMistakes.addEventListener('click', loadMistakes);

  // 通用弹窗/抽屉关闭按钮
  document.querySelectorAll('[data-close]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const target = $(btn.dataset.close);
      target?.classList.add('hidden');
    });
  });

  // 举一反三练习弹窗：一键启动 AI 解题
  if (els.btnPracticeAiSolve) {
    els.btnPracticeAiSolve.addEventListener('click', async () => {
      const q = activePracticeQuestion;
      if (!q) return;
      const qid = q.question_id || q.id || '';
      const stem = (q.stem_md || q.stem || '').trim();
      els.practiceModal.classList.add('hidden');
      window.scrollTo({ top: 0, behavior: 'smooth' });
      if (qid) {
        await solvePublishedQuestionById(qid);
      } else if (stem) {
        await startTextSolve({ stemMd: stem, action: 'text_re_solve' });
      }
    });
  }

  // 离开页面时取消在途子流
  window.addEventListener('beforeunload', () => {
    cancelActiveStream(false);
    stepExplainCtrl.abortAllAndClear();
  });
}

// ---------- 启动 ----------
// 全屏高清屏幕截图与原图坐标框选工作台
const fsCropper = createFullscreenCropper({
  els: {
    modal: $('fsCropModal'),
    stage: $('fsCropStage'),
    canvas: $('fsCropCanvas'),
    toolBtns: document.querySelectorAll('[data-fs-tool]'),
    btnZoomIn: $('btnFsZoomIn'),
    btnZoomOut: $('btnFsZoomOut'),
    btnZoomFit: $('btnFsZoomFit'),
    btnZoom100: $('btnFsZoom100'),
    zoomLabel: $('fsZoomLabel'),
    dimLabel: $('fsDimLabel'),
    shareHint: $('fsShareHint'),
    btnUndoMask: $('btnFsUndoMask'),
    btnReset: $('btnFsReset'),
    btnRefreshFrame: $('btnFsRefreshFrame'),
    btnDelayedFrame: $('btnFsDelayedFrame'),
    btnStopShare: $('btnFsStopShare'),
    btnClose: $('btnFsClose'),
    btnSubmit: $('btnFsSubmit'),
  },
  showToast,
  onSubmitBlob: (blob, filename) => uploadAssetAndSolve(blob, filename),
  onCloseSync: ({ img, file, cropRect, maskRects }) => {
    state.selectedFile = file || state.selectedFile;
    state.cropImage = img;
    const maxW = 860;
    const scale = Math.min(1, maxW / img.naturalWidth);
    els.cropCanvas.width = Math.round(img.naturalWidth * scale);
    els.cropCanvas.height = Math.round(img.naturalHeight * scale);
    const sx = els.cropCanvas.width / img.naturalWidth;
    const sy = els.cropCanvas.height / img.naturalHeight;
    state.cropRect = cropRect
      ? { x: cropRect.x * sx, y: cropRect.y * sy, w: cropRect.w * sx, h: cropRect.h * sy }
      : null;
    state.maskRects = (maskRects || []).map((r) => ({
      x: r.x * sx,
      y: r.y * sy,
      w: r.w * sx,
      h: r.h * sy,
    }));
    els.directTextPanel.classList.add('hidden');
    els.cropperPanel.classList.remove('hidden');
    redrawCropCanvas();
  },
  onShareStateChange: (active) => {
    if (els.screenShareBar) {
      els.screenShareBar.classList.toggle('hidden', !active);
    }
  },
});

renderUserBadge();
bindEvents();
fetchOptions();

async function solvePublishedQuestionById(questionId) {
  if (!questionId) return;
  await cancelActiveStream(false);
  stepExplainCtrl.abortAllAndClear();
  const run = createEmptyRun();
  run.label = '题库精讲';
  state.versions = [run];
  state.activeVersionIdx = 0;
  state.currentRun = run;
  renderVersionTabs();
  prepareSolutionDomForRun(run);
  setStatus('正在从公共题库载入并启动双路并发精讲...', { loading: true, canCancel: true });
  state.isStreaming = true;
  const ctrl = new AbortController();
  state.activeAbort = ctrl;

  try {
    await streamPostSse({
      url: '/api/v2/solve/stream',
      headers: getAuthHeaders(),
      body: {
        question_id: questionId,
        request_id: makeUuid(),
        mode: els.solveMode ? els.solveMode.value : 'concurrent',
      },
      signal: ctrl.signal,
      onEvent: (ev) => handleMainSseEvent(ev.event, ev.data, run),
    });
  } catch (err) {
    if (err.name !== 'AbortError') {
      showToast(`题库精讲流异常：${err.message}`, 'error');
      setStatus(`精讲中断：${err.message}`, { tone: 'error' });
    }
  } finally {
    if (state.activeAbort === ctrl) {
      state.activeAbort = null;
      state.isStreaming = false;
    }
    els.btnCancelSolve.classList.add('hidden');
    if (run.solveId || run.stemMd) {
      els.bottomActionBar.classList.remove('hidden');
    }
  }
}

const atlasCtrl = initAtlasAndQbank({
  getAuthHeaders,
  showToast,
  onSwitchView: (view) => {
    // 切回「拍照解题」视图时，自动清除“已完成/需关注”的未读圆点（若仍在解题中则保留呼吸蓝点）
    if (view === 'solve') {
      const badge = $('navSolveBadge');
      if (badge && !badge.classList.contains('is-busy')) {
        syncNavSolveBadge('idle');
      }
    }
  },
  onSolvePublishedQuestion: solvePublishedQuestionById,
  onSavePublishedMistake: async (questionId) => {
    if (!questionId) return;
    try {
      const resp = await fetch('/api/v2/mistakes', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
        body: JSON.stringify({ published_qid: questionId }),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      showToast('已收藏到我的错题本', 'success');
      if (typeof loadDailyReview === 'function') loadDailyReview();
    } catch (err) {
      showToast(`收藏错题失败：${err.message}`, 'error');
    }
  },
});

// 账号切换后同步刷新当前星图掌握度与每日错题回炉卡
els.btnSaveUser.addEventListener('click', () => {
  atlasCtrl.refreshActiveView();
  if (typeof loadDailyReview === 'function') loadDailyReview();
});

// 顶部 LOGO 返回首页：解题进行中时不整页刷新（避免中断在途解题），仅切回拍照解题视图并回到顶部
(function initBrandHomeLink() {
  const link = $('brandHomeLink');
  if (!link) return;
  link.addEventListener('click', (e) => {
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    if (state.isStreaming || state.activeAbort) {
      e.preventDefault();
      if (atlasCtrl && typeof atlasCtrl.switchView === 'function') atlasCtrl.switchView('solve');
      window.scrollTo({ top: 0, behavior: 'smooth' });
      showToast('解题仍在进行中，已为你回到解题首页', 'info');
    }
  });
})();

// ---------- 首页右侧「今天学会了吗？」每日错题回炉卡 ----------
const dailyReviewState = {
  items: [],
  index: 0,
  isDueMode: true,
  loading: false,
};

function renderDailyReviewCard() {
  const metaEl = $('dailyReviewMeta');
  const dueEl = $('dailyReviewDuePill');
  const lvEl = $('dailyReviewMastery');
  const cntEl = $('dailyReviewCounter');
  const bodyEl = $('dailyReviewBody');
  const stemEl = $('dailyReviewStem');
  const actionsEl = $('dailyReviewActions');
  const emptyEl = $('dailyReviewEmpty');
  const nextBtn = $('btnDailyNext');
  if (!stemEl || !emptyEl || !actionsEl || !metaEl) return;

  const items = dailyReviewState.items;
  if (!items.length) {
    metaEl.classList.add('hidden');
    if (bodyEl) bodyEl.classList.add('hidden');
    actionsEl.classList.add('hidden');
    emptyEl.classList.remove('hidden');
    if (nextBtn) nextBtn.disabled = true;
    return;
  }

  dailyReviewState.index = dailyReviewState.index % items.length;
  const m = items[dailyReviewState.index];
  const stem = m.display_stem_md || m.private_stem_md || m.stem_md || m.stem || '（暂无题干，点击「换一题」或前往错题本查看）';
  const mastery = Number.isFinite(Number(m.mastery_level)) ? Number(m.mastery_level) : 0;

  emptyEl.classList.add('hidden');
  if (bodyEl) bodyEl.classList.remove('hidden');
  metaEl.classList.remove('hidden');
  actionsEl.classList.remove('hidden');
  if (nextBtn) nextBtn.disabled = items.length <= 1;

  if (dueEl) {
    dueEl.textContent = dailyReviewState.isDueMode ? '今日待复习' : '回炉巩固';
    dueEl.classList.toggle('is-due', dailyReviewState.isDueMode);
  }
  if (lvEl) lvEl.textContent = `Lv.${mastery} / 5`;
  if (cntEl) cntEl.textContent = `${dailyReviewState.index + 1} / ${items.length}`;
  stemEl.innerHTML = `${renderStemHtml(stem)}${buildMistakeMediaHtml(m, { compact: true })}`;
  hydrateAuthImages(stemEl);
}

async function loadDailyReview() {
  const stemEl = $('dailyReviewStem');
  if (!stemEl || dailyReviewState.loading) return;
  dailyReviewState.loading = true;
  try {
    // 1. 优先拉取今日到期复习队列
    let items = [];
    let isDueMode = true;
    const dueResp = await fetch('/api/v2/reviews/today', { headers: getAuthHeaders() });
    if (dueResp.ok) {
      const dueData = await dueResp.json();
      items = Array.isArray(dueData) ? dueData : (dueData.items || []);
    }
    // 2. 今日无到期题时，从全部活跃错题中挑掌握度最低的回炉巩固
    if (!items.length) {
      isDueMode = false;
      const allResp = await fetch('/api/v2/mistakes', { headers: getAuthHeaders() });
      if (allResp.ok) {
        const allData = await allResp.json();
        const allItems = Array.isArray(allData) ? allData : (allData.items || []);
        items = allItems
          .slice()
          .sort((a, b) => (Number(a.mastery_level) || 0) - (Number(b.mastery_level) || 0));
      }
    }
    dailyReviewState.items = items;
    dailyReviewState.isDueMode = isDueMode;
    dailyReviewState.index = 0;
    renderDailyReviewCard();
  } catch {
    dailyReviewState.items = [];
    renderDailyReviewCard();
  } finally {
    dailyReviewState.loading = false;
  }
}

async function handleDailyAttempt(isCorrect) {
  const m = dailyReviewState.items[dailyReviewState.index];
  if (!m) return;
  const id = m.id || m.mistake_id;
  const yesBtn = $('btnDailyMastered');
  const noBtn = $('btnDailyRetry');
  if (yesBtn) yesBtn.disabled = true;
  if (noBtn) noBtn.disabled = true;
  try {
    const resp = await fetch(`/api/v2/mistakes/${encodeURIComponent(id)}/attempts`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...getAuthHeaders(),
      },
      body: JSON.stringify({
        submitted_answer: isCorrect ? '首页自测学会了' : '首页自测还没会',
        is_correct: isCorrect,
        used_hint: false,
        time_spent_sec: 0,
      }),
    });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    showToast(isCorrect ? '真棒！掌握度已提升并延后复习' : '已记下，这道题会继续留着巩固', 'success');
    // 学会了从当前待复习列表移除，未掌握则轮换到下一道
    if (isCorrect) {
      dailyReviewState.items.splice(dailyReviewState.index, 1);
      if (dailyReviewState.items.length === 0) {
        await loadDailyReview();
        return;
      }
      dailyReviewState.index = dailyReviewState.index % dailyReviewState.items.length;
    } else if (dailyReviewState.items.length > 1) {
      dailyReviewState.index = (dailyReviewState.index + 1) % dailyReviewState.items.length;
    } else {
      m.mastery_level = Math.max(0, (Number(m.mastery_level) || 0) - 1);
    }
    renderDailyReviewCard();
  } catch (err) {
    showToast(`打卡失败：${err.message}`, 'error');
  } finally {
    if (yesBtn) yesBtn.disabled = false;
    if (noBtn) noBtn.disabled = false;
  }
}

(function initDailyReviewCard() {
  const nextBtn = $('btnDailyNext');
  const yesBtn = $('btnDailyMastered');
  const noBtn = $('btnDailyRetry');
  const aiBtn = $('btnDailyExplain');
  const qbankBtn = $('btnDailyGoQbank');

  if (nextBtn) {
    nextBtn.addEventListener('click', () => {
      if (dailyReviewState.items.length > 1) {
        dailyReviewState.index = (dailyReviewState.index + 1) % dailyReviewState.items.length;
        renderDailyReviewCard();
      }
    });
  }
  if (yesBtn) yesBtn.addEventListener('click', () => handleDailyAttempt(true));
  if (noBtn) noBtn.addEventListener('click', () => handleDailyAttempt(false));
  if (aiBtn) {
    aiBtn.addEventListener('click', async () => {
      const m = dailyReviewState.items[dailyReviewState.index];
      if (!m) return;
      if (m.published_qid) {
        await solvePublishedQuestionById(m.published_qid);
      } else {
        const stem = m.display_stem_md || m.private_stem_md || m.stem_md || '';
        if (!stem.trim()) {
          showToast('该错题暂缺题干文本，请先前往错题本查看', 'error');
          return;
        }
        await startTextSolve({ stemMd: stem.trim(), action: 'solve' });
        const curRun = getActiveRun();
        const mediaItems = getMistakeMediaItems(m);
        if (curRun && mediaItems.length && (!curRun.diagrams || !curRun.diagrams.length)) {
          curRun.diagrams = mediaItems.map((it) => ({ url: it.url, bleached: !it.caption.startsWith('原题') }));
          renderDiagramsGrid(curRun.diagrams);
        }
      }
      if (els.solutionRoot) {
        els.solutionRoot.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    });
  }
  if (qbankBtn) {
    qbankBtn.addEventListener('click', () => {
      if (atlasCtrl && typeof atlasCtrl.switchView === 'function') {
        atlasCtrl.switchView('qbank');
      }
    });
  }

  loadDailyReview();
})();

// ---------- 阅读主题切换（纸感柔白 / 深空夜间，仅影响阅读卡，不影响 2x 长图导出） ----------
(function initReadThemeToggle() {
  const STORAGE_KEY = 'starplus_read_theme_v1';
  const btn = $('btnReadTheme');
  const label = $('readThemeLabel');
  if (!btn) return;

  function applyTheme(theme) {
    const isDark = theme === 'dark';
    document.body.classList.toggle('read-theme-dark', isDark);
    btn.setAttribute('aria-pressed', isDark ? 'true' : 'false');
    if (label) label.textContent = isDark ? '深空' : '纸感';
  }

  let saved = 'paper';
  try {
    const v = localStorage.getItem(STORAGE_KEY);
    if (v === 'dark' || v === 'paper') saved = v;
  } catch {
    // ignore storage errors
  }
  applyTheme(saved);

  btn.addEventListener('click', () => {
    const next = document.body.classList.contains('read-theme-dark') ? 'paper' : 'dark';
    applyTheme(next);
    try {
      localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // ignore storage errors
    }
  });
})();

// ---------- 快捷公式工具条 + 实时 KaTeX 预览（首页文字题干 & 修订题干复用） ----------
(function initFormulaHelpers() {
  const FORMULA_GROUPS = [
    {
      id: 'algebra',
      label: '常用代数',
      items: [
        { label: 'a/b', title: '分式', tpl: '\\frac{|}{}' },
        { label: '√', title: '平方根', tpl: '\\sqrt{|}' },
        { label: 'ⁿ√', title: 'n 次方根', tpl: '\\sqrt[n]{|}' },
        { label: 'x²', title: '上标/指数', tpl: '^{|}' },
        { label: 'xₙ', title: '下标', tpl: '_{|}' },
        { label: '|x|', title: '绝对值', tpl: '\\left| | \\right|' },
        { label: '( )', title: '自适应括号', tpl: '\\left( | \\right)' },
        { label: '分段 {', title: '分段函数大括号', tpl: '\\begin{cases} | \\\\  \\end{cases}' },
        { label: '方程组', title: '二元方程组', tpl: '\\begin{cases} | =  \\\\  =  \\end{cases}' },
        { label: '×', title: '乘号', tpl: '\\times ' },
        { label: '÷', title: '除号', tpl: '\\div ' },
        { label: '±', title: '正负号', tpl: '\\pm ' },
        { label: '·', title: '点乘', tpl: '\\cdot ' },
      ],
    },
    {
      id: 'func',
      label: '函数集合',
      items: [
        { label: '∈', title: '属于', tpl: '\\in ' },
        { label: '∉', title: '不属于', tpl: '\\notin ' },
        { label: '⊂', title: '真子集', tpl: '\\subset ' },
        { label: '⊆', title: '子集', tpl: '\\subseteq ' },
        { label: '∪', title: '并集', tpl: '\\cup ' },
        { label: '∩', title: '交集', tpl: '\\cap ' },
        { label: '∅', title: '空集', tpl: '\\varnothing ' },
        { label: 'ℝ', title: '实数集', tpl: '\\mathbb{R}' },
        { label: 'ℚ', title: '有理数集', tpl: '\\mathbb{Q}' },
        { label: 'ℤ', title: '整数集', tpl: '\\mathbb{Z}' },
        { label: 'ℕ', title: '自然数集', tpl: '\\mathbb{N}' },
        { label: '∞', title: '无穷大', tpl: '\\infty ' },
        { label: 'π', title: '圆周率', tpl: '\\pi ' },
        { label: 'sin', title: '正弦', tpl: '\\sin |' },
        { label: 'cos', title: '余弦', tpl: '\\cos |' },
        { label: 'tan', title: '正切', tpl: '\\tan |' },
        { label: 'log', title: '对数', tpl: '\\log_{|}' },
        { label: 'ln', title: '自然对数', tpl: '\\ln |' },
        { label: 'lim', title: '极限', tpl: '\\lim_{x \\to |}' },
        { label: '∑', title: '求和', tpl: '\\sum_{i=1}^{|}' },
        { label: '∫', title: '积分', tpl: '\\int_{|}^{}' },
      ],
    },
    {
      id: 'geo',
      label: '比较几何',
      items: [
        { label: '≤', title: '小于等于', tpl: '\\le ' },
        { label: '≥', title: '大于等于', tpl: '\\ge ' },
        { label: '≠', title: '不等于', tpl: '\\ne ' },
        { label: '≈', title: '约等于', tpl: '\\approx ' },
        { label: '∠', title: '角', tpl: '\\angle ' },
        { label: '△', title: '三角形', tpl: '\\triangle ' },
        { label: '⊥', title: '垂直', tpl: '\\perp ' },
        { label: '∥', title: '平行', tpl: '\\parallel ' },
        { label: '≌', title: '全等', tpl: '\\cong ' },
        { label: '∽', title: '相似', tpl: '\\sim ' },
        { label: '°', title: '度数', tpl: '^{\\circ}' },
        { label: '向量', title: '向量箭头', tpl: '\\overrightarrow{|}' },
        { label: '弧', title: '圆弧', tpl: '\\widehat{|}' },
        { label: '∵', title: '因为', tpl: '\\because ' },
        { label: '∴', title: '所以', tpl: '\\therefore ' },
      ],
    },
    {
      id: 'chem',
      label: '化学物理',
      items: [
        { label: '化学式', title: '化学式/方程式', tpl: '\\ce{|}' },
        { label: '→', title: '反应箭头', tpl: '\\rightarrow ' },
        { label: '⇌', title: '可逆反应', tpl: '\\rightleftharpoons ' },
        { label: '条件→', title: '带条件箭头', tpl: '\\xrightarrow{|}' },
        { label: '↑', title: '气体生成', tpl: '\\uparrow ' },
        { label: '↓', title: '沉淀生成', tpl: '\\downarrow ' },
        { label: 'Δ', title: '加热/变化量', tpl: '\\Delta ' },
        { label: 'α', title: 'alpha', tpl: '\\alpha ' },
        { label: 'β', title: 'beta', tpl: '\\beta ' },
        { label: 'γ', title: 'gamma', tpl: '\\gamma ' },
        { label: 'θ', title: 'theta', tpl: '\\theta ' },
        { label: 'λ', title: 'lambda', tpl: '\\lambda ' },
        { label: 'μ', title: 'mu', tpl: '\\mu ' },
        { label: 'ω', title: 'omega', tpl: '\\omega ' },
        { label: 'Ω', title: '电阻单位欧姆', tpl: '\\Omega ' },
        { label: 'ρ', title: '密度/电阻率', tpl: '\\rho ' },
      ],
    },
  ];

  /** 判断光标是否已处于未闭合的 $...$ / $$...$$ 数学环境中 */
  function isCursorInsideMath(text, pos) {
    let inInline = false;
    let inBlock = false;
    for (let i = 0; i < pos; i += 1) {
      const ch = text[i];
      if (ch === '\\') {
        i += 1;
        continue;
      }
      if (ch === '$') {
        if (text[i + 1] === '$') {
          if (!inInline) inBlock = !inBlock;
          i += 1;
        } else if (!inBlock) {
          inInline = !inInline;
        }
      }
    }
    return inInline || inBlock;
  }

  /** 检查是否有未闭合的 $ 分隔符 */
  function hasUnclosedDollar(text) {
    return isCursorInsideMath(text, text.length);
  }

  /** 在光标处插入公式模板（支持选区包裹与智能 $ 自动补齐） */
  function insertFormulaTemplate(textarea, tpl) {
    const val = textarea.value || '';
    const start = textarea.selectionStart ?? val.length;
    const end = textarea.selectionEnd ?? val.length;
    const selected = val.slice(start, end);
    const insideMath = isCursorInsideMath(val, start);

    const pipeIdx = tpl.indexOf('|');
    let body;
    let cursorOffsetInBody;
    if (pipeIdx >= 0) {
      const beforePipe = tpl.slice(0, pipeIdx);
      const afterPipe = tpl.slice(pipeIdx + 1);
      body = beforePipe + selected + afterPipe;
      cursorOffsetInBody = beforePipe.length + selected.length;
    } else {
      body = tpl + selected;
      cursorOffsetInBody = body.length;
    }

    const wrapped = insideMath ? body : `$${body}$`;
    const nextVal = val.slice(0, start) + wrapped + val.slice(end);
    const nextCursor = start + (insideMath ? 0 : 1) + cursorOffsetInBody;

    textarea.value = nextVal;
    textarea.focus();
    try {
      textarea.setSelectionRange(nextCursor, nextCursor);
    } catch {
      // ignore selection error
    }
    textarea.dispatchEvent(new Event('input', { bubbles: true }));
  }

  function mountFormulaToolbar(toolbarEl, textarea) {
    let activeGroupId = FORMULA_GROUPS[0].id;
    const tabsRow = document.createElement('div');
    tabsRow.className = 'formula-tabs';
    const keysRow = document.createElement('div');
    keysRow.className = 'formula-keys';

    const tip = document.createElement('span');
    tip.className = 'formula-tip';
    tip.textContent = '选中文字再点按钮可自动包裹';

    function renderKeys() {
      const group = FORMULA_GROUPS.find((g) => g.id === activeGroupId) || FORMULA_GROUPS[0];
      keysRow.innerHTML = '';
      group.items.forEach((item) => {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'formula-key';
        btn.textContent = item.label;
        btn.title = item.title;
        btn.addEventListener('mousedown', (e) => {
          // 阻止按钮抢走 textarea 焦点以保留精确光标与选区
          e.preventDefault();
        });
        btn.addEventListener('click', () => {
          insertFormulaTemplate(textarea, item.tpl);
        });
        keysRow.appendChild(btn);
      });
    }

    FORMULA_GROUPS.forEach((group) => {
      const tab = document.createElement('button');
      tab.type = 'button';
      tab.className = `formula-tab${group.id === activeGroupId ? ' active' : ''}`;
      tab.textContent = group.label;
      tab.addEventListener('click', () => {
        activeGroupId = group.id;
        tabsRow.querySelectorAll('.formula-tab').forEach((t, idx) => {
          t.classList.toggle('active', FORMULA_GROUPS[idx].id === activeGroupId);
        });
        renderKeys();
      });
      tabsRow.appendChild(tab);
    });
    tabsRow.appendChild(tip);

    toolbarEl.innerHTML = '';
    toolbarEl.appendChild(tabsRow);
    toolbarEl.appendChild(keysRow);
    renderKeys();
  }

  function bindLivePreview(textarea, boxId, statusId, bodyId) {
    const box = $(boxId);
    const statusEl = $(statusId);
    const bodyEl = $(bodyId);
    if (!textarea || !box || !bodyEl) return;

    const toggleBtn = box.querySelector(`[data-toggle-preview="${boxId}"]`);
    if (toggleBtn) {
      toggleBtn.addEventListener('click', () => {
        const collapsed = box.classList.toggle('is-collapsed');
        toggleBtn.textContent = collapsed ? '展开' : '收起';
        toggleBtn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
      });
    }

    let timer = null;
    function updatePreview() {
      const raw = textarea.value || '';
      if (!raw.trim()) {
        box.classList.add('hidden');
        bodyEl.innerHTML = '';
        if (statusEl) {
          statusEl.textContent = '';
          statusEl.classList.remove('is-warn');
        }
        return;
      }
      box.classList.remove('hidden');
      try {
        renderIntoElement(bodyEl, raw);
        const hasKatexErr = !!bodyEl.querySelector('.katex-error');
        const unclosed = hasUnclosedDollar(raw);
        if (statusEl) {
          if (hasKatexErr || unclosed) {
            statusEl.textContent = unclosed ? '提示：存在未闭合的 $ 符号' : '提示：部分公式语法待补全';
            statusEl.classList.add('is-warn');
          } else {
            statusEl.textContent = '实时渲染正常';
            statusEl.classList.remove('is-warn');
          }
        }
      } catch {
        if (statusEl) {
          statusEl.textContent = '提示：公式正在输入中...';
          statusEl.classList.add('is-warn');
        }
      }
    }

    textarea.addEventListener('input', () => {
      clearTimeout(timer);
      timer = setTimeout(updatePreview, 120);
    });
  }

  document.querySelectorAll('.formula-toolbar[data-formula-for]').forEach((bar) => {
    const targetId = bar.getAttribute('data-formula-for');
    const ta = $(targetId);
    if (ta) mountFormulaToolbar(bar, ta);
  });

  bindLivePreview($('directTextInput'), 'directTextPreviewBox', 'directTextPreviewStatus', 'directTextPreviewBody');
  bindLivePreview($('stemTextarea'), 'stemEditPreviewBox', 'stemEditPreviewStatus', 'stemEditPreviewBody');
})();

// ============================================================
// 手机端解题页双悬浮球（考点底部抽屉 + 竖向操作菜单）联动
// ============================================================
(function initMobileSolveControls() {
  const fabsWrap = $('mobileSolveFabs');
  const btnAsideFab = $('btnMobileAsideFab');
  const btnActionsFab = $('btnMobileActionsFab');
  const backdrop = $('mobileOverlayBackdrop');
  const btnCloseAside = $('btnCloseMobileAside');
  const aside = $('solutionAside');
  const actionBar = $('bottomActionBar');
  const solutionRoot = $('solutionRoot');
  const solutionLayout = $('solutionLayout');

  if (!fabsWrap || !btnAsideFab || !btnActionsFab || !backdrop || !aside || !actionBar || !solutionRoot) {
    return;
  }

  let lastFabStateKey = '';
  let isSyncingFabs = false;

  function closeAllMobileOverlays() {
    if (aside.classList.contains('mobile-sheet-open')) aside.classList.remove('mobile-sheet-open');
    if (actionBar.classList.contains('mobile-menu-open')) actionBar.classList.remove('mobile-menu-open');
    if (btnAsideFab.classList.contains('is-open')) btnAsideFab.classList.remove('is-open');
    if (btnActionsFab.classList.contains('is-open')) btnActionsFab.classList.remove('is-open');
    btnAsideFab.setAttribute('aria-expanded', 'false');
    btnActionsFab.setAttribute('aria-expanded', 'false');
    if (!backdrop.classList.contains('hidden')) backdrop.classList.add('hidden');
  }

  function syncMobileFabs() {
    if (isSyncingFabs) return;
    const solveVisible = !solutionRoot.classList.contains('hidden');
    const hasAside = Boolean(solutionLayout && !solutionLayout.classList.contains('aside-empty'));
    const hasActions = !actionBar.classList.contains('hidden');
    const stateKey = `${solveVisible ? 1 : 0}:${hasAside ? 1 : 0}:${hasActions ? 1 : 0}`;
    if (stateKey === lastFabStateKey) return;

    isSyncingFabs = true;
    lastFabStateKey = stateKey;
    try {
      if (!solveVisible || (!hasAside && !hasActions)) {
        if (!fabsWrap.classList.contains('hidden')) fabsWrap.classList.add('hidden');
        closeAllMobileOverlays();
        return;
      }

      fabsWrap.classList.remove('hidden');
      btnAsideFab.classList.toggle('hidden', !hasAside);
      btnActionsFab.classList.toggle('hidden', !hasActions);
      if (!hasAside && aside.classList.contains('mobile-sheet-open')) {
        closeAllMobileOverlays();
      }
      if (!hasActions && actionBar.classList.contains('mobile-menu-open')) {
        closeAllMobileOverlays();
      }
    } finally {
      isSyncingFabs = false;
    }
  }

  btnAsideFab.addEventListener('click', (e) => {
    e.stopPropagation();
    const willOpen = !aside.classList.contains('mobile-sheet-open');
    closeAllMobileOverlays();
    if (willOpen) {
      aside.classList.add('mobile-sheet-open');
      btnAsideFab.classList.add('is-open');
      btnAsideFab.setAttribute('aria-expanded', 'true');
      backdrop.classList.remove('hidden');
    }
  });

  btnActionsFab.addEventListener('click', (e) => {
    e.stopPropagation();
    const willOpen = !actionBar.classList.contains('mobile-menu-open');
    closeAllMobileOverlays();
    if (willOpen) {
      actionBar.classList.add('mobile-menu-open');
      btnActionsFab.classList.add('is-open');
      btnActionsFab.setAttribute('aria-expanded', 'true');
      backdrop.classList.remove('hidden');
    }
  });

  backdrop.addEventListener('click', closeAllMobileOverlays);
  if (btnCloseAside) btnCloseAside.addEventListener('click', closeAllMobileOverlays);

  // 点击竖向菜单里的任意操作按钮后自动收起菜单
  actionBar.addEventListener('click', (e) => {
    if (e.target.closest('button')) {
      closeAllMobileOverlays();
    }
  });

  // 切到其它主视图或窗口拉宽到桌面尺寸时自动收起弹层
  document.querySelectorAll('.nav-view-btn').forEach((btn) => {
    btn.addEventListener('click', closeAllMobileOverlays);
  });
  window.addEventListener('resize', () => {
    if (window.innerWidth > 768) closeAllMobileOverlays();
  });

  const observer = new MutationObserver(syncMobileFabs);
  [solutionRoot, solutionLayout, actionBar].filter(Boolean).forEach((el) => {
    observer.observe(el, { attributes: true, attributeFilter: ['class'] });
  });
  syncMobileFabs();
})();
