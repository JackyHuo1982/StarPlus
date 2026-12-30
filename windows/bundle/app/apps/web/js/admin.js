/**
 * StarPlus 1.0 管理后台主逻辑（原生 ESM）
 * 覆盖六大管理模块：
 * 1) 模型与密钥管理（四角色 vision/coach/diagram/embedding、Mock/Real 切换、密钥脱敏、连通测试）
 * 2) Prompt 插件管理（L1-L5 编辑、预览、发布与回滚）
 * 3) 单步讲解模板（深度拆解 ≤250 字 / 关键点拨 ≤150 字）
 * 4) 公共考点管理（新增/编辑/发布版本，无停用删除按钮）
 * 5) 题库与 DAG 图谱管理（导入/审核发布、知识点与防环先修边）
 * 6) 工单与运行观测（/healthz、index_outbox 积压、整题纠错工单关闭）
 */

import { createSpeechSettings } from './admin_speech.js?v=20261224a';
import { renderStemHtml } from './render.js?v=20261221d';

const $ = (id) => document.getElementById(id);

const MODEL_ROLES = [
  { role: 'vision', title: '视觉感知', desc: '识别题干、图形、学科与题型' },
  { role: 'coach', title: '纯文字求解', desc: '解答文字与公式题，拆解关键步骤' },
  { role: 'diagram', title: '图文求解', desc: '结合原图讲解几何、图表等题目' },
  { role: 'embedding', title: '向量编码', desc: '生成题目和考点向量，换模型后需重建索引' },
];

const PAGE_SIZE = 50;

const state = {
  token: '',
  activeTab: 'models',
  nodes: [],
  loadedTabs: new Set(),
  tabAbortCtrl: null,
  epPage: 1,
  epTotal: 0,
  epQuery: '',
  qPage: 1,
  qTotal: 0,
  qQuery: '',
  qStatus: '',
  qBatchId: '',
  activeIngestBatchId: '',
  ingestPollTimer: null,
  edgePage: 1,
  edgeTotal: 0,
  edgeQuery: '',
  nodeQuery: '',
};

function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function renderPreviewStem(md, maxLen = 120) {
  const raw = String(md || '').trim();
  if (!raw) return '-';
  const truncated = raw.length > maxLen;
  const text = truncated ? `${raw.slice(0, maxLen)}…` : raw;
  return renderStemHtml(text, { streaming: truncated });
}

function toast(msg, type = 'info') {
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.textContent = msg;
  $('toastBox').appendChild(el);
  setTimeout(() => el.remove(), 3500);
}

async function adminFetch(url, opts = {}) {
  const { withMeta = false, asAudio = false, ...fetchOpts } = opts;
  const headers = {
    'X-Admin-Token': state.token,
    Authorization: `Bearer ${state.token}`,
    ...(fetchOpts.body && !(fetchOpts.body instanceof FormData) ? { 'Content-Type': 'application/json' } : {}),
    ...(fetchOpts.headers || {}),
  };
  const resp = await fetch(url, { ...fetchOpts, headers });
  if (resp.status === 401 || resp.status === 403) {
    showLogin('管理会话无效或已过期，请重新登录');
    throw new Error('鉴权失败');
  }
  if (asAudio && resp.ok) {
    const blob = await resp.blob();
    if (!blob.type.startsWith('audio/') || !blob.size) throw new Error('未收到音频');
    return blob;
  }
  const text = await resp.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!resp.ok) {
    const errMsg = data?.detail?.message || data?.detail || data?.message || `HTTP ${resp.status}`;
    throw new Error(String(errMsg));
  }
  if (withMeta) {
    const totalHdr = resp.headers.get('X-Total-Count');
    return { data, total: totalHdr !== null ? Number(totalHdr) : null };
  }
  return data;
}

function isAbortErr(err) {
  return err && (err.name === 'AbortError' || String(err.message || '').toLowerCase().includes('abort'));
}

const speechConfig = createSpeechSettings(adminFetch);

const limitForm = $('solveLimits');
const limitURL = '/api/admin/solve-limits';
const limitKeys = ['text_sec', 'diagram_sec', 'idle_sec', 'thinking_budget'];
let limitDefaults, limitVersion = 0;
function limitsMessage(msg, error = false) {
  $('limitStatus').textContent = msg;
  $('limitStatus').dataset.error = String(error);
}
function fillLimits(values) {
  for (const key of limitKeys) limitForm.elements.namedItem(key).value = values[key] ?? '';
  $('limitIdle').setCustomValidity('');
}
function displayActive(values) {
  const budget = values.thinking_budget == null ? '自动' : values.thinking_budget + ' Token';
  limitsMessage('当前生效 · 纯文本 ' + values.text_sec + ' 秒 · 图文 ' + values.diagram_sec +
    ' 秒 · 连续无数据 ' + values.idle_sec + ' 秒 · 推理预算 ' + budget);
}
async function loadSolveLimits() {
  const version = ++limitVersion;
  $('limitFields').disabled = true;
  $('limitsReload').disabled = true;
  limitsMessage('正在读取…');
  try {
    const {limits, defaults} = await adminFetch(limitURL, {cache:'no-store'});
    if (version !== limitVersion) return;
    limitDefaults = defaults;
    fillLimits(limits);
    displayActive(limits);
    $('limitFields').disabled = false;
  } catch (err) {
    if (version === limitVersion) limitsMessage(err.message, true);
  } finally {
    if (version === limitVersion) $('limitsReload').disabled = false;
  }
}
$('limitsReload').onclick = loadSolveLimits;
$('limitsDefault').onclick = () => {
  fillLimits(limitDefaults);
  limitsMessage('已填入默认值。保存后仅对新发起的求解生效。');
};
limitForm.oninput = () => {
  $('limitIdle').setCustomValidity('');
  limitsMessage('修改尚未保存。保存后仅对新发起的求解生效。');
};
limitForm.onsubmit = async (ev) => {
  ev.preventDefault();
  if ($('limitFields').disabled) return;
  const values = {};
  for (const key of limitKeys) {
    const field = limitForm.elements.namedItem(key);
    values[key] = field.value === '' ? null : field.valueAsNumber;
  }
  if (values.idle_sec > Math.min(values.text_sec, values.diagram_sec)) {
    $('limitIdle').setCustomValidity('连续无数据超时不能超过任一求解总时限');
    $('limitIdle').reportValidity();
    return;
  }
  const version = ++limitVersion;
  $('limitsReload').disabled = $('limitFields').disabled = true;
  try {
    const result = await adminFetch(limitURL, {method:'PUT', body:JSON.stringify(values)});
    if (version !== limitVersion) return;
    fillLimits(result);
    displayActive(result);
    toast('已保存，新发起的求解将使用此配置', 'success');
  } catch (err) {
    if (version === limitVersion) limitsMessage('未确认保存成功，请重新读取。' + err.message, true);
  } finally {
    if (version === limitVersion) $('limitsReload').disabled = $('limitFields').disabled = false;
  }
};


function showLogin(msg = '') {
  state.token = '';
  $('adminTokenInput').value = '';
  speechConfig.reset();
  ++limitVersion;
  $('limitFields').disabled = true;
  $('loginView').classList.remove('hidden');
  $('adminMain').classList.add('hidden');
  $('btnLogout').classList.add('hidden');
  if (msg) toast(msg, 'error');
}

function showAdminMain() {
  $('loginView').classList.add('hidden');
  $('adminMain').classList.remove('hidden');
  $('btnLogout').classList.remove('hidden');
  state.loadedTabs.clear();
  loadTab(state.activeTab, { force: true });
}

// ---------- Tab 切换（已加载过秒切，切换时取消旧 Tab 未完成请求） ----------
function switchTab(tab) {
  if (tab !== 'models') speechConfig.stop();
  if (state.activeTab === tab && state.loadedTabs.has(tab)) return;
  state.activeTab = tab;
  document.querySelectorAll('.tab-btn').forEach((b) => {
    b.classList.toggle('active', b.dataset.tab === tab);
  });
  document.querySelectorAll('.tab-pane').forEach((p) => {
    p.classList.toggle('hidden', p.id !== `tab-${tab}`);
  });
  loadTab(tab, { force: false });
}

function loadTab(tab, { force = false } = {}) {
  if (!force && state.loadedTabs.has(tab)) return;
  if (state.tabAbortCtrl) {
    try { state.tabAbortCtrl.abort(); } catch { /* ignore */ }
  }
  const ctrl = new AbortController();
  state.tabAbortCtrl = ctrl;
  const sig = ctrl.signal;

  const markDone = () => {
    if (!sig.aborted) state.loadedTabs.add(tab);
  };

  switch (tab) {
    case 'learning': import('./learning_admin.js?v=next').then(m=>m.showReport(adminFetch,sig)).catch(()=>toast('学习分析加载失败','error')); break;
    case 'archives': import('./archives.js?v=108').then(m=>m.backups(()=>state.token,sig)).catch(()=>toast('备份模块加载失败','error')); break;
    case 'models': loadModels(sig).then(markDone); speechConfig.load(); loadSolveLimits(); break;
    case 'prompts': loadPrompts(sig).then(markDone); break;
    case 'templates': loadTemplates(sig).then(markDone); break;
    case 'examPoints': loadExamPoints(sig).then(markDone); break;
    case 'questionsGraph': Promise.all([loadQuestions(sig), loadImportBatches(sig), loadGraph(sig)]).then(markDone); break;
    case 'ops': loadOps(sig).then(markDone); break;
    default: break;
  }
}

// ---------- 1. 模型与密钥管理 ----------
async function loadModels(signal) {
  try {
    const data = await adminFetch('/api/admin/models', { signal });
    const list = Array.isArray(data) ? data : (data?.items || data?.models || []);
    const byRole = new Map();
    if (Array.isArray(list)) {
      list.forEach((m) => byRole.set(m.role, m));
    } else if (list && typeof list === 'object') {
      Object.entries(list).forEach(([k, v]) => byRole.set(k, { role: k, ...v }));
    }

    $('modelsGrid').innerHTML = MODEL_ROLES.map(({ role, title, desc }, index) => {
      const cfg = byRole.get(role) || {};
      const providerMode = cfg.provider_mode || cfg.mode || 'mock';
      const rawMasked = cfg.api_key_masked || (cfg.has_api_key ? '********（已配置）' : '未配置');
      const maskedKey = String(rawMasked).replace(/\*{8,}/g, '********');
      return `
        <section class="role-panel" data-role="${role}" aria-labelledby="role-${role}">
          <header class="role-heading">
            <span class="role-number">0${index+1}</span>
            <div><h4 id="role-${role}">${escapeHtml(title)} <small>${role}</small></h4>
              <p>${escapeHtml(desc)}</p></div>
            <span class="pill ${providerMode==='real'?'ok':'warn'}">${providerMode==='real'?'真实调用':'模拟运行'}</span>
          </header>
          <div class="role-inputs">
            <div class="form-row"><label for="${role}-name">模型名称</label>
              <input id="${role}-name" class="m-name" type="text" value="${escapeHtml(cfg.model_name || cfg.model || '')}" spellcheck="false" /></div>
            <div class="form-row"><label for="${role}-mode">运行模式</label>
              <select id="${role}-mode" class="m-mode">
                <option value="mock" ${providerMode==='mock'?'selected':''}>模拟调用</option>
                <option value="real" ${providerMode==='real'?'selected':''}>真实调用</option>
              </select></div>
          </div>
          <div class="form-row"><label for="${role}-base">接口地址</label>
            <input id="${role}-base" class="m-base" type="text" value="${escapeHtml(cfg.base_url || '')}" placeholder="https://api.example.com/v1" spellcheck="false" /></div>
          <div class="form-row"><label for="${role}-key">API 密钥 <span>${escapeHtml(maskedKey)}</span></label>
            <input id="${role}-key" class="m-key" type="password" placeholder="留空保留原密钥" autocomplete="new-password" /></div>
          <div class="role-actions">
            <button type="button" class="btn btn-sm btn-test-model">连通测试</button>
            <button type="button" class="btn btn-primary btn-sm btn-save-model">保存配置</button>
          </div>
        </section>
      `;
    }).join('');

    $('modelsGrid').querySelectorAll('[data-role]').forEach((card) => {
      const role = card.dataset.role;
      card.querySelector('.btn-save-model').addEventListener('click', () => saveModelRole(role, card));
      card.querySelector('.btn-test-model').addEventListener('click', () => testModelRole(role));
    });
  } catch (err) {
    if (!isAbortErr(err)) toast(`加载模型配置失败：${err.message}`, 'error');
  }
}

async function saveModelRole(role, card) {
  const payload = {
    role,
    provider_mode: card.querySelector('.m-mode').value,
    mode: card.querySelector('.m-mode').value,
    model_name: card.querySelector('.m-name').value.trim(),
    base_url: card.querySelector('.m-base').value.trim(),
  };
  const newKey = card.querySelector('.m-key').value.trim();
  if (newKey) payload.api_key = newKey;

  try {
    await adminFetch(`/api/admin/models/${encodeURIComponent(role)}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
    toast(`角色 ${role} 配置已保存`, 'success');
    loadModels();
  } catch {
    // 兼容 POST /api/admin/models
    try {
      await adminFetch('/api/admin/models', {
        method: 'POST',
        body: JSON.stringify(payload),
      });
      toast(`角色 ${role} 配置已保存`, 'success');
      loadModels();
    } catch (err2) {
      toast(`保存失败：${err2.message}`, 'error');
    }
  }
}

async function testModelRole(role) {
  try {
    const res = await adminFetch(`/api/admin/models/${encodeURIComponent(role)}/test`, {
      method: 'POST',
    });
    const ok = res?.ok !== false;
    toast(`${role} 连通测试${ok ? '通过' : '失败'}：${res?.message || 'OK'}`, ok ? 'success' : 'error');
  } catch (err) {
    toast(`${role} 连通测试失败：${err.message}`, 'error');
  }
}

// ---------- 2. Prompt 插件管理 ----------
async function loadPrompts(signal) {
  const layer = $('promptLayerFilter').value;
  try {
    const url = layer ? `/api/admin/prompts?layer=${encodeURIComponent(layer)}` : '/api/admin/prompts';
    const data = await adminFetch(url, { signal });
    const items = Array.isArray(data) ? data : (data?.items || data?.prompts || []);
    const tbody = $('promptsTableBody');
    if (items.length === 0) {
      tbody.innerHTML = '<tr><td colspan="5" style="color:#64748b;">暂无插件数据</td></tr>';
      return;
    }
    tbody.innerHTML = items.map((p) => {
      const id = p.id || p.key || p.plugin_key;
      return `
        <tr>
          <td><span class="pill">${escapeHtml(p.layer || '-')}</span></td>
          <td class="mono">${escapeHtml(p.key || p.plugin_key || '-')}</td>
          <td>v${escapeHtml(String(p.version ?? 1))}</td>
          <td><span class="pill ${p.status === 'published' ? 'ok' : 'warn'}">${escapeHtml(p.status || 'published')}</span></td>
          <td style="display:flex;gap:6px;">
            <button type="button" class="btn btn-sm btn-edit-prompt"
              data-layer="${escapeHtml(p.layer || 'L1')}"
              data-key="${escapeHtml(p.key || p.plugin_key || '')}"
              data-content="${escapeHtml(p.content || '')}">编辑</button>
            <button type="button" class="btn btn-sm btn-rollback-prompt" data-id="${escapeHtml(String(id))}">回滚上一版</button>
          </td>
        </tr>
      `;
    }).join('');

    tbody.querySelectorAll('.btn-edit-prompt').forEach((btn) => {
      btn.addEventListener('click', () => {
        $('promptLayer').value = btn.dataset.layer;
        $('promptKey').value = btn.dataset.key;
        $('promptContent').value = btn.dataset.content;
      });
    });
    tbody.querySelectorAll('.btn-rollback-prompt').forEach((btn) => {
      btn.addEventListener('click', async () => {
        try {
          await adminFetch(`/api/admin/prompts/${encodeURIComponent(btn.dataset.id)}/rollback`, { method: 'POST' });
          toast('已回滚至上一发布版本', 'success');
          loadPrompts();
        } catch (err) {
          toast(`回滚失败：${err.message}`, 'error');
        }
      });
    });
  } catch (err) {
    if (!isAbortErr(err)) toast(`加载 Prompt 插件失败：${err.message}`, 'error');
  }
}

async function savePromptPlugin() {
  const payload = {
    layer: $('promptLayer').value,
    key: $('promptKey').value.trim(),
    content: $('promptContent').value,
    publish: true,
  };
  if (!payload.key || !payload.content.trim()) {
    toast('请填写插件键与规则正文', 'error');
    return;
  }
  try {
    await adminFetch('/api/admin/prompts', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    toast(`Prompt 插件 ${payload.layer}:${payload.key} 已发布`, 'success');
    loadPrompts();
  } catch (err) {
    toast(`发布失败：${err.message}`, 'error');
  }
}

async function previewPromptCompile() {
  const payload = {
    layer: $('promptLayer').value,
    key: $('promptKey').value.trim(),
    content: $('promptContent').value,
    subject: 'math',
    grade: 'junior_high',
    question_type: 'equation',
  };
  $('promptPreviewWrap').classList.remove('hidden');
  try {
    const res = await adminFetch('/api/admin/prompts/preview', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    $('promptPreviewBox').textContent =
      typeof res === 'string' ? res : JSON.stringify(res, null, 2);
  } catch {
    $('promptPreviewBox').textContent = `[本地静态预览 ${payload.layer}:${payload.key}]\n\n${payload.content}`;
  }
}

// ---------- 3. 单步讲解模板 ----------
async function loadTemplates(signal) {
  try {
    const data = await adminFetch('/api/admin/step-templates', { signal });
    const items = Array.isArray(data) ? data : (data?.items || data?.templates || []);
    const map = new Map();
    if (Array.isArray(items)) {
      items.forEach((t) => map.set(t.level, t));
    } else if (items && typeof items === 'object') {
      Object.entries(items).forEach(([k, v]) => map.set(k, v));
    }

    const lost = map.get('completely_lost') || {};
    const conf = map.get('slightly_confused') || {};
    $('tplLostMaxChars').value = lost.max_chars ?? 250;
    $('tplLostPrompt').value = lost.prompt || lost.content || '';
    $('tplConfusedMaxChars').value = conf.max_chars ?? 150;
    $('tplConfusedPrompt').value = conf.prompt || conf.content || '';
  } catch (err) {
    if (!isAbortErr(err)) toast(`加载单步模板失败：${err.message}`, 'error');
  }
}

async function saveStepTemplate(level) {
  const isLost = level === 'completely_lost';
  const maxChars = Number($(isLost ? 'tplLostMaxChars' : 'tplConfusedMaxChars').value);
  const prompt = $(isLost ? 'tplLostPrompt' : 'tplConfusedPrompt').value.trim();
  if (!prompt) {
    toast('模板正文不能为空', 'error');
    return;
  }
  try {
    await adminFetch('/api/admin/step-templates', {
      method: 'POST',
      body: JSON.stringify({ level, max_chars: maxChars, prompt, content: prompt }),
    });
    toast(`模板 ${level} 已发布`, 'success');
    loadTemplates();
  } catch (err) {
    toast(`发布失败：${err.message}`, 'error');
  }
}

// ---------- 4. 公共考点管理（分页 50 条/页 + 搜索，严格无停用/删除按钮） ----------
function updatePagerUI(infoId, prevId, nextId, page, total) {
  const totalPages = Math.max(1, Math.ceil((total || 0) / PAGE_SIZE));
  const info = $(infoId);
  if (info) info.textContent = `共 ${total} 条 · 第 ${page} / ${totalPages} 页`;
  const prev = $(prevId);
  const next = $(nextId);
  if (prev) prev.disabled = page <= 1;
  if (next) next.disabled = page >= totalPages;
}

async function loadExamPoints(signal) {
  try {
    const params = new URLSearchParams({
      limit: String(PAGE_SIZE),
      offset: String((state.epPage - 1) * PAGE_SIZE),
    });
    if (state.epQuery) params.set('q', state.epQuery);
    const { data, total } = await adminFetch(`/api/admin/exam-points?${params.toString()}`, { signal, withMeta: true });
    const items = Array.isArray(data) ? data : (data?.items || data?.exam_points || []);
    state.epTotal = total ?? items.length;
    updatePagerUI('epPageInfo', 'epPagePrev', 'epPageNext', state.epPage, state.epTotal);

    const tbody = $('examPointsTableBody');
    if (items.length === 0) {
      tbody.innerHTML = '<tr><td colspan="7" style="color:#64748b;">暂无匹配公共考点</td></tr>';
      return;
    }
    tbody.innerHTML = items.map((ep) => {
      const tips = Array.isArray(ep.general_tips) ? ep.general_tips : [];
      const pitfalls = Array.isArray(ep.common_pitfalls) ? ep.common_pitfalls : [];
      return `
        <tr>
          <td class="mono">${escapeHtml(ep.code)}</td>
          <td><strong>${escapeHtml(ep.name)}</strong></td>
          <td>${escapeHtml(ep.subject)} / ${escapeHtml(ep.grade_level || ep.grade || '-')}</td>
          <td>${tips.map((t) => `<div>• ${renderStemHtml(t)}</div>`).join('') || '-'}</td>
          <td>${pitfalls.map((p) => `<div>• ${renderStemHtml(p)}</div>`).join('') || '-'}</td>
          <td>v${escapeHtml(String(ep.content_version ?? 1))}</td>
          <td>
            <button type="button" class="btn btn-sm btn-edit-ep"
              data-code="${escapeHtml(ep.code)}"
              data-name="${escapeHtml(ep.name)}"
              data-subject="${escapeHtml(ep.subject || 'math')}"
              data-grade="${escapeHtml(ep.grade_level || 'junior_high')}"
              data-tips="${escapeHtml(tips.join('\n'))}"
              data-pitfalls="${escapeHtml(pitfalls.join('\n'))}">编辑升级</button>
          </td>
        </tr>
      `;
    }).join('');

    tbody.querySelectorAll('.btn-edit-ep').forEach((btn) => {
      btn.addEventListener('click', () => {
        $('epCode').value = btn.dataset.code;
        $('epName').value = btn.dataset.name;
        $('epSubject').value = btn.dataset.subject;
        $('epGrade').value = btn.dataset.grade;
        $('epTips').value = btn.dataset.tips;
        $('epPitfalls').value = btn.dataset.pitfalls;
        window.scrollTo({ top: 0, behavior: 'smooth' });
      });
    });
  } catch (err) {
    if (!isAbortErr(err)) toast(`加载考点失败：${err.message}`, 'error');
  }
}

async function saveExamPoint() {
  const code = $('epCode').value.trim();
  const name = $('epName').value.trim();
  if (!code || !name) {
    toast('请填写考点编码与名称', 'error');
    return;
  }
  const splitLines = (s) => s.split(/\r?\n/).map((x) => x.trim()).filter(Boolean);
  const payload = {
    code,
    name,
    subject: $('epSubject').value,
    grade_level: $('epGrade').value,
    general_tips: splitLines($('epTips').value),
    common_pitfalls: splitLines($('epPitfalls').value),
  };
  try {
    await adminFetch('/api/admin/exam-points', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    toast(`考点 ${code} 已发布新版本`, 'success');
    loadExamPoints();
  } catch (err) {
    toast(`考点保存失败：${err.message}`, 'error');
  }
}

// ---------- 5. 题库与 DAG 图谱（分页 50 条/页 + 批量表格导入与审核 + 按需检索） ----------
async function downloadImportTemplate(format) {
  try {
    const resp = await fetch(`/api/admin/questions/import-template?format=${encodeURIComponent(format)}`, {
      headers: {
        'X-Admin-Token': state.token,
        Authorization: `Bearer ${state.token}`,
      },
    });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = format === 'csv' ? 'starplus_questions_template.csv' : 'starplus_questions_template.xlsx';
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    toast(`已下载 ${format.toUpperCase()} 导入模板`, 'success');
  } catch (err) {
    toast(`下载模板失败：${err.message}`, 'error');
  }
}

async function loadImportBatches(signal) {
  const sel = $('qBatchFilter');
  if (!sel) return;
  try {
    const batches = await adminFetch('/api/admin/questions/import-batches?limit=20', { signal });
    const list = Array.isArray(batches) ? batches : [];
    const cur = state.qBatchId || sel.value || '';
    sel.innerHTML = '<option value="">全部导入批次</option>' + list.map((b) => {
      const ts = b.created_at ? b.created_at.slice(5, 16).replace('T', ' ') : '';
      const label = `[${b.source_type}] ${b.source_ref.slice(0, 18)} (${b.imported_count}题 · ${ts})`;
      return `<option value="${escapeHtml(b.id)}">${escapeHtml(label)}</option>`;
    }).join('');
    if (cur) sel.value = cur;
  } catch (err) {
    if (!isAbortErr(err)) console.warn('loadImportBatches failed:', err);
  }
}

async function runBatchImport(dryRun) {
  const fileInput = $('batchImportFile');
  const file = fileInput?.files?.[0];
  if (!file) {
    toast('请先选择 .xlsx / .csv / .jsonl 文件', 'error');
    return;
  }
  const previewBox = $('batchImportPreview');
  const btnCommit = $('btnBatchCommitImport');
  const fd = new FormData();
  fd.append('file', file);
  fd.append('dry_run', dryRun ? 'true' : 'false');

  try {
    if (previewBox) {
      previewBox.classList.remove('hidden');
      previewBox.innerHTML = `<div style="color:#475569;">${dryRun ? '正在预检并去重校验...' : '正在批量写入草稿箱...'}</div>`;
    }
    const res = await adminFetch('/api/admin/questions/batch-import', { method: 'POST', body: fd });
    const errsHtml = (res.errors || []).length
      ? `<details style="margin-top:8px;"><summary style="cursor:pointer;color:#b91c1c;">查看 ${res.errors.length} 条格式错误样本</summary><ul style="margin:6px 0 0;padding-left:18px;color:#b91c1c;">${res.errors.map((e) => `<li>${escapeHtml(e)}</li>`).join('')}</ul></details>`
      : '';
    const rowsHtml = (res.preview_rows || []).length
      ? `<div style="margin-top:8px;max-height:180px;overflow:auto;border:1px solid #e2e8f0;border-radius:8px;background:#fff;"><table><thead><tr><th>行号</th><th>学科/学段</th><th>题型/难度</th><th>题干预览</th><th>来源</th></tr></thead><tbody>${res.preview_rows.map((r) => `<tr><td>${r.row_no}</td><td>${escapeHtml(r.subject)} / ${escapeHtml(r.grade_level)}</td><td>${escapeHtml(r.question_type)} · L${r.difficulty}</td><td>${escapeHtml(r.stem_preview)}</td><td>${escapeHtml(r.source_note || '-')}</td></tr>`).join('')}</tbody></table></div>`
      : '';

    if (previewBox) {
      previewBox.innerHTML = `
        <div style="display:flex;gap:14px;flex-wrap:wrap;padding:8px 12px;border-radius:8px;background:#fff;border:1px solid #dbeafe;">
          <span>总计：<strong>${res.total_rows}</strong> 行</span>
          <span style="color:#15803d;">${dryRun ? '可导入' : '已入草稿'}：<strong>${dryRun ? res.valid_count : res.imported_count}</strong> 题</span>
          <span style="color:#b45309;">精确重复跳过：<strong>${res.duplicate_exact_count}</strong> 题</span>
          <span style="color:#b91c1c;">格式错误：<strong>${res.invalid_count}</strong> 行</span>
        </div>
        ${errsHtml}
        ${rowsHtml}
      `;
    }

    if (dryRun) {
      if (btnCommit) btnCommit.disabled = !(res.valid_count > 0);
      toast(`预检完成：可导入 ${res.valid_count} 题，重复跳过 ${res.duplicate_exact_count} 题`, res.valid_count > 0 ? 'success' : 'info');
    } else {
      if (btnCommit) btnCommit.disabled = true;
      toast(`已成功导入 ${res.imported_count} 道草稿题！`, 'success');
      await loadImportBatches();
      if (res.batch_id) {
        state.qBatchId = res.batch_id;
        state.qStatus = 'draft';
        state.qPage = 1;
        if ($('qBatchFilter')) $('qBatchFilter').value = res.batch_id;
        if ($('qStatusFilter')) $('qStatusFilter').value = 'draft';
      }
      await loadQuestions();
    }
  } catch (err) {
    if (previewBox) previewBox.innerHTML = `<div style="color:#b91c1c;">操作失败：${escapeHtml(err.message)}</div>`;
    toast(`批量导入失败：${err.message}`, 'error');
  }
}

function getSelectedQuestionIds() {
  return Array.from(document.querySelectorAll('#questionsTableBody .q-row-check:checked')).map((el) => el.value);
}

async function batchPublishSelected() {
  const ids = getSelectedQuestionIds();
  if (!ids.length) {
    toast('请先勾选需要审核发布的题目', 'error');
    return;
  }
  try {
    const res = await adminFetch('/api/admin/questions/batch-publish', {
      method: 'POST',
      body: JSON.stringify({ question_ids: ids }),
    });
    toast(`已批量审核发布 ${res.published_count} 道题目`, 'success');
    loadQuestions();
  } catch (err) {
    toast(`批量发布失败：${err.message}`, 'error');
  }
}

async function batchPublishScope() {
  const payload = state.qBatchId
    ? { import_batch_id: state.qBatchId }
    : { publish_all_drafts: true };
  const scopeDesc = state.qBatchId ? '当前选定导入批次下的全部草稿' : '题库中全部未发布草稿';
  if (!window.confirm(`确认一键审核发布「${scopeDesc}」并同步索引吗？`)) return;
  try {
    const res = await adminFetch('/api/admin/questions/batch-publish', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    toast(`已批量审核发布 ${res.published_count} 道题目`, 'success');
    loadQuestions();
  } catch (err) {
    toast(`批量发布失败：${err.message}`, 'error');
  }
}

async function startAiIngest() {
  const source_type = $('aiSourceType')?.value || 'huggingface';
  const source_url = ($('aiSourceUrl')?.value || '').trim();
  if (!source_url) {
    toast('请填写公开题库链接或 HuggingFace 数据集名', 'error');
    return;
  }
  const payload = {
    source_type,
    source_url,
    default_subject: $('aiDefaultSubject')?.value || 'math',
    default_grade: $('aiDefaultGrade')?.value || 'high_school',
    max_items: Math.max(1, Math.min(300, Number($('aiMaxItems')?.value || 30))),
    dedup_threshold: Math.max(0.75, Math.min(0.99, Number($('aiDedupThreshold')?.value || 0.94))),
    use_ai_clean: !!$('aiUseClean')?.checked,
    skip_semantic_dup: !!$('aiSkipSemanticDup')?.checked,
    auto_fill_solution: true,
  };
  try {
    const btnStart = $('btnStartAiIngest');
    if (btnStart) btnStart.disabled = true;
    const res = await adminFetch('/api/admin/questions/ai-ingest', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    state.activeIngestBatchId = res.batch_id;
    toast('已启动后台 AI 采集清洗任务，正在实时拉取...', 'success');
    if ($('btnCancelAiIngest')) $('btnCancelAiIngest').classList.remove('hidden');
    pollAiIngestBatch(res.batch_id);
  } catch (err) {
    if ($('btnStartAiIngest')) $('btnStartAiIngest').disabled = false;
    const box = $('aiIngestStatusBox');
    if (box) {
      box.classList.remove('hidden');
      box.innerHTML = `<div style="color:#b91c1c;">启动失败：${escapeHtml(err.message)}</div>`;
    }
    toast(`启动采集失败：${err.message}`, 'error');
  }
}

async function cancelAiIngest() {
  if (!state.activeIngestBatchId) return;
  try {
    await adminFetch(`/api/admin/questions/import-batches/${encodeURIComponent(state.activeIngestBatchId)}/cancel`, { method: 'POST' });
    toast('已发送停止采集指令，正在安全收尾...', 'info');
  } catch (err) {
    toast(`停止采集失败：${err.message}`, 'error');
  }
}

function renderAiIngestProgress(b) {
  const box = $('aiIngestStatusBox');
  if (!box) return;
  box.classList.remove('hidden');
  const statusMap = {
    pending: '排队中',
    running: '采集中...',
    completed: '已完成',
    failed: '已中止/失败',
    cancelled: '已手动停止',
  };
  const processed = (b.imported_count || 0) + (b.duplicate_exact_count || 0) + (b.duplicate_semantic_count || 0) + (b.failed_count || 0);
  const pct = b.total_fetched > 0 ? Math.min(100, Math.round((processed / b.total_fetched) * 100)) : (b.status === 'running' ? 12 : 100);
  const errsHtml = (b.error_samples || []).length
    ? `<details style="margin-top:8px;"><summary style="cursor:pointer;color:#b91c1c;">查看 ${b.error_samples.length} 条异常/提示</summary><ul style="margin:6px 0 0;padding-left:18px;color:#b91c1c;">${b.error_samples.map((e) => `<li>${escapeHtml(e)}</li>`).join('')}</ul></details>`
    : '';
  const doneActions = b.status !== 'running' && b.imported_count > 0
    ? `<div style="margin-top:8px;display:flex;gap:8px;"><button type="button" id="btnViewIngestDrafts" class="btn btn-primary btn-sm">👀 查看本批草稿 (${b.imported_count} 题)</button></div>`
    : '';

  box.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
      <span><strong>状态：</strong><span class="pill ${b.status === 'completed' ? 'ok' : (b.status === 'failed' ? 'warn' : '')}">${escapeHtml(statusMap[b.status] || b.status)}</span> · <span class="mono" style="font-size:12px;">${escapeHtml(b.source_ref || '')}</span></span>
      <span style="color:#475569;">进度 ${processed} / ${b.total_fetched || '?'} (${pct}%)</span>
    </div>
    <div style="height:6px;border-radius:999px;background:#e2e8f0;overflow:hidden;margin:8px 0;">
      <div style="height:100%;width:${pct}%;background:${b.status === 'failed' ? '#ef4444' : '#3b82f6'};transition:width .25s ease;"></div>
    </div>
    <div style="display:flex;gap:14px;flex-wrap:wrap;">
      <span>抓取：<strong>${b.total_fetched}</strong></span>
      <span style="color:#15803d;">已入草稿：<strong>${b.imported_count}</strong></span>
      <span style="color:#b45309;">精确去重：<strong>${b.duplicate_exact_count}</strong></span>
      <span style="color:#7c3aed;">语义去重：<strong>${b.duplicate_semantic_count}</strong></span>
      <span style="color:#b91c1c;">失败：<strong>${b.failed_count}</strong></span>
    </div>
    ${doneActions}
    ${errsHtml}
  `;

  const viewBtn = $('btnViewIngestDrafts');
  if (viewBtn) {
    viewBtn.addEventListener('click', async () => {
      await loadImportBatches();
      state.qBatchId = b.id;
      state.qStatus = 'draft';
      state.qPage = 1;
      if ($('qBatchFilter')) $('qBatchFilter').value = b.id;
      if ($('qStatusFilter')) $('qStatusFilter').value = 'draft';
      await loadQuestions();
    });
  }
}

async function pollAiIngestBatch(batchId) {
  if (state.ingestPollTimer) {
    clearTimeout(state.ingestPollTimer);
    state.ingestPollTimer = null;
  }
  try {
    const detail = await adminFetch(`/api/admin/questions/import-batches/${encodeURIComponent(batchId)}`);
    renderAiIngestProgress(detail);
    if (detail.status === 'running' || detail.status === 'pending') {
      state.ingestPollTimer = setTimeout(() => pollAiIngestBatch(batchId), 2000);
    } else {
      state.activeIngestBatchId = '';
      if ($('btnStartAiIngest')) $('btnStartAiIngest').disabled = false;
      if ($('btnCancelAiIngest')) $('btnCancelAiIngest').classList.add('hidden');
      await loadImportBatches();
      if (detail.imported_count > 0) {
        toast(`AI 采集完成：共入草稿 ${detail.imported_count} 题（精确去重 ${detail.duplicate_exact_count}，语义去重 ${detail.duplicate_semantic_count}）`, 'success');
      }
    }
  } catch (err) {
    if (!isAbortErr(err)) toast(`查询采集进度失败：${err.message}`, 'error');
    if ($('btnStartAiIngest')) $('btnStartAiIngest').disabled = false;
  }
}

async function batchDeleteDrafts() {
  const ids = getSelectedQuestionIds();
  let payload;
  let desc;
  if (ids.length) {
    payload = { question_ids: ids };
    desc = `已勾选的 ${ids.length} 道题目中的未发布草稿`;
  } else if (state.qBatchId) {
    payload = { import_batch_id: state.qBatchId };
    desc = '当前选定导入批次下的全部未发布草稿';
  } else {
    toast('请先勾选要删除的草稿，或在下拉框中选择一个导入批次', 'error');
    return;
  }
  if (!window.confirm(`确认删除「${desc}」？（仅删草稿，绝不影响已发布题目）`)) return;
  try {
    const res = await adminFetch('/api/admin/questions/batch-delete-drafts', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    toast(`已删除 ${res.deleted_count} 道草稿`, 'success');
    loadQuestions();
  } catch (err) {
    toast(`删除草稿失败：${err.message}`, 'error');
  }
}

async function loadQuestions(signal) {
  try {
    const params = new URLSearchParams({
      limit: String(PAGE_SIZE),
      offset: String((state.qPage - 1) * PAGE_SIZE),
    });
    if (state.qQuery) params.set('q', state.qQuery);
    if (state.qStatus) params.set('publish_status', state.qStatus);
    if (state.qBatchId) params.set('import_batch_id', state.qBatchId);
    const { data, total } = await adminFetch(`/api/admin/questions?${params.toString()}`, { signal, withMeta: true });
    const items = Array.isArray(data) ? data : (data?.items || data?.questions || []);
    state.qTotal = total ?? items.length;
    updatePagerUI('qPageInfo', 'qPagePrev', 'qPageNext', state.qPage, state.qTotal);
    if ($('qSelectAll')) $('qSelectAll').checked = false;

    const tbody = $('questionsTableBody');
    if (items.length === 0) {
      tbody.innerHTML = '<tr><td colspan="6" style="color:#64748b;">暂无匹配题库数据</td></tr>';
      return;
    }
    tbody.innerHTML = items.map((q) => `
      <tr>
        <td><input type="checkbox" class="q-row-check" value="${escapeHtml(String(q.id))}" /></td>
        <td>
          ${renderPreviewStem(q.stem_md, 120)}
          ${q.source_note ? `<div style="font-size:11.5px;color:#64748b;margin-top:2px;">来源：${escapeHtml(q.source_note)}</div>` : ''}
        </td>
        <td>${escapeHtml(q.subject)} / ${escapeHtml(q.grade_level || '-')}</td>
        <td><span class="pill ${q.publish_status === 'published' ? 'ok' : 'warn'}">${escapeHtml(q.publish_status || 'draft')}</span></td>
        <td><span class="pill">${escapeHtml(q.vector_sync_status || 'pending')}</span></td>
        <td>
          ${q.publish_status !== 'published'
            ? `<button type="button" class="btn btn-primary btn-sm btn-pub-q" data-id="${escapeHtml(String(q.id))}">审核发布</button>`
            : '<span style="color:#15803d;font-size:12px;">已发布</span>'}
        </td>
      </tr>
    `).join('');

    tbody.querySelectorAll('.btn-pub-q').forEach((btn) => {
      btn.addEventListener('click', async () => {
        try {
          await adminFetch(`/api/admin/questions/${encodeURIComponent(btn.dataset.id)}/publish`, { method: 'POST' });
          toast('题目已审核发布并写入索引发件箱', 'success');
          loadQuestions();
        } catch (err) {
          toast(`发布失败：${err.message}`, 'error');
        }
      });
    });
  } catch (err) {
    if (!isAbortErr(err)) toast(`加载题库失败：${err.message}`, 'error');
  }
}

async function createQuestion() {
  const stem_md = $('qStem').value.trim();
  const answer_md = $('qAnswer').value.trim();
  const solution_md = $('qSolution').value.trim();
  if (!stem_md) {
    toast('题干不能为空', 'error');
    return;
  }
  try {
    await adminFetch('/api/admin/questions', {
      method: 'POST',
      body: JSON.stringify({
        subject: $('qSubject').value,
        grade_level: $('qGrade').value,
        question_type: $('qType').value.trim() || 'equation',
        stem_md,
        answer_md: answer_md || '略',
        solution_md: solution_md || '略',
      }),
    });
    $('qStem').value = '';
    $('qAnswer').value = '';
    $('qSolution').value = '';
    toast('题目已导入草稿', 'success');
    loadQuestions();
  } catch (err) {
    toast(`导入失败：${err.message}`, 'error');
  }
}

async function loadGraphNodes(signal) {
  try {
    const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: '0' });
    if (state.nodeQuery) params.set('q', state.nodeQuery);
    const { data } = await adminFetch(`/api/admin/graph/nodes?${params.toString()}`, { signal, withMeta: true });
    const nodes = Array.isArray(data) ? data : (data?.items || data?.nodes || []);
    state.nodes = nodes;
    const optionsHtml = nodes.map((n) => `<option value="${escapeHtml(String(n.id))}">${escapeHtml(n.code)} · ${escapeHtml(n.name)}</option>`).join('');
    $('edgeSource').innerHTML = optionsHtml || '<option value="">无匹配节点</option>';
    $('edgeTarget').innerHTML = optionsHtml || '<option value="">无匹配节点</option>';
  } catch (err) {
    if (!isAbortErr(err)) toast(`加载节点候选失败：${err.message}`, 'error');
  }
}

async function loadGraphEdges(signal) {
  try {
    const params = new URLSearchParams({
      limit: String(PAGE_SIZE),
      offset: String((state.edgePage - 1) * PAGE_SIZE),
    });
    if (state.edgeQuery) params.set('q', state.edgeQuery);
    const { data, total } = await adminFetch(`/api/admin/graph/edges?${params.toString()}`, { signal, withMeta: true });
    const edges = Array.isArray(data) ? data : (data?.items || data?.edges || []);
    state.edgeTotal = total ?? edges.length;
    updatePagerUI('edgePageInfo', 'edgePagePrev', 'edgePageNext', state.edgePage, state.edgeTotal);

    const tbody = $('graphEdgesBody');
    if (edges.length === 0) {
      tbody.innerHTML = '<tr><td colspan="3" style="color:#64748b;">暂无匹配知识点关系边</td></tr>';
      return;
    }
    tbody.innerHTML = edges.map((e) => {
      const sLabel = e.source_code ? `${e.source_code} · ${e.source_name || ''}` : String(e.source_id);
      const tLabel = e.target_code ? `${e.target_code} · ${e.target_name || ''}` : String(e.target_id);
      return `
        <tr>
          <td>${escapeHtml(sLabel)}</td>
          <td><span class="pill ${e.relation_type === 'PREREQUISITE' ? 'ok' : ''}">${escapeHtml(e.relation_type || 'PREREQUISITE')}</span></td>
          <td>${escapeHtml(tLabel)}</td>
        </tr>
      `;
    }).join('');
  } catch (err) {
    if (!isAbortErr(err)) toast(`加载图谱关系失败：${err.message}`, 'error');
  }
}

async function loadGraph(signal) {
  await Promise.all([loadGraphNodes(signal), loadGraphEdges(signal)]);
}

async function createNode() {
  const code = $('nodeCode').value.trim();
  const name = $('nodeName').value.trim();
  if (!code || !name) {
    toast('请填写节点编码和名称', 'error');
    return;
  }
  try {
    await adminFetch('/api/admin/graph/nodes', {
      method: 'POST',
      body: JSON.stringify({
        code,
        name,
        subject: $('nodeSubject').value,
        grade_level: 'junior_high',
      }),
    });
    $('nodeCode').value = '';
    $('nodeName').value = '';
    toast('知识点节点已创建', 'success');
    loadGraph();
  } catch (err) {
    toast(`创建节点失败：${err.message}`, 'error');
  }
}

async function createEdge() {
  const source_id = $('edgeSource').value;
  const target_id = $('edgeTarget').value;
  const relation_type = $('edgeType').value;
  if (!source_id || !target_id) {
    toast('请先选择源节点与目标节点', 'error');
    return;
  }
  try {
    await adminFetch('/api/admin/graph/edges', {
      method: 'POST',
      body: JSON.stringify({ source_id, target_id, relation_type }),
    });
    toast('图谱关系边已添加', 'success');
    loadGraph();
  } catch (err) {
    toast(`添加失败（可能触发防环拦截）：${err.message}`, 'error');
  }
}

// ---------- 6. 工单与运行观测 ----------
async function loadOps(signal) {
  try {
    const [health, overview, ticketsData] = await Promise.all([
      fetch('/healthz', { signal }).then((r) => r.json()).catch(() => ({ status: 'unreachable' })),
      adminFetch('/api/admin/overview', { signal }).catch(() => ({})),
      adminFetch('/api/admin/feedback', { signal }).catch(() => []),
    ]);

    const outboxPending = overview?.index_outbox_pending ?? overview?.outbox_pending ?? 0;
    const totalRuns = overview?.total_runs ?? overview?.solve_runs_count ?? '-';
    const openTickets = overview?.open_tickets ?? '-';

    $('healthStatsGrid').innerHTML = `
      <div class="stat-card">
        <div class="stat-label">/healthz 服务状态</div>
        <div class="stat-value">${escapeHtml(health?.status || 'ok')}</div>
        <div style="font-size:12px;color:#64748b;margin-top:4px;">DB: ${escapeHtml(health?.db_backend || health?.database || 'postgresql')} · pgvector: ${escapeHtml(String(health?.pgvector ?? 'ok'))}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">index_outbox 待同步积压</div>
        <div class="stat-value">${escapeHtml(String(outboxPending))}</div>
        <div style="font-size:12px;color:#64748b;margin-top:4px;">事务发件箱待处理条数</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">累计解题轮次</div>
        <div class="stat-value">${escapeHtml(String(totalRuns))}</div>
        <div style="font-size:12px;color:#64748b;margin-top:4px;">Redis: ${escapeHtml(String(health?.redis ?? 'ok'))}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">未关闭纠错工单</div>
        <div class="stat-value">${escapeHtml(String(openTickets))}</div>
        <div style="font-size:12px;color:#64748b;margin-top:4px;">与四级步骤自评分表隔离</div>
      </div>
    `;

    const allTickets = Array.isArray(ticketsData) ? ticketsData : (ticketsData?.items || ticketsData?.tickets || []);
    const filter = $('ticketStatusFilter').value;
    const filtered = filter === 'open'
      ? allTickets.filter((t) => !t.closed && t.status !== 'closed')
      : allTickets;

    const tbody = $('ticketsTableBody');
    if (filtered.length === 0) {
      tbody.innerHTML = '<tr><td colspan="6" style="color:#64748b;">暂无符合条件的纠错工单</td></tr>';
    } else {
      tbody.innerHTML = filtered.map((t) => {
        const id = t.id || t.ticket_id;
        const isClosed = Boolean(t.closed) || t.status === 'closed';
        return `
          <tr>
            <td class="mono">${escapeHtml(String(id).slice(0, 12))}</td>
            <td class="mono">${escapeHtml(String(t.solve_id || '-').slice(0, 12))}</td>
            <td>${escapeHtml(t.category || '-')}</td>
            <td>${escapeHtml(t.detail || t.message || '-')}</td>
            <td><span class="pill ${isClosed ? 'ok' : 'warn'}">${isClosed ? '已关闭' : '待处理'}</span></td>
            <td>
              ${!isClosed
                ? `<button type="button" class="btn btn-sm btn-close-ticket" data-id="${escapeHtml(String(id))}">标记已处理</button>`
                : '<span style="color:#64748b;font-size:12px;">-</span>'}
            </td>
          </tr>
        `;
      }).join('');

      tbody.querySelectorAll('.btn-close-ticket').forEach((btn) => {
        btn.addEventListener('click', async () => {
          try {
            await adminFetch(`/api/admin/feedback/${encodeURIComponent(btn.dataset.id)}/close`, { method: 'POST' });
            toast('工单已关闭', 'success');
            loadOps();
          } catch (err) {
            toast(`关闭工单失败：${err.message}`, 'error');
          }
        });
      });
    }
    await loadOpsTraces();
  } catch (err) {
    if (!isAbortErr(err)) toast(`加载运行观测失败：${err.message}`, 'error');
  }
}

function fmtMs(val) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return '—';
  const n = Number(val);
  if (n >= 1000) return `${(n / 1000).toFixed(2)} s (${Math.round(n)} ms)`;
  return `${Math.round(n)} ms`;
}

function fmtNum(val) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return '—';
  return Number(val).toLocaleString();
}

async function loadOpsTraces(selectedSolveId = '') {
  const selectEl = $('traceRunSelect');
  const rootEl = $('traceWaterfallRoot');
  if (!selectEl || !rootEl) return;
  const statusVal = $('traceStatusFilter')?.value || 'all';
  try {
    const q = statusVal && statusVal !== 'all' ? `&status=${encodeURIComponent(statusVal)}` : '';
    const data = await adminFetch(`/api/admin/ops/traces?limit=25${q}`);
    const items = Array.isArray(data?.items) ? data.items : [];
    if (items.length === 0) {
      selectEl.innerHTML = '<option value="">暂无解题记录</option>';
      rootEl.innerHTML = '<div style="color:#64748b;font-size:13px;">暂无单题解题记录，请先在学生端完成一次拍照或文本解题。</div>';
      return;
    }

    const prevSelected = selectedSolveId || selectEl.value;
    selectEl.innerHTML = items
      .map((it) => {
        const sidShort = String(it.solve_id || '').slice(0, 8);
        const ts = it.created_at ? String(it.created_at).slice(11, 19) : '';
        const dur = it.total_solve_ms != null ? `${(it.total_solve_ms / 1000).toFixed(1)}s` : '旧记录';
        const mod = it.modality || '-';
        const retries = it.retry_count > 0 ? ` · 重试${it.retry_count}` : '';
        return `<option value="${escapeHtml(it.solve_id)}">[${escapeHtml(ts)}] ${escapeHtml(sidShort)} · ${escapeHtml(it.status)} · ${escapeHtml(dur)} · ${escapeHtml(mod)}${escapeHtml(retries)}</option>`;
      })
      .join('');

    const targetId = items.some((x) => x.solve_id === prevSelected) ? prevSelected : items[0].solve_id;
    selectEl.value = targetId;
    await loadTraceDetail(targetId);
  } catch (err) {
    rootEl.innerHTML = `<div style="color:#b91c1c;font-size:13px;">加载瀑布图列表失败：${escapeHtml(err.message)}</div>`;
  }
}

async function loadTraceDetail(solveId) {
  const rootEl = $('traceWaterfallRoot');
  if (!rootEl || !solveId) return;
  try {
    const detail = await adminFetch(`/api/admin/ops/traces/${encodeURIComponent(solveId)}`);
    renderTraceWaterfall(detail, rootEl);
  } catch (err) {
    rootEl.innerHTML = `<div style="color:#b91c1c;font-size:13px;">加载单题耗时详情失败：${escapeHtml(err.message)}</div>`;
  }
}

function renderTraceWaterfall(detail, rootEl) {
  const tm = detail?.trace_metrics || {};
  const s = tm.summary || {};
  const spans = Array.isArray(tm.spans) ? tm.spans : [];
  const stageDetails = Array.isArray(tm.stage_details) ? tm.stage_details : [];
  const clientTiming = tm.client_timing && typeof tm.client_timing === 'object' ? tm.client_timing : null;
  const totalMs = Math.max(1, Number(tm.total_solve_ms || s.total_solve_ms || 0));
  const retries = Array.isArray(s.retries) ? s.retries : [];
  const plugins = Array.isArray(s.hit_plugins) ? s.hit_plugins : [];

  const hasSpans = spans.length > 0;
  const totalTokens =
    s.input_tokens != null || s.output_tokens != null
      ? `${fmtNum(s.input_tokens)} / ${fmtNum(s.reasoning_tokens)} / ${fmtNum(s.output_tokens)}`
      : '—';
  const cacheSub =
    s.cached_tokens != null || s.image_tokens != null
      ? ` · Cache:${fmtNum(s.cached_tokens)} · Img:${fmtNum(s.image_tokens)}`
      : '';

  const statusPill = detail.status === 'completed' ? 'ok' : (detail.status === 'failed' ? 'err' : 'warn');

  const kpiHtml = `
    <div class="wf-kpi-grid">
      <div class="wf-kpi-card">
        <div class="wf-kpi-label">完整解题耗时 <span class="pill ${statusPill}">${escapeHtml(detail.status || '-')}</span></div>
        <div class="wf-kpi-val">${escapeHtml(fmtMs(s.total_solve_ms ?? tm.total_solve_ms))}</div>
        <div class="wf-kpi-sub">模态：${escapeHtml(detail.modality || '—')} · 模型请求：${escapeHtml(String(s.model_request_count ?? tm.model_request_count ?? '—'))} 次 · 核验：${escapeHtml(detail.verification_status || '—')}</div>
      </div>
      <div class="wf-kpi-card">
        <div class="wf-kpi-label">首段学生可见时间（TTFT）</div>
        <div class="wf-kpi-val">${escapeHtml(fmtMs(s.first_visible_content_ms))}</div>
        <div class="wf-kpi-sub">首正文 Token：${escapeHtml(fmtMs(s.llm2_first_content_token_ms))}</div>
      </div>
      <div class="wf-kpi-card">
        <div class="wf-kpi-label">Token（输入 / 推理 / 输出）</div>
        <div class="wf-kpi-val" style="font-size:15px;">${escapeHtml(totalTokens)}</div>
        <div class="wf-kpi-sub">LLM1: ${escapeHtml(tm.llm1_model || '—')} · LLM2: ${escapeHtml(tm.llm2_model || '—')}${escapeHtml(cacheSub)}</div>
      </div>
      <div class="wf-kpi-card">
        <div class="wf-kpi-label">重试与插件命中</div>
        <div class="wf-kpi-val">${escapeHtml(String(s.retry_count ?? retries.length))} 次重试</div>
        <div class="wf-kpi-sub">命中 ${escapeHtml(String(plugins.length))} 个 Prompt 插件 · 识图缓存：${s.llm1_cache_hit ? '命中' : '未命中'}</div>
      </div>
    </div>
  `;

  const clientTimingHtml = clientTiming
    ? `
      <div class="wf-client-bar">
        <div class="wf-client-bar-title">学生端计时（浏览器真实体感上报）</div>
        <div class="wf-client-grid">
          <div class="wf-client-item"><span>图片处理</span><b>${escapeHtml(fmtMs(clientTiming.image_process_ms))}</b></div>
          <div class="wf-client-item"><span>首次事件</span><b>${escapeHtml(fmtMs(clientTiming.first_event_ms))}</b></div>
          <div class="wf-client-item"><span>收到题干</span><b>${escapeHtml(fmtMs(clientTiming.stem_received_ms))}</b></div>
          <div class="wf-client-item"><span>首段显示</span><b>${escapeHtml(fmtMs(clientTiming.first_visible_ms))}</b></div>
          <div class="wf-client-item"><span>完整答案</span><b>${escapeHtml(fmtMs(clientTiming.full_answer_ms))}</b></div>
          <div class="wf-client-item"><span>结束接收</span><b>${escapeHtml(fmtMs(clientTiming.stream_end_ms))}</b></div>
        </div>
      </div>
    `
    : `
      <div class="wf-client-bar wf-client-bar-empty">
        <span class="wf-client-bar-title">学生端计时</span>
        <span style="font-size:12px;color:#64748b;">本条记录暂无浏览器上报（通过学生端页面解题完成后自动静默上报 6 项体感节点）</span>
      </div>
    `;

  const promptKeySet = new Set(
    stageDetails
      .filter((sd) => Array.isArray(sd.prompts) && sd.prompts.length > 0)
      .map((sd) => sd.key)
  );
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((r) => `${Math.round(totalMs * r)} ms`);
  const waterfallHtml = hasSpans
    ? `
      <div class="wf-chart-box">
        <div class="wf-ruler">
          <div>阶段 / 泳道</div>
          <div class="wf-ruler-ticks">${ticks.map((t) => `<span>${escapeHtml(t)}</span>`).join('')}</div>
          <div style="text-align:right;">耗时 / 占比</div>
        </div>
        ${spans
          .map((sp) => {
            const start = Math.max(0, Number(sp.start_ms || 0));
            const dur = Math.max(0, Number(sp.duration_ms ?? (Number(sp.end_ms || start) - start)));
            const leftPct = Math.min(99, (start / totalMs) * 100);
            const widthPct = Math.max(0.8, Math.min(100 - leftPct, (dur / totalMs) * 100));
            const pctText = ((dur / totalMs) * 100).toFixed(1);
            const cat = escapeHtml(sp.category || 'llm2');
            const depth = Math.max(0, Number(sp.depth || 0));
            const hasPrompt = promptKeySet.has(sp.key);
            const titleAttr = escapeHtml(`${sp.label}：+${start}ms → +${start + dur}ms（耗时 ${dur}ms）${sp.detail ? ' · ' + sp.detail : ''}`);
            return `
              <div class="wf-row${depth > 0 ? ' wf-row-nested' : ''}" title="${titleAttr}">
                <div class="wf-stage-name" style="padding-left:${depth * 14}px;">
                  ${depth > 0 ? '<span class="wf-nest-prefix">↳</span>' : ''}${escapeHtml(sp.label || sp.key)}
                  ${hasPrompt ? `<button type="button" class="wf-prompt-jump" data-jump-prompt="${escapeHtml(sp.key)}">查看提示词</button>` : ''}
                  ${sp.detail ? `<span class="wf-stage-detail">+${start}ms · ${escapeHtml(sp.detail)}</span>` : `<span class="wf-stage-detail">+${start}ms</span>`}
                </div>
                <div class="wf-track">
                  <div class="wf-bar cat-${cat}" style="left:${leftPct.toFixed(2)}%;width:${widthPct.toFixed(2)}%;"></div>
                </div>
                <div class="wf-dur">${escapeHtml(String(Math.round(dur)))} ms (${pctText}%)</div>
              </div>
            `;
          })
          .join('')}
        <div class="wf-legend">
          <span class="wf-legend-item"><i class="wf-dot" style="background:#64748b"></i>预处理</span>
          <span class="wf-legend-item"><i class="wf-dot" style="background:#94a3b8"></i>排队/池等待</span>
          <span class="wf-legend-item"><i class="wf-dot" style="background:#10b981"></i>缓存命中</span>
          <span class="wf-legend-item"><i class="wf-dot" style="background:#3b82f6"></i>LLM 1 识图</span>
          <span class="wf-legend-item"><i class="wf-dot" style="background:#06b6d4"></i>Prompt 编排</span>
          <span class="wf-legend-item"><i class="wf-dot" style="background:#14b8a6"></i>Embedding/检索 (并发)</span>
          <span class="wf-legend-item"><i class="wf-dot" style="background:#a855f7"></i>LLM 2 首包/思考</span>
          <span class="wf-legend-item"><i class="wf-dot" style="background:#2563eb"></i>LLM 2 正文流</span>
          <span class="wf-legend-item"><i class="wf-dot" style="background:#22c55e"></i>数学核验</span>
          <span class="wf-legend-item"><i class="wf-dot" style="background:#f97316"></i>重试/降级</span>
        </div>
      </div>
    `
    : `<div style="padding:12px;border:1px dashed #cbd5e1;border-radius:8px;color:#64748b;font-size:13px;">该记录为历史旧数据（尚未采集细粒度瀑布图），请发起一次新的拍照辅导后刷新查看完整 19 项瀑布图。</div>`;

  const pluginsHtml = plugins.length > 0
    ? `<div class="wf-plugin-tags">${plugins
        .map((p) => {
          const tag = `${p.layer ? p.layer + ':' : ''}${p.plugin_key}${p.version != null ? '@v' + p.version : ''}`;
          return `<span class="wf-plugin-tag">${escapeHtml(tag)}</span>`;
        })
        .join('')}</div>`
    : '—';

  const retriesHtml = retries.length > 0
    ? retries
        .map(
          (r) =>
            `<div style="margin-bottom:4px;">#${escapeHtml(String(r.attempt))} [${escapeHtml(r.stage)}] ${escapeHtml(r.reason)} · <b>${escapeHtml(fmtMs(r.duration_ms))}</b></div>`
        )
        .join('')
    : '无重试（0 次）';

  const detailsHtml = `
    <div class="wf-details-grid">
      <div class="wf-detail-card">
        <h4>阶段耗时与里程碑明细（全量 19 项指标）</h4>
        <table class="wf-kv-table">
          <tbody>
            <tr><td>Redis 排队耗时</td><td>${escapeHtml(fmtMs(s.redis_queue_ms))}</td></tr>
            <tr><td>图片预处理耗时</td><td>${escapeHtml(fmtMs(s.image_preprocess_ms))}</td></tr>
            <tr><td>LLM 1 请求耗时</td><td>${escapeHtml(fmtMs(s.llm1_request_ms))}${s.llm1_cache_hit ? '（缓存命中）' : ''}</td></tr>
            <tr><td>Prompt 编排耗时</td><td>${escapeHtml(fmtMs(s.prompt_compile_ms))}</td></tr>
            <tr><td>模型池等待耗时</td><td>${escapeHtml(fmtMs(s.model_pool_wait_ms))}（V:${escapeHtml(String(s.vision_pool_wait_ms ?? 0))} / S:${escapeHtml(String(s.solve_pool_wait_ms ?? 0))} ms）</td></tr>
            <tr><td>LLM 2 请求发送时间</td><td>${escapeHtml(fmtMs(s.llm2_request_sent_ms))}</td></tr>
            <tr><td>模型响应头返回时间</td><td>${escapeHtml(fmtMs(s.llm2_response_headers_ms))}</td></tr>
            <tr><td>首个模型数据包时间</td><td>${escapeHtml(fmtMs(s.llm2_first_packet_ms))}</td></tr>
            <tr><td>首个正文 Token 时间</td><td>${escapeHtml(fmtMs(s.llm2_first_content_token_ms))}</td></tr>
            <tr><td>首段学生可见内容时间</td><td>${escapeHtml(fmtMs(s.first_visible_content_ms))}</td></tr>
          </tbody>
        </table>
      </div>
      <div class="wf-detail-card">
        <h4>Token、检索核验、插件与重试明细</h4>
        <table class="wf-kv-table">
          <tbody>
            <tr><td>输入 Token</td><td>${escapeHtml(fmtNum(s.input_tokens))}</td></tr>
            <tr><td>推理 Token</td><td>${escapeHtml(fmtNum(s.reasoning_tokens))}</td></tr>
            <tr><td>输出 Token</td><td>${escapeHtml(fmtNum(s.output_tokens))}</td></tr>
            <tr><td>Embedding 与向量检索耗时</td><td>${escapeHtml(fmtMs(s.retrieval_ms))}（Emb:${escapeHtml(fmtMs(s.embedding_ms))} / Vec:${escapeHtml(fmtMs(s.vector_search_ms))}）</td></tr>
            <tr><td>数学核验耗时</td><td>${escapeHtml(fmtMs(s.math_verify_ms))}</td></tr>
            <tr><td>完整解题耗时</td><td>${escapeHtml(fmtMs(s.total_solve_ms ?? tm.total_solve_ms))}</td></tr>
            <tr><td>命中插件及版本</td><td>${pluginsHtml}</td></tr>
            <tr><td>重试次数及每次耗时</td><td>${retriesHtml}</td></tr>
          </tbody>
        </table>
      </div>
    </div>
  `;

  const stageDetailsHtml = stageDetails.length > 0
    ? `
      <div class="wf-stage-details-box">
        <h4>请求与阶段详情（点击展开参数、包体 SHA256 与 Token 细项，共 ${stageDetails.length} 项）</h4>
        <div class="wf-stage-details-list">
          ${stageDetails
            .map((sd, idx) => {
              const tLines = [];
              if (sd.timings && typeof sd.timings === 'object') {
                if (sd.timings.response_headers_ms != null) {
                  tLines.push(`响应头 +${fmtMs(sd.timings.response_headers_ms)}（距本段开始 ${fmtMs(sd.timings.headers_since_start_ms)}）`);
                }
                if (sd.timings.first_packet_ms != null) {
                  tLines.push(`首包 +${fmtMs(sd.timings.first_packet_ms)}（距本段开始 ${fmtMs(sd.timings.first_packet_since_start_ms ?? sd.timings.since_start_ms)}）`);
                }
                if (sd.timings.first_content_ms != null) {
                  tLines.push(`首个正文片段 +${fmtMs(sd.timings.first_content_ms)}（距本段开始 ${fmtMs(sd.timings.first_content_since_start_ms)}）`);
                }
              }
              const metaJson = JSON.stringify(sd.meta || {}, null, 2);
              const usageJson = sd.usage ? JSON.stringify(sd.usage, null, 2) : '';
              const prompts = Array.isArray(sd.prompts) ? sd.prompts : [];
              const totalPromptChars = prompts.reduce((acc, p) => acc + String(p.content || '').length, 0);
              const promptsHtml = prompts.length
                ? `
                  <details class="wf-prompt-box" data-prompt-box="${escapeHtml(sd.key)}">
                    <summary>📝 最终发给模型的提示词内容（点击展开 · 共 ${prompts.length} 段 / ${totalPromptChars} 字符）</summary>
                    <div class="wf-prompt-body">
                      ${prompts
                        .map(
                          (p) => `
                            <div class="wf-prompt-msg">
                              <div class="wf-prompt-role">${escapeHtml(String(p.role || 'message').toUpperCase())}</div>
                              <pre class="wf-prompt-text">${escapeHtml(String(p.content || ''))}</pre>
                            </div>
                          `
                        )
                        .join('')}
                    </div>
                  </details>
                `
                : '';
              return `
                <details class="wf-stage-detail-item" data-stage-key="${escapeHtml(sd.key)}">
                  <summary>
                    <span class="wf-sd-idx">${idx + 1}</span>
                    <span class="wf-sd-title">${escapeHtml(sd.title || sd.key)}</span>
                    ${prompts.length ? '<span class="wf-sd-prompt-badge">含提示词</span>' : ''}
                    <span class="wf-sd-meta">+${escapeHtml(fmtMs(sd.start_ms))} · 耗时 ${escapeHtml(fmtMs(sd.duration_ms))}</span>
                  </summary>
                  <div class="wf-sd-body">
                    ${tLines.length ? `<div class="wf-sd-timings">${tLines.map((l) => `<div>${escapeHtml(l)}</div>`).join('')}</div>` : ''}
                    ${promptsHtml}
                    <pre class="wf-sd-json">${escapeHtml(metaJson)}</pre>
                    ${usageJson ? `<div class="wf-sd-subhead">服务商返回用量（Token 细项）</div><pre class="wf-sd-json">${escapeHtml(usageJson)}</pre>` : ''}
                  </div>
                </details>
              `;
            })
            .join('')}
        </div>
      </div>
    `
    : '';

  rootEl.innerHTML = kpiHtml + clientTimingHtml + waterfallHtml + detailsHtml + stageDetailsHtml;

  // 瀑布图泳道上的“查看提示词”快捷按钮：自动展开对应阶段与提示词折叠框并滚动定位
  rootEl.querySelectorAll('.wf-prompt-jump').forEach((btn) => {
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      const targetKey = btn.dataset.jumpPrompt;
      const stageEl = rootEl.querySelector(`.wf-stage-detail-item[data-stage-key="${CSS.escape(targetKey)}"]`);
      if (stageEl) {
        stageEl.open = true;
        const pBox = stageEl.querySelector('.wf-prompt-box');
        if (pBox) pBox.open = true;
        stageEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }
    });
  });
}

// ---------- 事件绑定与启动 ----------
function bindEvents() {
  let pending = false;
  const login = async (ticket = '') => {
    if (pending) return;
    const input = $('adminTokenInput');
    const code = input.value.trim();
    if (!ticket && !code) return toast('请输入管理码', 'error');
    pending = true;
    $('btnLogin').disabled = true;
    input.value = '';
    try {
      const resp = await fetch('/api/admin/parent-session', {
        method: 'POST', cache:'no-store',
        headers: ticket ? {'X-Desktop-Ticket':ticket} : {'X-Admin-Token':code},
      });
      if (!resp.ok) throw new Error(ticket ? '验证已失效，请输入管理码' : '管理码不正确，请重试');
      const session = (await resp.json()).session;
      if (!session) throw new Error('请重新验证');
      state.token = session;
      await adminFetch('/api/admin/overview');
      showAdminMain();
    } catch (err) {
      showLogin(err.message);
    } finally {
      pending = false;
      $('btnLogin').disabled = false;
    }
  };
  $('btnLogin').addEventListener('click',()=>login());
  $('adminTokenInput').addEventListener('keydown', e=>{
    if(e.key==='Enter' && !e.isComposing) login();
  });
  function endSession() {
    const token = state.token;
    state.token = '';
    if(token) fetch('/api/admin/parent-session',{method:'DELETE',headers:{'X-Admin-Token':token},keepalive:true}).catch(()=>{});
    showLogin();
  }
  $('btnLogout').addEventListener('click',()=>{endSession();location.reload();});
  window.addEventListener('pagehide', endSession);
  window.addEventListener('pageshow', e=>{ if(e.persisted) location.reload(); });
  const ticket = new URLSearchParams(location.hash.slice(1)).get('parent');
  if (ticket) {
    history.replaceState(null,'',location.pathname);
    login(ticket);
  }

  document.querySelectorAll('.tab-btn').forEach((btn) => {
    btn.addEventListener('click', () => switchTab(btn.dataset.tab));
  });

  $('btnReloadModels').addEventListener('click', () => loadModels());
  $('btnReloadPrompts').addEventListener('click', () => loadPrompts());
  $('promptLayerFilter').addEventListener('change', () => loadPrompts());
  $('btnSavePrompt').addEventListener('click', savePromptPlugin);
  $('btnPreviewPrompt').addEventListener('click', previewPromptCompile);
  $('btnReloadTemplates').addEventListener('click', () => loadTemplates());
  $('btnSaveTplLost').addEventListener('click', () => saveStepTemplate('completely_lost'));
  $('btnSaveTplConfused').addEventListener('click', () => saveStepTemplate('slightly_confused'));
  $('btnReloadExamPoints').addEventListener('click', () => loadExamPoints());
  $('btnSaveExamPoint').addEventListener('click', saveExamPoint);
  $('btnReloadQuestions').addEventListener('click', () => { loadQuestions(); loadImportBatches(); });
  $('btnCreateQuestion').addEventListener('click', createQuestion);
  if ($('btnDownloadXlsxTpl')) $('btnDownloadXlsxTpl').addEventListener('click', () => downloadImportTemplate('xlsx'));
  if ($('btnDownloadCsvTpl')) $('btnDownloadCsvTpl').addEventListener('click', () => downloadImportTemplate('csv'));
  if ($('btnToggleBatchImport')) {
    $('btnToggleBatchImport').addEventListener('click', () => {
      $('aiIngestPanel')?.classList.add('hidden');
      $('batchImportPanel')?.classList.toggle('hidden');
    });
  }
  if ($('btnCloseBatchImport')) {
    $('btnCloseBatchImport').addEventListener('click', () => $('batchImportPanel')?.classList.add('hidden'));
  }
  if ($('btnToggleAiIngest')) {
    $('btnToggleAiIngest').addEventListener('click', () => {
      $('batchImportPanel')?.classList.add('hidden');
      $('aiIngestPanel')?.classList.toggle('hidden');
    });
  }
  if ($('btnCloseAiIngest')) {
    $('btnCloseAiIngest').addEventListener('click', () => $('aiIngestPanel')?.classList.add('hidden'));
  }
  if ($('btnStartAiIngest')) $('btnStartAiIngest').addEventListener('click', startAiIngest);
  if ($('btnCancelAiIngest')) $('btnCancelAiIngest').addEventListener('click', cancelAiIngest);
  if ($('batchImportFile')) {
    $('batchImportFile').addEventListener('change', () => {
      if ($('btnBatchCommitImport')) $('btnBatchCommitImport').disabled = true;
    });
  }
  if ($('btnBatchDryRun')) $('btnBatchDryRun').addEventListener('click', () => runBatchImport(true));
  if ($('btnBatchCommitImport')) $('btnBatchCommitImport').addEventListener('click', () => runBatchImport(false));
  if ($('qStatusFilter')) {
    $('qStatusFilter').addEventListener('change', (e) => { state.qStatus = e.target.value; state.qPage = 1; loadQuestions(); });
  }
  if ($('qBatchFilter')) {
    $('qBatchFilter').addEventListener('change', (e) => { state.qBatchId = e.target.value; state.qPage = 1; loadQuestions(); });
  }
  if ($('qSelectAll')) {
    $('qSelectAll').addEventListener('change', (e) => {
      const checked = e.target.checked;
      document.querySelectorAll('#questionsTableBody .q-row-check').forEach((cb) => { cb.checked = checked; });
    });
  }
  if ($('btnBatchPublishSelected')) $('btnBatchPublishSelected').addEventListener('click', batchPublishSelected);
  if ($('btnBatchPublishScope')) $('btnBatchPublishScope').addEventListener('click', batchPublishScope);
  if ($('btnBatchDeleteDrafts')) $('btnBatchDeleteDrafts').addEventListener('click', batchDeleteDrafts);
  $('btnReloadGraph').addEventListener('click', () => loadGraph());
  $('btnCreateNode').addEventListener('click', createNode);
  $('btnCreateEdge').addEventListener('click', createEdge);
  $('btnReloadOps').addEventListener('click', () => loadOps());

  const bindDebouncedSearch = (inputId, onQuery) => {
    const el = $(inputId);
    if (!el) return;
    let timer = null;
    el.addEventListener('input', () => {
      clearTimeout(timer);
      timer = setTimeout(() => onQuery(el.value.trim()), 260);
    });
  };
  bindDebouncedSearch('epSearchInput', (q) => { state.epQuery = q; state.epPage = 1; loadExamPoints(); });
  bindDebouncedSearch('qSearchInput', (q) => { state.qQuery = q; state.qPage = 1; loadQuestions(); });
  bindDebouncedSearch('edgeSearchInput', (q) => { state.edgeQuery = q; state.edgePage = 1; loadGraphEdges(); });
  bindDebouncedSearch('edgeNodeSearch', (q) => { state.nodeQuery = q; loadGraphNodes(); });

  if ($('epPagePrev')) $('epPagePrev').addEventListener('click', () => { if (state.epPage > 1) { state.epPage -= 1; loadExamPoints(); } });
  if ($('epPageNext')) $('epPageNext').addEventListener('click', () => { state.epPage += 1; loadExamPoints(); });
  if ($('qPagePrev')) $('qPagePrev').addEventListener('click', () => { if (state.qPage > 1) { state.qPage -= 1; loadQuestions(); } });
  if ($('qPageNext')) $('qPageNext').addEventListener('click', () => { state.qPage += 1; loadQuestions(); });
  if ($('edgePagePrev')) $('edgePagePrev').addEventListener('click', () => { if (state.edgePage > 1) { state.edgePage -= 1; loadGraphEdges(); } });
  if ($('edgePageNext')) $('edgePageNext').addEventListener('click', () => { state.edgePage += 1; loadGraphEdges(); });
  $('ticketStatusFilter').addEventListener('change', () => loadOps());
  if ($('btnReloadTraces')) $('btnReloadTraces').addEventListener('click', () => loadOpsTraces());
  if ($('traceStatusFilter')) $('traceStatusFilter').addEventListener('change', () => loadOpsTraces());
  if ($('traceRunSelect')) $('traceRunSelect').addEventListener('change', (e) => loadTraceDetail(e.target.value));
}

try { localStorage.removeItem('sp_admin_token'); } catch {}
showLogin();
bindEvents();
