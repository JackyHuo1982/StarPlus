/**
 * StarPlus 1.0 · 考点星云 / 知识星河 / 公共题库交互模块（原生 ESM，零重型依赖）
 *
 * - 考点星云（GET /api/v2/atlas/exam-points）：深空聚类星图 + 掌握度光晕 + 详情侧栏 + 联动题库
 * - 知识星河（GET /api/v2/atlas/knowledge-graph + /ancestors）：DAG 拓扑分层星河 + 先修溯源高亮
 * - 公共题库（GET /api/v2/questions）：多维筛选分页 + KaTeX 安全渲染 + 一键 AI 精讲 + 收藏错题
 */

import { renderStemHtml, escapeHtml, groupStepsBySubQuestion } from './render.js?v=20261221i';
import { streamPostSse } from './sse.js';
import { Starfield3D } from './starfield3d.js?v=20261222e';
import { Galaxy3D } from './galaxy3d.js?v=next';

const SUBJECT_LABELS = {
  math: '数学',
  chinese: '语文',
  english: '英语',
  physics: '物理',
  chemistry: '化学',
  biology: '生物',
  history: '历史',
  geography: '地理',
  politics: '道法/政治',
  science: '科学',
};

const GRADE_LABELS = {
  primary: '小学',
  junior_high: '初中',
  high_school: '高中',
};

const TYPE_LABELS = {
  choice: '选择题',
  multiple_choice: '多选题',
  fill: '填空题',
  fill_blank: '填空题',
  judge: '判断题',
  true_false: '判断题',
  equation: '方程题',
  calculation: '计算/数值题',
  proof: '证明题',
  application: '应用题',
  solution: '解答题',
  experiment: '实验题',
  reading: '阅读理解',
  short_answer: '简答题',
  essay: '论述/作文题',
  comprehensive: '综合题',
  general: '解答题',
};

const MASTERY_META = {
  unexplored: { label: '未探索', color: '#93c5fd', glow: 'rgba(147, 197, 253, 0.55)' },
  weak: { label: '待巩固', color: '#fb923c', glow: 'rgba(251, 146, 60, 0.72)' },
  understood: { label: '已理解', color: '#38bdf8', glow: 'rgba(56, 189, 248, 0.7)' },
  mastered: { label: '已点亮', color: '#34d399', glow: 'rgba(52, 211, 153, 0.8)' },
};

const SUBJECT_COLORS = {
  math: '#60a5fa',
  chinese: '#f472b6',
  english: '#a78bfa',
  physics: '#38bdf8',
  chemistry: '#2dd4bf',
  biology: '#4ade80',
  history: '#fbbf24',
  geography: '#fb923c',
  politics: '#f87171',
  science: '#818cf8',
};

const NODE_TYPE_META = {
  concept: { label: '核心概念', short: '概念', icon: '☄', cls: 'is-concept', color: '#38bdf8' },
  experiment: { label: '🧪 教材实验', short: '🧪 实验', icon: '🧪', cls: 'is-experiment', color: '#2dd4bf' },
  skill: { label: '🛠 解题技能', short: '🛠 技能', icon: '🛠', cls: 'is-skill', color: '#fbbf24' },
  chapter: { label: '教材章节', short: '章节', icon: '📑', cls: 'is-concept', color: '#94a3b8' },
  section: { label: '教材小节', short: '小节', icon: '📄', cls: 'is-concept', color: '#94a3b8' },
  book: { label: '教材分册', short: '教材', icon: '📘', cls: 'is-concept', color: '#94a3b8' },
};

const RELATION_META = {
  PREREQUISITE: { outLabel: '后继解锁', inLabel: '前置先修', cls: 'atlas-succ-tag' },
  VERIFIES: { outLabel: '验证概念', inLabel: '关联实验', cls: 'atlas-rel-verifies' },
  IS_A: { outLabel: '属于上位', inLabel: '包含下位', cls: 'atlas-rel-isa' },
  LEADS_TO: { outLabel: '导出/推演', inLabel: '来源推导', cls: 'atlas-rel-leadsto' },
  TESTS_SKILL: { outLabel: '考查技能', inLabel: '关联考查', cls: 'atlas-rel-skill' },
  PART_OF: { outLabel: '所属章节', inLabel: '包含内容', cls: 'atlas-rel-partof' },
  RELATED: { outLabel: '相关联', inLabel: '相关联', cls: 'atlas-rel-tag' },
};

function nodeTypeMeta(nt) {
  return NODE_TYPE_META[nt] || NODE_TYPE_META.concept;
}

function formatSourceRefValue(val) {
  if (val === null || val === undefined || val === '') return '';
  if (Array.isArray(val)) {
    const items = val
      .map((item) => {
        if (item === null || item === undefined) return '';
        if (typeof item === 'string' || typeof item === 'number') return String(item).trim();
        if (typeof item === 'object') return item.name || item.text || item.title || JSON.stringify(item);
        return '';
      })
      .filter(Boolean);
    return items.join('；');
  }
  if (typeof val === 'boolean') return val ? '是' : '否';
  return String(val).trim();
}

function buildSourceRefHtml(node) {
  const sr = node && node.source_ref && typeof node.source_ref === 'object' ? node.source_ref : null;
  if (!sr) return '';
  const nt = node.node_type || 'concept';
  const blocks = [];

  if (nt === 'experiment') {
    const expBadge =
      typeof sr.is_student === 'boolean'
        ? `<span class="gx-exp-tag ${sr.is_student ? 'is-student' : 'is-demo'}">${sr.is_student ? '学生必做实验' : '演示 / 选做实验'}</span>`
        : '';
    const rows = [
      ['instrument', '实验器材'],
      ['process', '操作步骤'],
      ['phenomena', '实验现象'],
      ['conclusion', '实验结论'],
      ['definition', '实验说明'],
      ['examples', '典型示例'],
    ]
      .map(([key, label]) => {
        const text = formatSourceRefValue(sr[key]);
        if (!text) return '';
        return `<div class="gx-sr-row"><span class="gx-sr-label">${label}</span><div class="gx-sr-val">${renderStemHtml(text)}</div></div>`;
      })
      .filter(Boolean);
    if (expBadge || rows.length) {
      blocks.push(
        `<div class="atlas-detail-block"><h4>🧪 实验档案 ${expBadge}</h4><div class="gx-sr-box">${rows.join('')}</div></div>`
      );
    }
    return blocks.join('');
  }

  if (nt === 'skill') {
    const desc = formatSourceRefValue(sr.description || sr.definition);
    const examples = formatSourceRefValue(sr.examples);
    const rows = [];
    if (desc) rows.push(`<div class="gx-sr-row"><span class="gx-sr-label">方法说明</span><div class="gx-sr-val">${renderStemHtml(desc)}</div></div>`);
    if (examples) rows.push(`<div class="gx-sr-row"><span class="gx-sr-label">应用示例</span><div class="gx-sr-val">${renderStemHtml(examples)}</div></div>`);
    if (rows.length) {
      blocks.push(`<div class="atlas-detail-block"><h4>🛠 解题技能说明</h4><div class="gx-sr-box">${rows.join('')}</div></div>`);
    }
    return blocks.join('');
  }

  const rows = [];
  const def = formatSourceRefValue(sr.definition);
  const formula = formatSourceRefValue(sr.formula);
  const imp = formatSourceRefValue(sr.importance);
  const unit = formatSourceRefValue(sr.unit);
  const aliases = Array.isArray(sr.aliases) ? sr.aliases.filter(Boolean).join('、') : formatSourceRefValue(sr.aliases);
  const examples = sr.examples;
  if (def) rows.push(`<div class="gx-sr-row"><span class="gx-sr-label">教材定义</span><div class="gx-sr-val">${renderStemHtml(def)}</div></div>`);
  if (formula) rows.push(`<div class="gx-sr-row"><span class="gx-sr-label">核心公式</span><div class="gx-sr-val">${renderStemHtml(formula)}</div></div>`);
  if (imp) rows.push(`<div class="gx-sr-row"><span class="gx-sr-label">考频/重要度</span><div class="gx-sr-val">${escapeHtml(imp)}</div></div>`);
  if (unit) rows.push(`<div class="gx-sr-row"><span class="gx-sr-label">单位</span><div class="gx-sr-val">${renderStemHtml(unit)}</div></div>`);
  if (aliases) rows.push(`<div class="gx-sr-row"><span class="gx-sr-label">别名</span><div class="gx-sr-val">${escapeHtml(aliases)}</div></div>`);
  if (examples && (!Array.isArray(examples) || examples.length > 0)) {
    const exHtml = Array.isArray(examples)
      ? `<ul class="gx-sr-list">${examples.map((ex) => `<li>${renderStemHtml(formatSourceRefValue(ex))}</li>`).join('')}</ul>`
      : renderStemHtml(formatSourceRefValue(examples));
    rows.push(`<div class="gx-sr-row"><span class="gx-sr-label">示例</span><div class="gx-sr-val">${exHtml}</div></div>`);
  }
  const extraDesc = !def ? formatSourceRefValue(sr.description) : '';
  if (extraDesc) {
    rows.push(`<div class="gx-sr-row"><span class="gx-sr-label">知识点说明</span><div class="gx-sr-val">${renderStemHtml(extraDesc)}</div></div>`);
  }
  if (rows.length) {
    blocks.push(`<div class="atlas-detail-block"><h4>📖 教材知识卡</h4><div class="gx-sr-box">${rows.join('')}</div></div>`);
  }
  return blocks.join('');
}

function safeHttpsUrl(raw) {
  if (!raw || typeof raw !== 'string') return '';
  const trimmed = raw.trim();
  if (!/^https:\/\/[^\s"'<>]+$/i.test(trimmed)) return '';
  return trimmed;
}

function buildTextbookRefsHtml(nodeOrRefs) {
  const refs = Array.isArray(nodeOrRefs)
    ? nodeOrRefs
    : nodeOrRefs && Array.isArray(nodeOrRefs.textbook_refs)
      ? nodeOrRefs.textbook_refs
      : [];
  if (!refs.length) return '';

  const itemsHtml = refs
    .map((ref) => {
      if (!ref || typeof ref !== 'object') return '';
      const edition = ref.edition ? String(ref.edition).trim() : '';
      const isRev = ref.is_revised_2022 === true;
      const gradeNum = Number(ref.grade);
      const vol = ref.volume ? String(ref.volume).trim() : '';
      const gradeVol =
        Number.isFinite(gradeNum) && gradeNum > 0
          ? `${gradeNum}年级${vol ? (vol.endsWith('册') ? vol : `${vol}册`) : ''}`
          : vol;
      const chapter = ref.chapter_title ? String(ref.chapter_title).trim() : '';
      const pageNo =
        ref.page_no !== null &&
        ref.page_no !== undefined &&
        Number.isFinite(Number(ref.page_no)) &&
        Number(ref.page_no) > 0
          ? `P${Number(ref.page_no)}`
          : '';
      const kebiaoUrl = safeHttpsUrl(ref.kebiao_url);
      const platformUrl = safeHttpsUrl(ref.platform_url);

      const links = [];
      if (kebiaoUrl) {
        links.push(
          `<a class="gx-tb-link" href="${escapeHtml(kebiaoUrl)}" target="_blank" rel="noopener noreferrer">课标目录 ↗</a>`
        );
      }
      if (platformUrl) {
        links.push(
          `<a class="gx-tb-link gx-tb-link-primary" href="${escapeHtml(platformUrl)}" target="_blank" rel="noopener noreferrer">官方教材 ↗</a>`
        );
      }

      return `
        <div class="gx-tb-item">
          <div class="gx-tb-meta">
            ${edition ? `<span class="gx-tb-edition">${escapeHtml(edition)}</span>` : ''}
            ${isRev ? '<span class="gx-tb-rev">2022修订</span>' : ''}
            ${gradeVol ? `<span class="gx-tb-vol">${escapeHtml(gradeVol)}</span>` : ''}
            ${pageNo ? `<span class="gx-tb-page">${escapeHtml(pageNo)}</span>` : ''}
          </div>
          ${chapter ? `<div class="gx-tb-chapter">${escapeHtml(chapter)}</div>` : ''}
          ${links.length ? `<div class="gx-tb-links">${links.join('')}</div>` : ''}
        </div>
      `;
    })
    .filter(Boolean)
    .join('');

  if (!itemsHtml) return '';
  return `
    <div class="atlas-detail-block">
      <h4>📘 教材坐标（${refs.length}）</h4>
      <div class="gx-tb-list">${itemsHtml}</div>
    </div>
  `;
}

function collectSemanticNeighbors(node, edges, nodeById) {
  const edgeList = Array.isArray(edges) ? edges : [];
  if (!edgeList.length || !node || !nodeById) return [];
  const results = [];
  const seen = new Set();
  for (const e of edgeList) {
    const rel = e.relation_type || 'RELATED';
    if (rel === 'PREREQUISITE') continue;
    let otherId = null;
    let dir = 'out';
    if (e.source === node.id) {
      otherId = e.target;
      dir = 'out';
    } else if (e.target === node.id) {
      otherId = e.source;
      dir = 'in';
    } else {
      continue;
    }
    const other = nodeById.get(otherId);
    if (!other || other.id === node.id) continue;
    const dedupKey = `${rel}|${other.id}`;
    if (seen.has(dedupKey)) continue;
    seen.add(dedupKey);

    const meta = RELATION_META[rel] || RELATION_META.RELATED;
    const otherType = other.node_type || 'concept';
    let label = dir === 'in' ? meta.inLabel : meta.outLabel;
    // 兼容 VERIFIES 双向写法：对面是实验则标“关联实验”，对面是概念则标“验证概念”
    if (rel === 'VERIFIES') {
      label = otherType === 'experiment' ? '关联实验' : '验证概念';
    } else if (rel === 'TESTS_SKILL' && otherType === 'skill') {
      label = '关联技能';
    }
    results.push({ node: other, relationType: rel, label, cls: meta.cls });
  }
  const priority = { VERIFIES: 1, TESTS_SKILL: 2, IS_A: 3, LEADS_TO: 4, RELATED: 5, PART_OF: 6 };
  results.sort((a, b) => (priority[a.relationType] || 9) - (priority[b.relationType] || 9));
  return results.slice(0, 24);
}

function subjectName(code) {
  return SUBJECT_LABELS[code] || code || '综合';
}

function gradeName(code) {
  return GRADE_LABELS[code] || code || '通用';
}

function typeName(code) {
  return TYPE_LABELS[code] || code || '综合';
}

function hashFloat(str) {
  let h = 2166136261;
  for (let i = 0; i < str.length; i += 1) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return ((h >>> 0) % 10000) / 10000;
}

export function initAtlasAndQbank({
  getAuthHeaders,
  showToast,
  onSolvePublishedQuestion,
  onSavePublishedMistake,
  onSwitchView,
}) {
  const $ = (id) => document.getElementById(id);

  const els = {
    // 顶部视图切换按钮
    navTabs: document.querySelectorAll('.nav-view-btn'),
    solveWorkspace: $('solveWorkspace'),
    starfieldSection: $('starfieldSection'),
    galaxySection: $('galaxySection'),
    qbankSection: $('qbankSection'),

    // 考点星云
    sfSubject: $('sfSubject'),
    sfGrade: $('sfGrade'),
    sfKeyword: $('sfKeyword'),
    sfLimit: $('sfLimit'),
    sfReload: $('btnSfReload'),
    sfSummary: $('sfSummary'),
    sfCanvas: $('sfCanvas'),
    sfDetail: $('sfDetail'),
    sfHoverTip: $('sfHoverTip'),
    sfHudToolbar: $('sfHudToolbar'),
    sfHudDetailWrap: $('sfHudDetailWrap'),
    btnSfCollapseToolbar: $('btnSfCollapseToolbar'),
    btnSfCollapseDetail: $('btnSfCollapseDetail'),
    btnSfZoomIn: $('btnSfZoomIn'),
    btnSfZoomOut: $('btnSfZoomOut'),
    btnSfResetView: $('btnSfResetView'),
    btnSfToggleRotate: $('btnSfToggleRotate'),
    btnSfToggleToolbar: $('btnSfToggleToolbar'),
    btnSfToggleDetail: $('btnSfToggleDetail'),
    btnSfToggleAllHud: $('btnSfToggleAllHud'),

    // 知识星河
    gxSubject: $('gxSubject'),
    gxGrade: $('gxGrade'),
    gxKeyword: $('gxKeyword'),
    gxLimit: $('gxLimit'),
    gxTypePills: $('gxTypePills'),
    gxReload: $('btnGxReload'),
    gxSummary: $('gxSummary'),
    gxCanvas: $('gxCanvas'),
    gxDetail: $('gxDetail'),
    gxHoverTip: $('gxHoverTip'),
    gxHudToolbar: $('gxHudToolbar'),
    gxHudDetailWrap: $('gxHudDetailWrap'),
    btnGxCollapseToolbar: $('btnGxCollapseToolbar'),
    btnGxCollapseDetail: $('btnGxCollapseDetail'),
    btnGxZoomIn: $('btnGxZoomIn'),
    btnGxZoomOut: $('btnGxZoomOut'),
    btnGxResetView: $('btnGxResetView'),
    btnGxToggleRotate: $('btnGxToggleRotate'),
    btnGxToggleToolbar: $('btnGxToggleToolbar'),
    btnGxToggleDetail: $('btnGxToggleDetail'),
    btnGxToggleAllHud: $('btnGxToggleAllHud'),

    // 公共题库（星港任务发射台 + 难度光谱 + Bento 题卡 + 沉浸刷题舱）
    qbSubject: $('qbSubject'),
    qbGrade: $('qbGrade'),
    qbType: $('qbType'),
    qbDifficulty: $('qbDifficulty'),
    qbDiffSpectrum: $('qbDiffSpectrum'),
    qbSortGroup: $('qbSortGroup'),
    qbExamPoint: $('qbExamPoint'),
    qbKnowledgeNode: $('qbKnowledgeNode'),
    qbKeyword: $('qbKeyword'),
    qbSearch: $('btnQbSearch'),
    btnQbMobileFilterToggle: $('btnQbMobileFilterToggle'),
    qbHeroDeck: document.querySelector('#qbankSection .qb-hero-deck'),
    qbClearEp: $('btnQbClearEp'),
    qbBackToAtlas: $('btnQbBackToAtlas'),
    qbLinkBanner: $('qbLinkBanner'),
    qbLinkBannerText: $('qbLinkBannerText'),
    qbConqueredStat: $('qbConqueredStat'),
    btnQbBlindbox: $('btnQbBlindbox'),
    btnQbSprint: $('btnQbSprint'),
    qbSummary: $('qbSummary'),
    qbList: $('qbList'),
    qbPagination: $('qbPagination'),

    // 沉浸刷题舱 & 手写草稿板
    qbPodModal: $('qbPodModal'),
    qbPodModeBadge: $('qbPodModeBadge'),
    qbPodTitle: $('qbPodTitle'),
    qbPodSprintBar: $('qbPodSprintBar'),
    qbPodSprintProgress: $('qbPodSprintProgress'),
    qbPodTimer: $('qbPodTimer'),
    btnQbPodScratch: $('btnQbPodScratch'),
    btnQbPodReroll: $('btnQbPodReroll'),
    btnQbPodClose: $('btnQbPodClose'),
    qbPodMeta: $('qbPodMeta'),
    qbPodStem: $('qbPodStem'),
    qbPodTags: $('qbPodTags'),
    qbPodAnswerZone: $('qbPodAnswerZone'),
    qbAnswerZoneTip: $('qbAnswerZoneTip'),
    qbPodChoiceGroup: $('qbPodChoiceGroup'),
    qbPodInputWrap: $('qbPodInputWrap'),
    qbPodAnswerInput: $('qbPodAnswerInput'),
    btnPodSubmitAnswer: $('btnPodSubmitAnswer'),
    btnPodClearAnswer: $('btnPodClearAnswer'),
    qbPodCheckFeedback: $('qbPodCheckFeedback'),
    qbScratchLayer: $('qbScratchLayer'),
    qbScratchCanvas: $('qbScratchCanvas'),
    btnScratchUndo: $('btnScratchUndo'),
    btnScratchClear: $('btnScratchClear'),
    btnScratchHide: $('btnScratchHide'),
    btnPodHint1: $('btnPodHint1'),
    qbPodHint1Body: $('qbPodHint1Body'),
    btnPodHint2: $('btnPodHint2'),
    qbPodHint2Body: $('qbPodHint2Body'),
    btnPodAiWide: $('btnPodAiWide'),
    qbPodAiDesc: $('qbPodAiDesc'),
    btnPodAiSolve: $('btnPodAiSolve'),
    btnPodAiStop: $('btnPodAiStop'),
    qbPodAiStatus: $('qbPodAiStatus'),
    qbPodAiResult: $('qbPodAiResult'),
    qbPodAiFollowup: $('qbPodAiFollowup'),
    qbPodFollowupList: $('qbPodFollowupList'),
    qbPodFollowupInput: $('qbPodFollowupInput'),
    btnPodFollowupSend: $('btnPodFollowupSend'),
    btnPodAiOpenFull: $('btnPodAiOpenFull'),
    btnPodConquer: $('btnPodConquer'),
    btnPodMistake: $('btnPodMistake'),
    qbPodSprintSummary: $('qbPodSprintSummary'),
    btnPodPrev: $('btnPodPrev'),
    btnPodNext: $('btnPodNext'),
    qbPodNavHint: $('qbPodNavHint'),
  };

  if (!els.starfieldSection || !els.galaxySection || !els.qbankSection) {
    return { switchView: () => {}, refreshActiveView: () => {} };
  }

  const CONQUERED_STORAGE_KEY = 'starplus_qb_conquered_ids_v1';
  function loadConqueredSet() {
    try {
      const raw = localStorage.getItem(CONQUERED_STORAGE_KEY);
      const arr = raw ? JSON.parse(raw) : [];
      return new Set(Array.isArray(arr) ? arr : []);
    } catch {
      return new Set();
    }
  }
  function saveConqueredSet(setObj) {
    try {
      localStorage.setItem(CONQUERED_STORAGE_KEY, JSON.stringify(Array.from(setObj).slice(-500)));
    } catch {
      // ignore storage quota
    }
  }

  const localState = {
    activeView: 'solve',
    sfLoaded: false,
    gxLoaded: false,
    qbLoaded: false,
    sfData: null,
    gxData: null,
    gxFocusCode: '',
    gxNodeType: '',
    sfFocusCode: '',
    qbPage: 1,
    qbSort: 'default',
    qbItems: [],
    qbExamPointCode: '',
    qbKnowledgeNodeCode: '',
    qbLastAtlasOrigin: 'starfield',
    qbConqueredIds: loadConqueredSet(),
    facetsPopulated: false,
  };

  function updateHomeAtlasStats(facets) {
    if (!facets) return;
    const fmt = (n) => {
      const num = Number(n);
      return Number.isFinite(num) && num >= 0 ? num.toLocaleString('zh-CN') : '--';
    };
    const epEl = $('homeStatEp');
    const knEl = $('homeStatKn');
    const qbEl = $('homeStatQb');
    if (epEl && facets.exam_point_total != null) epEl.textContent = fmt(facets.exam_point_total);
    if (knEl && facets.knowledge_node_total != null) knEl.textContent = fmt(facets.knowledge_node_total);
    if (qbEl && facets.question_total != null) qbEl.textContent = fmt(facets.question_total);
  }

  function populateFacetOptions(facets) {
    if (!facets) return;
    updateHomeAtlasStats(facets);
    if (!Array.isArray(facets.subjects) || facets.subjects.length === 0) return;
    if (localState.facetsPopulated) return;
    localState.facetsPopulated = true;

    const subjectSelects = [els.sfSubject, els.gxSubject, els.qbSubject];
    for (const sel of subjectSelects) {
      if (!sel) continue;
      const prev = sel.value;
      const opts = ['<option value="">全部学科</option>'];
      for (const s of facets.subjects) {
        opts.push(
          `<option value="${escapeHtml(s.code)}">${escapeHtml(subjectName(s.code))} (${s.count})</option>`
        );
      }
      sel.innerHTML = opts.join('');
      if (prev && facets.subjects.some((s) => s.code === prev)) {
        sel.value = prev;
      } else {
        sel.value = '';
      }
    }
  }

  // ---------- SVG 平移与缩放控制器 ----------
  function attachPanZoom(svgEl, contentGroup, width, height) {
    let scale = 1;
    let tx = 0;
    let ty = 0;
    let dragging = false;
    let startX = 0;
    let startY = 0;

    function applyTransform() {
      contentGroup.setAttribute('transform', `translate(${tx.toFixed(1)}, ${ty.toFixed(1)}) scale(${scale.toFixed(3)})`);
    }

    svgEl.addEventListener(
      'wheel',
      (e) => {
        e.preventDefault();
        const factor = e.deltaY < 0 ? 1.12 : 0.89;
        const next = Math.min(2.8, Math.max(0.45, scale * factor));
        const rect = svgEl.getBoundingClientRect();
        const cx = ((e.clientX - rect.left) / rect.width) * width;
        const cy = ((e.clientY - rect.top) / rect.height) * height;
        tx = cx - ((cx - tx) / scale) * next;
        ty = cy - ((cy - ty) / scale) * next;
        scale = next;
        applyTransform();
      },
      { passive: false }
    );

    svgEl.addEventListener('pointerdown', (e) => {
      if (e.target.closest('.atlas-node')) return;
      dragging = true;
      startX = e.clientX;
      startY = e.clientY;
      svgEl.setPointerCapture(e.pointerId);
    });

    svgEl.addEventListener('pointermove', (e) => {
      if (!dragging) return;
      const rect = svgEl.getBoundingClientRect();
      const dx = ((e.clientX - startX) / rect.width) * width;
      const dy = ((e.clientY - startY) / rect.height) * height;
      startX = e.clientX;
      startY = e.clientY;
      tx += dx;
      ty += dy;
      applyTransform();
    });

    const stopDrag = () => {
      dragging = false;
    };
    svgEl.addEventListener('pointerup', stopDrag);
    svgEl.addEventListener('pointercancel', stopDrag);
  }

  function buildStarBackground(width, height, seedPrefix) {
    const dots = [];
    for (let i = 0; i < 65; i += 1) {
      const x = (hashFloat(`${seedPrefix}_x_${i}`) * width).toFixed(1);
      const y = (hashFloat(`${seedPrefix}_y_${i}`) * height).toFixed(1);
      const r = (0.7 + hashFloat(`${seedPrefix}_r_${i}`) * 1.4).toFixed(1);
      const op = (0.18 + hashFloat(`${seedPrefix}_o_${i}`) * 0.52).toFixed(2);
      dots.push(`<circle cx="${x}" cy="${y}" r="${r}" fill="#e2e8f0" opacity="${op}" />`);
    }
    return dots.join('');
  }

  // =========================================================================
  // 1. 考点星云（Exam Point Starfield）
  // =========================================================================


  // Learning is optional. The graph paints immediately; the overlay uses its own fetch.
  let overlay, overlayTime=0;
  function learningOverlay() {
    if(!overlay||Date.now()-overlayTime>60000) {
      overlayTime=Date.now();
      overlay=fetch('/api/v2/learning?atlas=true',{headers:getAuthHeaders()})
        .then(r=>r.ok?r.json():null).catch(()=>null);
    }
    return overlay;
  }
  function addProgress(panel, row, isNode) {
    const slot=panel.querySelector('[data-learn]');
    if (!slot) return;
    const field=isNode?'node':'point';
    learningOverlay().then(data=>{
      if(!slot.isConnected||!data)return;
      const p=(isNode?data.nodes:data.weak).find(t=>t.code===row.code);
      if (!p)return;
      slot.innerHTML=`<div class="atlas-detail-block"><h4>我的练习</h4>
        <p>独立掌握度 ${p.mastery==null?'暂无记录':Number(p.mastery)+'%'} · 错 ${Number(p.wrong)} 次 · 不理解 ${Number(p.confused)} 次</p>
        <button type="button" class="btn btn-sm">回看错题（${Number(p.count)}）</button>
        ${p.prerequisites?.length?`<p>先修知识掌握度</p><div class="atlas-chips">${p.prerequisites.map(n=>`<button type="button" class="atlas-chip atlas-chip-btn" data-pre="${escapeHtml(n.code)}">${escapeHtml(n.name)} · ${n.mastery==null?'暂无记录':Number(n.mastery)+'%'}</button>`).join('')}</div>`:''}</div>`;
      slot.querySelector('button').onclick=()=>{
        window.spLearningFilter={[field]:row.name,subject:row.subject};
        document.getElementById('mistakesDrawer').classList.remove('hidden');
        document.getElementById('tabMistakesAll').click();
      };
      slot.querySelectorAll('[data-pre]').forEach(btn=>{
        btn.onclick=()=>openGalaxyByNode(btn.dataset.pre,row.subject,'');
      });
    });
  }
  function attachRings(graph) {
    learningOverlay().then(data=>{
      if (!data||graph!==localState.gxData)return;
      const mastery=new Map(data.nodes.map(n=>[n.code,n.mastery]));
      for(const node of graph.nodes||[]) {
        if (!mastery.has(node.code))continue;
        const value=mastery.get(node.code);
        node.learningColor=value==null?'#a8bbd5':value>=80?'#34d399':value>=50?'#fcd34d':'#fb7185';
      }
      els.gxSummary.insertAdjacentHTML('beforeend','<br>练习光环 · <span style="color:#a8bbd5">待练习</span> / <span style="color:#fb7185">未掌握</span> / <span style="color:#fcd34d">巩固中</span> / <span style="color:#34d399">已掌握</span>');
    });
  }
  window.addEventListener('sp-learning-change',()=>{
    overlay=null;
    localState.gxLoaded=false;
    localState.sfLoaded=false;
    if(localState.activeView==='galaxy')loadGalaxy({focusCode:localState.gxFocusCode});
    if(localState.activeView==='starfield')loadStarfield();
  });

  async function loadStarfield() {
    els.sfSummary.textContent = '正在测绘考点星云...';
    const params = new URLSearchParams();
    if (els.sfSubject.value) params.set('subject', els.sfSubject.value);
    if (els.sfGrade.value) params.set('grade_level', els.sfGrade.value);
    if (els.sfKeyword.value.trim()) params.set('keyword', els.sfKeyword.value.trim());
    params.set('limit', els.sfLimit.value || '100');

    try {
      const resp = await fetch(`/api/v2/atlas/exam-points?${params.toString()}`, {
        headers: getAuthHeaders(),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      localState.sfData = data;
      localState.sfLoaded = true;
      populateFacetOptions(data.facets);
      renderStarfield(data);
    } catch (err) {
      els.sfSummary.textContent = `加载考点星云失败：${err.message}`;
      showToast(`加载考点星云失败：${err.message}`, 'error');
    }
  }

  function isMobileViewport() {
    return window.matchMedia && window.matchMedia('(max-width: 768px)').matches;
  }

  let sfEngine = null;
  let sfSuppressAutoExpand = false;
  const sfHudState = {
    toolbarCollapsed: isMobileViewport(),
    detailCollapsed: isMobileViewport(),
    allHidden: false,
  };

  function syncSfTopbarOffset() {
    const topbar = document.querySelector('.topbar');
    const h = topbar ? Math.round(topbar.getBoundingClientRect().height) : 62;
    document.documentElement.style.setProperty('--sf-topbar-h', `${Math.max(62, h) + 14}px`);
  }

  function syncSfHudUi() {
    syncSfTopbarOffset();
    if (els.sfHudToolbar) {
      els.sfHudToolbar.classList.toggle('is-collapsed', sfHudState.toolbarCollapsed);
    }
    if (els.sfHudDetailWrap) {
      els.sfHudDetailWrap.classList.toggle('is-collapsed', sfHudState.detailCollapsed);
    }
    if (els.starfieldSection) {
      els.starfieldSection.classList.toggle('hud-all-hidden', sfHudState.allHidden);
    }
    if (localState.activeView === 'starfield') {
      document.body.classList.toggle('sf-hud-hidden', sfHudState.allHidden);
    }
    if (els.btnSfToggleToolbar) {
      els.btnSfToggleToolbar.classList.toggle('active', !sfHudState.toolbarCollapsed && !sfHudState.allHidden);
    }
    if (els.btnSfToggleDetail) {
      els.btnSfToggleDetail.classList.toggle('active', !sfHudState.detailCollapsed && !sfHudState.allHidden);
    }
    if (els.btnSfToggleAllHud) {
      els.btnSfToggleAllHud.textContent = sfHudState.allHidden ? '👁 恢复界面' : '👁 隐藏界面';
    }
  }

  function ensureStarfieldEngine() {
    if (sfEngine) return sfEngine;
    sfEngine = new Starfield3D(els.sfCanvas, {
      getClusterLabel: (subj, grade, count) => `${subjectName(subj)} · ${gradeName(grade)} (${count})`,
      onSelectNode: (item) => {
        renderStarfieldDetail(item);
        // 首次加载自动选中节点时，手机端不自动弹开详情遮挡星空；用户手动点击星辰时展开详情并与筛选互斥
        if (sfSuppressAutoExpand && isMobileViewport()) return;
        if (!sfHudState.allHidden) {
          let changed = false;
          if (sfHudState.detailCollapsed) {
            sfHudState.detailCollapsed = false;
            changed = true;
          }
          if (isMobileViewport() && !sfHudState.toolbarCollapsed) {
            sfHudState.toolbarCollapsed = true;
            changed = true;
          }
          if (changed) syncSfHudUi();
        }
      },
      onHoverNode: (item, pos) => {
        if (!els.sfHoverTip) return;
        if (!item || !pos) {
          els.sfHoverTip.classList.add('hidden');
          return;
        }
        const m = MASTERY_META[item.mastery_status] || MASTERY_META.unexplored;
        els.sfHoverTip.innerHTML =
          `<div class="sf-hover-tip-name">✦ ${escapeHtml(item.name)}</div>` +
          `<div class="sf-hover-tip-meta">${escapeHtml(item.code)} · ${escapeHtml(m.label)} · 题目 ${item.question_count ?? 0} 道</div>`;
        els.sfHoverTip.style.left = `${Math.round(pos.x)}px`;
        els.sfHoverTip.style.top = `${Math.round(pos.y)}px`;
        els.sfHoverTip.classList.remove('hidden');
      },
    });
    return sfEngine;
  }

  function renderStarfield(data) {
    const facets = data.facets || {};
    const nodes = data.nodes || [];
    const links = data.links || [];

    els.sfSummary.innerHTML =
      `全库已发布 <strong>${facets.exam_point_total ?? 0}</strong> 颗星辰 · ` +
      `当前命中 <strong>${data.total_matched ?? 0}</strong> 颗（展示 <strong>${nodes.length}</strong> 颗，星轨 <strong>${links.length}</strong> 条）`;

    const engine = ensureStarfieldEngine();
    engine.setData(data);
    engine.setActive(localState.activeView === 'starfield');

    if (nodes.length === 0) {
      els.sfDetail.innerHTML =
        '<div class="atlas-detail-placeholder">暂无匹配的考点星辰，可放宽学科/学段或清空搜索关键词后重新测绘。</div>';
      return;
    }

    // 默认选中聚焦考点或第一颗星辰展示详情
    const focusCode = localState.sfFocusCode;
    localState.sfFocusCode = '';
    if (focusCode && engine.focusByCode(focusCode, true)) {
      return;
    }
    const initialNode = nodes[0];
    if (initialNode) {
      sfSuppressAutoExpand = true;
      try {
        engine.selectNode(initialNode.id, false);
      } finally {
        sfSuppressAutoExpand = false;
      }
    }
  }

  function renderStarfieldDetail(ep) {
    const m = MASTERY_META[ep.mastery_status] || MASTERY_META.unexplored;
    const pitfallsHtml = (ep.common_pitfalls || []).length
      ? `<ul>${ep.common_pitfalls.map((p) => `<li>${renderStemHtml(p)}</li>`).join('')}</ul>`
      : '<p class="atlas-muted">暂无通用易错点记录</p>';
    const tipsHtml = (ep.general_tips || []).length
      ? `<ul>${ep.general_tips.map((t) => `<li>${renderStemHtml(t)}</li>`).join('')}</ul>`
      : '<p class="atlas-muted">暂无通用解题策略</p>';
    const knHtml = (ep.knowledge_nodes || []).length
      ? ep.knowledge_nodes
          .map(
            (kn) =>
              `<button type="button" class="atlas-chip atlas-chip-btn atlas-chip-galaxy" ` +
              `data-kn-code="${escapeHtml(kn.code)}" data-subj="${escapeHtml(ep.subject)}" data-grade="${escapeHtml(ep.grade_level)}" ` +
              `title="跳转至知识星河查看先修与后继链路">☄ ${escapeHtml(kn.name)}</button>`
          )
          .join('')
      : '<span class="atlas-muted">未映射知识节点</span>';

    els.sfDetail.innerHTML = `
      <div class="atlas-detail-head">
        <span class="atlas-status-dot" style="background:${m.color};"></span>
        <div>
          <h3 class="atlas-detail-title">${escapeHtml(ep.name)}</h3>
          <div class="atlas-detail-meta">
            <span>${escapeHtml(ep.code)}</span> ·
            <span>${escapeHtml(subjectName(ep.subject))}</span> ·
            <span>${escapeHtml(gradeName(ep.grade_level))}</span> ·
            <span>${escapeHtml(m.label)}</span>
          </div>
        </div>
      </div>

      <div data-learn></div>
      ${ep.definition_md ? `<div class="atlas-detail-block"><h4>考点定义与掌握要求</h4><div class="atlas-md">${renderStemHtml(ep.definition_md)}</div></div>` : ''}
      ${ep.distinguish_hint ? `<div class="atlas-detail-block"><h4>辨析提示</h4><div class="atlas-md">${renderStemHtml(ep.distinguish_hint)}</div></div>` : ''}

      <div class="atlas-detail-block">
        <h4>通用策略与掌握标准</h4>
        ${tipsHtml}
      </div>

      <div class="atlas-detail-block">
        <h4>常见易错点</h4>
        ${pitfallsHtml}
      </div>

      <div class="atlas-detail-block">
        <h4>映射知识星团（点击跳转星河溯源）</h4>
        <div class="atlas-chips">${knHtml}</div>
      </div>

      ${buildTextbookRefsHtml(ep.textbook_refs)}

      <div class="atlas-detail-actions">
        <button type="button" class="btn btn-sm" id="lrSfPaper">按考点组卷</button>
        <button type="button" class="btn btn-primary btn-sm" id="btnSfJumpQbank">
          📚 进入题库刷此考点（${ep.question_count} 题）
        </button>
      </div>
    `;

    addProgress(els.sfDetail,ep,false);
    const printBtn=els.sfDetail.querySelector('#lrSfPaper');
    if(printBtn)printBtn.onclick=()=>window.openExamPaper({point:ep.code});
    els.sfDetail.querySelectorAll('.atlas-chip-galaxy').forEach((btn) => {
      btn.addEventListener('click', () => {
        openGalaxyByNode(btn.dataset.knCode, btn.dataset.subj, btn.dataset.grade);
      });
    });

    const jumpBtn = els.sfDetail.querySelector('#btnSfJumpQbank');
    if (jumpBtn) {
      jumpBtn.addEventListener('click', () => {
        openQbankByExamPoint(ep.code, ep.subject, ep.grade_level);
      });
    }
  }

  function openStarfieldByExamPoint(epCode, subject, gradeLevel) {
    localState.sfFocusCode = epCode || '';
    if (subject && els.sfSubject && Array.from(els.sfSubject.options).some((o) => o.value === subject)) {
      els.sfSubject.value = subject;
    } else if (els.sfSubject) {
      els.sfSubject.value = '';
    }
    if (gradeLevel && els.sfGrade) {
      els.sfGrade.value = gradeLevel;
    } else if (els.sfGrade) {
      els.sfGrade.value = '';
    }
    if (els.sfKeyword) els.sfKeyword.value = epCode || '';
    switchView('starfield', { skipAutoLoad: true });
    loadStarfield();
  }

  // =========================================================================
  // 2. 知识星河（Knowledge Galaxy · DAG）
  // =========================================================================

  function openGalaxyByNode(knCode, subject, gradeLevel) {
    localState.gxFocusCode = knCode || '';
    localState.gxNodeType = '';
    syncGxTypePillActiveUi();
    if (subject && els.gxSubject && Array.from(els.gxSubject.options).some((o) => o.value === subject)) {
      els.gxSubject.value = subject;
    }
    if (gradeLevel && els.gxGrade) {
      els.gxGrade.value = gradeLevel;
    }
    if (els.gxKeyword) els.gxKeyword.value = '';
    switchView('galaxy', { skipAutoLoad: true });
    loadGalaxy({ focusCode: knCode });
  }

  function updateGxTypePillCounts(facets) {
    if (!els.gxTypePills) return;
    const list = (facets && Array.isArray(facets.node_types) && facets.node_types) || [];
    const map = new Map(list.map((it) => [it.code, Number(it.count) || 0]));
    const total = list.reduce((sum, it) => sum + (Number(it.count) || 0), 0) || (facets && Number(facets.knowledge_node_total)) || 0;
    const allEl = els.gxTypePills.querySelector('[data-type-cnt="all"]');
    if (allEl && total > 0) allEl.textContent = `(${total})`;
    ['concept', 'experiment', 'skill'].forEach((nt) => {
      const cntEl = els.gxTypePills.querySelector(`[data-type-cnt="${nt}"]`);
      if (cntEl) {
        const cnt = map.get(nt);
        cntEl.textContent = map.has(nt) ? `(${cnt})` : '';
      }
    });
  }

  function syncGxTypePillActiveUi() {
    if (!els.gxTypePills) return;
    els.gxTypePills.querySelectorAll('.gx-type-pill').forEach((btn) => {
      btn.classList.toggle('active', (btn.dataset.nodeType || '') === (localState.gxNodeType || ''));
    });
  }

  let gxLoadSeq = 0;
  let gxLoadController = null;

  async function loadGalaxy({ focusCode = '' } = {}) {
    const seq = ++gxLoadSeq;
    if (gxLoadController) {
      try {
        gxLoadController.abort();
      } catch (_e) {
        // ignore abort errors
      }
    }
    const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
    gxLoadController = controller;

    els.gxSummary.textContent = '正在绘制知识星河 DAG...';
    localState.gxFocusCode = focusCode || '';
    const params = new URLSearchParams();
    if (focusCode) {
      params.set('focus_code', focusCode);
      params.set('expand_neighbors', 'true');
    } else {
      if (els.gxSubject.value) params.set('subject', els.gxSubject.value);
      if (els.gxGrade.value) params.set('grade_level', els.gxGrade.value);
      if (els.gxKeyword.value.trim()) params.set('keyword', els.gxKeyword.value.trim());
      if (localState.gxNodeType) params.set('node_type', localState.gxNodeType);
    }
    params.set('limit', els.gxLimit.value || '15000');

    try {
      const fetchOpts = { headers: getAuthHeaders() };
      if (controller) fetchOpts.signal = controller.signal;
      const resp = await fetch(`/api/v2/atlas/knowledge-graph?${params.toString()}`, fetchOpts);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      if (seq !== gxLoadSeq) return;
      localState.gxData = data;
      localState.gxLoaded = true;
      populateFacetOptions(data.facets);
      updateGxTypePillCounts(data.facets);
      syncGxTypePillActiveUi();
      renderGalaxy(data);
    } catch (err) {
      if (err && err.name === 'AbortError') return;
      if (seq !== gxLoadSeq) return;
      els.gxSummary.textContent = `加载知识星河失败：${err.message}`;
      showToast(`加载知识星河失败：${err.message}`, 'error');
    }
  }

  let gxEngine = null;
  let gxNodeById = new Map();
  let gxSuppressAutoExpand = false;
  const gxHudState = {
    toolbarCollapsed: isMobileViewport(),
    detailCollapsed: isMobileViewport(),
    allHidden: false,
  };

  function syncGxHudUi() {
    syncSfTopbarOffset();
    if (els.gxHudToolbar) {
      els.gxHudToolbar.classList.toggle('is-collapsed', gxHudState.toolbarCollapsed);
    }
    if (els.gxHudDetailWrap) {
      els.gxHudDetailWrap.classList.toggle('is-collapsed', gxHudState.detailCollapsed);
    }
    if (els.galaxySection) {
      els.galaxySection.classList.toggle('hud-all-hidden', gxHudState.allHidden);
    }
    if (localState.activeView === 'galaxy') {
      document.body.classList.toggle('sf-hud-hidden', gxHudState.allHidden);
    }
    if (els.btnGxToggleToolbar) {
      els.btnGxToggleToolbar.classList.toggle('active', !gxHudState.toolbarCollapsed && !gxHudState.allHidden);
    }
    if (els.btnGxToggleDetail) {
      els.btnGxToggleDetail.classList.toggle('active', !gxHudState.detailCollapsed && !gxHudState.allHidden);
    }
    if (els.btnGxToggleAllHud) {
      els.btnGxToggleAllHud.textContent = gxHudState.allHidden ? '👁 恢复界面' : '👁 隐藏界面';
    }
  }

  function ensureGalaxyEngine() {
    if (gxEngine) return gxEngine;
    gxEngine = new Galaxy3D(els.gxCanvas, {
      getStreamLabel: (subj, count) => `${subjectName(subj)} 星河 (${count})`,
      onSelectNode: (item) => {
        selectGalaxyNode(item);
        if (gxSuppressAutoExpand && isMobileViewport()) return;
        if (!gxHudState.allHidden) {
          let changed = false;
          if (gxHudState.detailCollapsed) {
            gxHudState.detailCollapsed = false;
            changed = true;
          }
          if (isMobileViewport() && !gxHudState.toolbarCollapsed) {
            gxHudState.toolbarCollapsed = true;
            changed = true;
          }
          if (changed) syncGxHudUi();
        }
      },
      onHoverNode: (item, pos) => {
        if (!els.gxHoverTip) return;
        if (!item || !pos) {
          els.gxHoverTip.classList.add('hidden');
          return;
        }
        const tm = nodeTypeMeta(item.node_type);
        els.gxHoverTip.innerHTML =
          `<div class="sf-hover-tip-name">${tm.icon} ${escapeHtml(item.name)} <span class="gx-tip-type ${tm.cls}">${escapeHtml(tm.short)}</span></div>` +
          `<div class="sf-hover-tip-meta">${escapeHtml(item.code)} · ${escapeHtml(subjectName(item.subject))} · ${escapeHtml(gradeName(item.grade_level))} · 先修 ${item.prereq_count ?? 0} / 后继 ${item.successor_count ?? 0}</div>`;
        els.gxHoverTip.style.left = `${Math.round(pos.x)}px`;
        els.gxHoverTip.style.top = `${Math.round(pos.y)}px`;
        els.gxHoverTip.classList.remove('hidden');
      },
    });
    return gxEngine;
  }

  function renderGalaxy(data) {
    const facets = data.facets || {};
    const nodes = data.nodes || [];
    const edges = data.edges || [];

    const focusTip = localState.gxFocusCode
      ? ` · <span class="atlas-focus-badge">聚焦星团 ${escapeHtml(localState.gxFocusCode)}</span>`
      : '';

    const tbTotal = Number(facets.textbook_total);
    const tbTip = Number.isFinite(tbTotal) && tbTotal > 0 ? ` · 教材 <strong>${tbTotal}</strong> 本` : '';

    els.gxSummary.innerHTML =
      `全库知识星团 <strong>${facets.knowledge_node_total ?? 0}</strong> 个 · 星轨 <strong>${facets.knowledge_edge_total ?? 0}</strong> 条 · ` +
      `当前命中 <strong>${data.total_matched ?? 0}</strong> 个（展示 <strong>${nodes.length}</strong> 节点 / <strong>${edges.length}</strong> 条星轨）${tbTip}${focusTip}`;

    attachRings(data);
    gxNodeById = new Map(nodes.map((n) => [n.id, n]));
    if (els.gxHoverTip) els.gxHoverTip.classList.add('hidden');
    const engine = ensureGalaxyEngine();
    engine.setActive(localState.activeView === 'galaxy');
    engine.setData(data);

    if (nodes.length === 0) {
      const typeLabel = localState.gxNodeType ? `「${nodeTypeMeta(localState.gxNodeType).label}」` : '';
      els.gxDetail.innerHTML =
        `<div class="atlas-detail-placeholder">当前筛选条件下暂无${escapeHtml(typeLabel)}匹配的知识星团，可切换「全部类型」或放宽学科/学段后重新绘制。</div>`;
      return;
    }

    const focusId = data.focus_node_id && gxNodeById.has(data.focus_node_id) ? data.focus_node_id : null;
    if (focusId) {
      engine.selectNode(focusId, true);
    } else if (nodes[0]) {
      gxSuppressAutoExpand = true;
      try {
        engine.selectNode(nodes[0].id, false);
      } finally {
        gxSuppressAutoExpand = false;
      }
    }
  }

  async function selectGalaxyNode(node) {
    if (!node) return;
    if (gxEngine) {
      gxEngine.setTraceHighlight(node.id, [], []);
    }

    const mountedEpsHtml = (node.exam_points || []).length
      ? node.exam_points
          .map(
            (ep) => `
              <div class="atlas-ep-row">
                <button type="button" class="atlas-chip atlas-chip-btn btn-gx-to-sf"
                  data-ep-code="${escapeHtml(ep.code)}" data-subj="${escapeHtml(ep.subject || node.subject)}"
                  data-grade="${escapeHtml(ep.grade_level || node.grade_level)}" title="在考点星云中查看此考点">
                  ✦ ${escapeHtml(ep.name)}
                </button>
                <button type="button" class="btn btn-ghost btn-xs btn-gx-ep-qbank"
                  data-ep-code="${escapeHtml(ep.code)}" data-subj="${escapeHtml(ep.subject || node.subject)}"
                  data-grade="${escapeHtml(ep.grade_level || node.grade_level)}">
                  📚 ${ep.question_count ?? 0} 题
                </button>
              </div>
            `
          )
          .join('')
      : '<span class="atlas-muted">暂无挂载考点</span>';

    const tm = nodeTypeMeta(node.node_type);
    const dotColor =
      node.node_type === 'experiment' || node.node_type === 'skill'
        ? tm.color
        : SUBJECT_COLORS[node.subject] || '#60a5fa';
    const textbookRefsHtml = buildTextbookRefsHtml(node);
    const sourceRefHtml = buildSourceRefHtml(node);
    const gxEdges = (localState.gxData && Array.isArray(localState.gxData.edges) && localState.gxData.edges) || [];
    const semanticNeighbors = collectSemanticNeighbors(node, gxEdges, gxNodeById);
    const semanticNeighborsHtml = semanticNeighbors.length
      ? `<div class="atlas-detail-block">
          <h4>关联实验 / 技能 / 语义关系（${semanticNeighbors.length}）</h4>
          <ul class="atlas-ancestor-list">${semanticNeighbors
            .map((item) => {
              const otherMeta = nodeTypeMeta(item.node.node_type);
              return (
                `<li><button type="button" class="atlas-link-item gx-semantic-jump" data-nid="${escapeHtml(item.node.id)}" data-code="${escapeHtml(item.node.code)}">` +
                `<span class="${item.cls}">${escapeHtml(item.label)}</span> ${otherMeta.icon} <strong>${escapeHtml(item.node.name)}</strong> <span class="atlas-muted">(${escapeHtml(item.node.code)})</span>` +
                `</button></li>`
              );
            })
            .join('')}</ul>
        </div>`
      : '';

    els.gxDetail.innerHTML = `
      <div class="atlas-detail-head">
        <span class="atlas-status-dot" style="background:${dotColor};box-shadow:0 0 10px ${dotColor};"></span>
        <div style="min-width:0;flex:1;">
          <div class="gx-detail-title-row">
            <h3 class="atlas-detail-title">${escapeHtml(node.name)}</h3>
            <span class="gx-node-type-badge ${tm.cls}">${escapeHtml(tm.label)}</span>
          </div>
          <div class="atlas-detail-meta">
            <span>${escapeHtml(node.code)}</span> ·
            <span>${escapeHtml(subjectName(node.subject))}</span> ·
            <span>${escapeHtml(gradeName(node.grade_level))}</span>
            ${node.grade_detail ? ` · <span>${escapeHtml(node.grade_detail)}</span>` : ''}
          </div>
          <div class="atlas-stat-pills">
            <span>先修 ${node.prereq_count ?? 0}</span>
            <span>后继 ${node.successor_count ?? 0}</span>
            <span>考点 ${node.exam_point_count ?? 0}</span>
            <span>题库 ${node.question_count ?? 0} 题</span>
          </div>
        </div>
      </div>
      <div data-learn></div>
      ${textbookRefsHtml}
      ${sourceRefHtml}
      ${semanticNeighborsHtml}
      <div class="atlas-detail-block">
        <h4>先修溯源路径（1~3 跳 DAG 前置依赖，点击飞向溯源）</h4>
        <div id="gxAncestorsBox" class="atlas-muted">正在溯源前置知识...</div>
      </div>
      <div class="atlas-detail-block">
        <h4>直接后继与关联解锁（点击飞向下游）</h4>
        <div id="gxSuccessorsBox" class="atlas-muted">正在加载后继节点...</div>
      </div>
      <div class="atlas-detail-block">
        <h4>挂载标准考点（${node.exam_point_count}）</h4>
        <div class="atlas-ep-list" id="gxMountedEps">${mountedEpsHtml}</div>
      </div>
      <div class="atlas-detail-actions">
        <button type="button" class="btn btn-primary btn-sm" id="btnGxJumpQbank">
          📚 进入题库刷此知识点（${node.question_count ?? 0} 题）
        </button>
      </div>
    `;

    addProgress(els.gxDetail,node,true);
    els.gxDetail.querySelectorAll('.gx-semantic-jump').forEach((btn) => {
      btn.addEventListener('click', () => {
        if (gxEngine && gxEngine.focusById(btn.dataset.nid, true)) {
          return;
        }
        openGalaxyByNode(btn.dataset.code, node.subject, node.grade_level);
      });
    });

    els.gxDetail.querySelectorAll('.btn-gx-to-sf').forEach((btn) => {
      btn.addEventListener('click', () => {
        openStarfieldByExamPoint(btn.dataset.epCode, btn.dataset.subj, btn.dataset.grade);
      });
    });

    els.gxDetail.querySelectorAll('.btn-gx-ep-qbank').forEach((btn) => {
      btn.addEventListener('click', () => {
        openQbankByExamPoint(btn.dataset.epCode, btn.dataset.subj, btn.dataset.grade);
      });
    });

    const gxQbankBtn = els.gxDetail.querySelector('#btnGxJumpQbank');
    if (gxQbankBtn) {
      gxQbankBtn.addEventListener('click', () => {
        openQbankByKnowledgeNode(node.code, node.subject, node.grade_level);
      });
    }

    try {
      const resp = await fetch(`/api/v2/atlas/knowledge-nodes/${node.id}/ancestors?max_depth=3`, {
        headers: getAuthHeaders(),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const ancData = await resp.json();
      const ancestors = ancData.ancestors || [];
      const successors = ancData.successors || [];

      if (gxEngine) {
        gxEngine.setTraceHighlight(
          node.id,
          ancestors.map((a) => a.id),
          successors.map((s) => s.id)
        );
      }

      const box = els.gxDetail.querySelector('#gxAncestorsBox');
      if (box) {
        if (ancestors.length === 0) {
          box.innerHTML = '<span class="atlas-muted">该节点为核心基础起点（无更前置先修依赖）。</span>';
        } else {
          box.innerHTML = `<ul class="atlas-ancestor-list">${ancestors
            .map(
              (a) =>
                `<li><button type="button" class="atlas-link-item" data-nid="${escapeHtml(a.id)}" data-code="${escapeHtml(a.code)}">` +
                `<span class="atlas-depth-tag">前置 ${a.depth} 跳</span> <strong>${escapeHtml(a.name)}</strong> <span class="atlas-muted">(${escapeHtml(a.code)})</span>` +
                `</button></li>`
            )
            .join('')}</ul>`;
          box.querySelectorAll('.atlas-link-item').forEach((btn) => {
            btn.addEventListener('click', () => {
              if (gxEngine && gxEngine.focusById(btn.dataset.nid, true)) {
                return;
              }
              openGalaxyByNode(btn.dataset.code, node.subject, node.grade_level);
            });
          });
        }
      }

      const succBox = els.gxDetail.querySelector('#gxSuccessorsBox');
      if (succBox) {
        if (successors.length === 0) {
          succBox.innerHTML = '<span class="atlas-muted">暂无直接后继节点（阶段性综合/终点知识）。</span>';
        } else {
          succBox.innerHTML = `<ul class="atlas-ancestor-list">${successors
            .map((s) => {
              const rel = s.relation_type || 'RELATED';
              const meta = RELATION_META[rel] || RELATION_META.RELATED;
              const sMeta = nodeTypeMeta(s.node_type);
              const tagLabel = rel === 'VERIFIES' && s.node_type === 'experiment' ? '关联实验' : meta.outLabel;
              return (
                `<li><button type="button" class="atlas-link-item" data-nid="${escapeHtml(s.id)}" data-code="${escapeHtml(s.code)}">` +
                `<span class="${meta.cls}">${escapeHtml(tagLabel)}</span> ${sMeta.icon !== '☄' ? `${sMeta.icon} ` : ''}<strong>${escapeHtml(s.name)}</strong> <span class="atlas-muted">(${escapeHtml(s.code)})</span>` +
                `</button></li>`
              );
            })
            .join('')}</ul>`;
          succBox.querySelectorAll('.atlas-link-item').forEach((btn) => {
            btn.addEventListener('click', () => {
              if (gxEngine && gxEngine.focusById(btn.dataset.nid, true)) {
                return;
              }
              openGalaxyByNode(btn.dataset.code, node.subject, node.grade_level);
            });
          });
        }
      }
    } catch {
      const box = els.gxDetail.querySelector('#gxAncestorsBox');
      if (box) box.textContent = '先修溯源暂时不可用';
      const succBox = els.gxDetail.querySelector('#gxSuccessorsBox');
      if (succBox) succBox.textContent = '后继查询暂时不可用';
    }
  }

  // =========================================================================
  // 3. 公共题库（星港任务发射台 + 难度光谱 + Bento 题卡 + 沉浸刷题舱）
  // =========================================================================

  const DIFF_LABELS = {
    1: '入门',
    2: '基础',
    3: '标准',
    4: '挑战',
    5: '压轴',
  };

  function diffLabel(d) {
    const lv = Math.max(1, Math.min(5, Number(d) || 3));
    return `${'★'.repeat(lv)} ${DIFF_LABELS[lv] || '标准'}`;
  }

  function updateConqueredStatUi() {
    if (els.qbConqueredStat) {
      els.qbConqueredStat.innerHTML = `🏆 已斩获 <strong>${localState.qbConqueredIds.size}</strong> 题`;
    }
  }
  updateConqueredStatUi();

  function syncLinkBannerUi() {
    if (!els.qbLinkBanner || !els.qbLinkBannerText) return;
    const ep = (els.qbExamPoint && els.qbExamPoint.value.trim()) || '';
    const kn = (els.qbKnowledgeNode && els.qbKnowledgeNode.value.trim()) || '';
    if (!ep && !kn) {
      els.qbLinkBanner.classList.add('hidden');
      return;
    }
    els.qbLinkBanner.classList.remove('hidden');
    if (ep) {
      els.qbLinkBannerText.textContent = `✦ 已从考点星云锁定考点：${ep}`;
      if (els.qbBackToAtlas) els.qbBackToAtlas.textContent = '返回考点星云';
    } else {
      els.qbLinkBannerText.textContent = `☄ 已从知识星河锁定知识点：${kn}`;
      if (els.qbBackToAtlas) els.qbBackToAtlas.textContent = '返回知识星河';
    }
  }

  function syncDiffSpectrumActiveUi() {
    if (!els.qbDiffSpectrum || !els.qbDifficulty) return;
    const cur = els.qbDifficulty.value || '';
    els.qbDiffSpectrum.querySelectorAll('.qb-diff-pill').forEach((pill) => {
      pill.classList.toggle('active', (pill.dataset.diff || '') === cur);
    });
  }

  function updateDiffSpectrumCounts(diffCounts, diffTotal) {
    if (!els.qbDiffSpectrum) return;
    const allEl = els.qbDiffSpectrum.querySelector('[data-cnt="all"]');
    if (allEl) allEl.textContent = String(diffTotal ?? 0);
    for (let d = 1; d <= 5; d += 1) {
      const el = els.qbDiffSpectrum.querySelector(`[data-cnt="${d}"]`);
      if (el) el.textContent = String((diffCounts && diffCounts[String(d)]) ?? 0);
    }
  }

  function buildQbankQueryParams({ page = 1, pageSize = 12, sort = localState.qbSort } = {}) {
    const params = new URLSearchParams();
    if (els.qbSubject && els.qbSubject.value) params.set('subject', els.qbSubject.value);
    if (els.qbGrade && els.qbGrade.value) params.set('grade_level', els.qbGrade.value);
    if (els.qbType && els.qbType.value) params.set('question_type', els.qbType.value);
    if (els.qbDifficulty && els.qbDifficulty.value) params.set('difficulty', els.qbDifficulty.value);
    if (els.qbExamPoint && els.qbExamPoint.value.trim()) {
      params.set('exam_point_code', els.qbExamPoint.value.trim());
    }
    if (els.qbKnowledgeNode && els.qbKnowledgeNode.value.trim()) {
      params.set('knowledge_node_code', els.qbKnowledgeNode.value.trim());
    }
    if (els.qbKeyword && els.qbKeyword.value.trim()) {
      params.set('keyword', els.qbKeyword.value.trim());
    }
    if (sort && sort !== 'default') params.set('sort', sort);
    params.set('page', String(page));
    params.set('page_size', String(pageSize));
    return params;
  }

  function openQbankByExamPoint(epCode, subject, gradeLevel) {
    localState.qbExamPointCode = epCode || '';
    localState.qbKnowledgeNodeCode = '';
    localState.qbLastAtlasOrigin = 'starfield';
    els.qbExamPoint.value = epCode || '';
    if (els.qbKnowledgeNode) els.qbKnowledgeNode.value = '';
    if (subject && els.qbSubject && Array.from(els.qbSubject.options).some((o) => o.value === subject)) {
      els.qbSubject.value = subject;
    } else if (els.qbSubject) {
      els.qbSubject.value = '';
    }
    if (gradeLevel && els.qbGrade) els.qbGrade.value = gradeLevel;
    localState.qbPage = 1;
    syncLinkBannerUi();
    switchView('qbank');
    loadQbank(1);
  }

  function openQbankByKnowledgeNode(knCode, subject, gradeLevel) {
    localState.qbKnowledgeNodeCode = knCode || '';
    localState.qbExamPointCode = '';
    localState.qbLastAtlasOrigin = 'galaxy';
    els.qbExamPoint.value = '';
    if (els.qbKnowledgeNode) els.qbKnowledgeNode.value = knCode || '';
    if (subject && els.qbSubject && Array.from(els.qbSubject.options).some((o) => o.value === subject)) {
      els.qbSubject.value = subject;
    } else if (els.qbSubject) {
      els.qbSubject.value = '';
    }
    if (gradeLevel && els.qbGrade) els.qbGrade.value = gradeLevel;
    localState.qbPage = 1;
    syncLinkBannerUi();
    switchView('qbank');
    loadQbank(1);
  }

  async function loadQbank(page = localState.qbPage) {
    localState.qbPage = page;
    syncLinkBannerUi();
    syncDiffSpectrumActiveUi();
    els.qbSummary.textContent = '正在扫描星港题库...';

    const params = buildQbankQueryParams({ page, pageSize: 12, sort: localState.qbSort });

    try {
      const resp = await fetch(`/api/v2/questions?${params.toString()}`, {
        headers: getAuthHeaders(),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      localState.qbLoaded = true;
      localState.qbItems = data.items || [];
      populateFacetOptions(data.facets);
      updateDiffSpectrumCounts(data.difficulty_counts, data.difficulty_total ?? data.total);
      renderQbank(data);
    } catch (err) {
      els.qbSummary.textContent = `加载公共题库失败：${err.message}`;
      showToast(`加载公共题库失败：${err.message}`, 'error');
    }
  }

  function renderQbank(data) {
    const facets = data.facets || {};
    const items = data.items || [];
    const curDiffText = els.qbDifficulty && els.qbDifficulty.value
      ? ` · 难度：${diffLabel(els.qbDifficulty.value)}`
      : '';
    els.qbSummary.innerHTML =
      `全库已发布公共题 <strong>${facets.question_total ?? 0}</strong> 道 · ` +
      `当前命中 <strong>${data.total ?? 0}</strong> 道${escapeHtml(curDiffText)}（第 ${data.page}/${Math.max(1, data.total_pages || 1)} 页）`;

    if (items.length === 0) {
      els.qbList.innerHTML = `
        <div class="qbank-empty" style="grid-column:1 / -1;">
          <p style="font-size:15px;font-weight:700;color:#334155;">当前筛选条件下暂无已发布公共题目</p>
          <p style="font-size:13px;color:#64748b;margin-top:6px;">可点击上方「全部难度」或放宽学科/学段筛选条件重新扫描。</p>
        </div>`;
      els.qbPagination.innerHTML = '';
      return;
    }

    els.qbList.innerHTML = items
      .map((q, idx) => {
        const diffLv = Math.max(1, Math.min(5, Number(q.difficulty) || 3));
        const conquered = localState.qbConqueredIds.has(q.id);
        const epChips = (q.exam_points || [])
          .map(
            (ep) =>
              `<button type="button" class="qbank-ep-pill" data-ep="${escapeHtml(ep.code)}" data-subj="${escapeHtml(q.subject)}" data-grade="${escapeHtml(q.grade_level)}" title="点击在考点星云中查看此考点">✦ ${escapeHtml(ep.name)}</button>`
          )
          .join('');
        const knChips = (q.knowledge_nodes || [])
          .map(
            (kn) =>
              `<button type="button" class="qbank-kn-pill" data-kn="${escapeHtml(kn.code)}" data-subj="${escapeHtml(kn.subject || q.subject)}" data-grade="${escapeHtml(kn.grade_level || q.grade_level)}" title="点击跳转知识星河溯源先修链">☄ ${escapeHtml(kn.name)}</button>`
          )
          .join('');
        return `
          <article class="qb-bento-card grade-${escapeHtml(q.grade_level || 'high_school')} diff-${diffLv} ${conquered ? 'is-conquered' : ''}" data-qid="${q.id}">
            <div class="qb-card-top">
              <div class="qbank-card-meta">
                <span class="tag tag-subject">${escapeHtml(subjectName(q.subject))}</span>
                <span class="tag tag-grade">${escapeHtml(gradeName(q.grade_level))}</span>
                <span class="tag">${escapeHtml(typeName(q.task_type || q.question_type))}</span>
                <span class="qb-diff-chip d${diffLv}" title="难度 ${diffLv}/5">${diffLabel(diffLv)}</span>
                ${q.grade_detail ? `<span class="qbank-detail-tag">${escapeHtml(q.grade_detail)}</span>` : ''}
              </div>
              ${conquered ? '<span class="qb-conquered-badge">✓ 已斩获</span>' : ''}
            </div>
            <div class="qb-bento-stem">${renderStemHtml(q.stem_md)}</div>
            ${epChips || knChips ? `<div class="qbank-eps">${epChips}${knChips}</div>` : ''}
            <div class="qbank-actions">
              <button type="button" class="btn btn-primary btn-sm btn-qb-pod" data-idx="${idx}">🚀 进入演练舱</button>
              <button type="button" class="btn btn-sm btn-qb-solve" data-qid="${q.id}">✨ AI 精讲</button>
              <button type="button" class="btn btn-ghost btn-sm btn-qb-mistake" data-qid="${q.id}">⭐ 收藏</button>
            </div>
          </article>
        `;
      })
      .join('');

    els.qbList.querySelectorAll('.btn-qb-pod').forEach((btn) => {
      btn.addEventListener('click', () => {
        const idx = Number(btn.dataset.idx) || 0;
        openPracticePod({
          mode: 'single',
          queue: localState.qbItems,
          startIndex: idx,
        });
      });
    });

    els.qbList.querySelectorAll('.btn-qb-solve').forEach((btn) => {
      btn.addEventListener('click', () => {
        const qid = btn.dataset.qid;
        switchView('solve');
        if (typeof onSolvePublishedQuestion === 'function') {
          onSolvePublishedQuestion(qid);
        }
      });
    });

    els.qbList.querySelectorAll('.btn-qb-mistake').forEach((btn) => {
      btn.addEventListener('click', () => {
        if (typeof onSavePublishedMistake === 'function') {
          onSavePublishedMistake(btn.dataset.qid);
        }
      });
    });

    els.qbList.querySelectorAll('.qbank-ep-pill').forEach((btn) => {
      btn.addEventListener('click', () => {
        openStarfieldByExamPoint(btn.dataset.ep, btn.dataset.subj, btn.dataset.grade);
      });
    });

    els.qbList.querySelectorAll('.qbank-kn-pill').forEach((btn) => {
      btn.addEventListener('click', () => {
        openGalaxyByNode(btn.dataset.kn, btn.dataset.subj, btn.dataset.grade);
      });
    });

    // 分页条
    const totalPages = data.total_pages || 1;
    els.qbPagination.innerHTML = `
      <button type="button" class="btn btn-sm" id="qbPrevPage" ${data.page <= 1 ? 'disabled' : ''}>上一页</button>
      <span class="qbank-page-info">第 ${data.page} / ${totalPages} 页</span>
      <button type="button" class="btn btn-sm" id="qbNextPage" ${data.page >= totalPages ? 'disabled' : ''}>下一页</button>
    `;
    const prevBtn = $('qbPrevPage');
    const nextBtn = $('qbNextPage');
    if (prevBtn) prevBtn.addEventListener('click', () => loadQbank(Math.max(1, data.page - 1)));
    if (nextBtn) nextBtn.addEventListener('click', () => loadQbank(Math.min(totalPages, data.page + 1)));
  }

  // ---------- 沉浸式刷题舱 + 透明手写草稿板 + 盲盒 / 5 题限时冲刺 ----------
  const podState = {
    open: false,
    mode: 'single', // 'single' | 'blindbox' | 'sprint'
    queue: [],
    index: 0,
    timerId: null,
    elapsedSec: 0,
    sprintConquered: new Set(),
    answers: new Map(), // qid -> { raw, status: 'correct' | 'wrong' | 'review', message }
    selectedChoice: '',
    detailCache: new Map(),
    aiCache: new Map(), // qid -> { solveId, revision, status, statusText, ideaMd, stepsMap, stepOrder, answerMd, pitfalls, followups }
    aiAbort: null,
    aiStreamingQid: '',
    aiWide: false,
  };

  function abortPodInlineAi() {
    if (podState.aiAbort) {
      try {
        podState.aiAbort.abort();
      } catch {
        // ignore
      }
      podState.aiAbort = null;
    }
    podState.aiStreamingQid = '';
  }

  function syncPodAiWideUi() {
    const body = els.qbPodModal && els.qbPodModal.querySelector('.qb-pod-body');
    if (body) body.classList.toggle('ai-wide', podState.aiWide);
    if (els.btnPodAiWide) {
      els.btnPodAiWide.textContent = podState.aiWide ? '⤡ 还原' : '⤢ 宽屏';
    }
  }

  function renderPodAiFollowups(aiEntry) {
    if (!els.qbPodAiFollowup || !els.qbPodFollowupList) return;
    const ready = aiEntry && (aiEntry.status === 'done' || aiEntry.ideaMd || aiEntry.stepOrder.length > 0);
    els.qbPodAiFollowup.classList.toggle('hidden', !ready);
    if (!ready) return;
    const list = aiEntry.followups || [];
    if (!list.length) {
      els.qbPodFollowupList.innerHTML = '';
      return;
    }
    els.qbPodFollowupList.innerHTML = list
      .map(
        (fu) => `
          <div class="qb-ai-fu-item">
            <div class="qb-ai-fu-q">🙋 ${escapeHtml(fu.question)}</div>
            <div class="qb-ai-fu-a">${fu.answer ? renderStemHtml(fu.answer) : '<span class="atlas-muted">AI 正在回复...</span>'}</div>
          </div>
        `
      )
      .join('');
  }

  function renderPodAiSection(q) {
    if (!q || !els.qbPodAiResult || !els.qbPodAiStatus) return;
    const entry = podState.aiCache.get(q.id);
    const isStreamingThis = podState.aiStreamingQid === q.id;

    if (els.btnPodAiStop) {
      els.btnPodAiStop.classList.toggle('hidden', !isStreamingThis);
    }
    if (els.btnPodAiSolve) {
      els.btnPodAiSolve.disabled = isStreamingThis;
      els.btnPodAiSolve.textContent = isStreamingThis
        ? '✨ AI 正在流式精讲...'
        : entry
          ? '🔄 重新生成 AI 精讲'
          : '✨ 启动 AI 流式精讲';
    }
    if (els.qbPodAiDesc) {
      els.qbPodAiDesc.classList.toggle('hidden', Boolean(entry));
    }

    if (!entry) {
      els.qbPodAiStatus.className = 'qb-ai-status hidden';
      els.qbPodAiStatus.textContent = '';
      els.qbPodAiResult.classList.add('hidden');
      els.qbPodAiResult.innerHTML = '';
      if (els.qbPodAiFollowup) els.qbPodAiFollowup.classList.add('hidden');
      return;
    }

    els.qbPodAiStatus.className = `qb-ai-status ${entry.status === 'done' ? 'done' : entry.status === 'error' ? 'error' : ''}`;
    els.qbPodAiStatus.textContent = entry.statusText || 'AI 正在思考...';

    const sections = [];
    if (entry.ideaMd) {
      sections.push(`
        <div class="qb-ai-sec">
          <div class="qb-ai-sec-title">💡 核心解题思路</div>
          <div>${renderStemHtml(entry.ideaMd)}</div>
        </div>
      `);
    }

    const orderedSteps = entry.stepOrder.map((sid) => entry.stepsMap.get(sid)).filter(Boolean);
    if (orderedSteps.length > 0) {
      const groupedRes = typeof groupStepsBySubQuestion === 'function'
        ? groupStepsBySubQuestion(orderedSteps)
        : { isMulti: false, groups: [{ label: '', items: orderedSteps.map((s, i) => ({ step: s, localIndex: i, displayText: s.text || '' })) }] };
      const groupList = Array.isArray(groupedRes)
        ? groupedRes
        : (groupedRes && Array.isArray(groupedRes.groups) ? groupedRes.groups : []);
      const stepsHtml = groupList
        .map((g) => {
          const head = g.label ? `<div class="qb-ai-subq-title">${escapeHtml(g.label)}</div>` : '';
          const stepItems = Array.isArray(g.items) ? g.items : (Array.isArray(g.steps) ? g.steps : []);
          const body = stepItems
            .map(
              (st, idx) => `
                <div class="qb-ai-step-item">
                  <span class="qb-ai-step-num">${idx + 1}</span>
                  <div class="qb-ai-step-text">${renderStemHtml(st.displayText ?? st.text ?? (st.step && st.step.text) ?? '')}</div>
                </div>
              `
            )
            .join('');
          return head + body;
        })
        .join('');
      sections.push(`
        <div class="qb-ai-sec">
          <div class="qb-ai-sec-title">🧭 分步详细解析</div>
          <div class="qb-ai-step-list">${stepsHtml}</div>
        </div>
      `);
    }

    if (entry.answerMd) {
      sections.push(`
        <div class="qb-ai-sec sec-answer">
          <div class="qb-ai-sec-title">✅ 最终答案</div>
          <div>${renderStemHtml(entry.answerMd)}</div>
        </div>
      `);
    }

    const pitfallsClean = (entry.pitfalls || []).map((p) => String(p || '').trim()).filter(Boolean);
    if (pitfallsClean.length > 0) {
      sections.push(`
        <div class="qb-ai-sec sec-pitfalls">
          <div class="qb-ai-sec-title">⚠️ 易错提醒</div>
          <ul style="margin:0;padding-left:18px;">${pitfallsClean.map((p) => `<li>${renderStemHtml(p)}</li>`).join('')}</ul>
        </div>
      `);
    }

    if (sections.length > 0) {
      els.qbPodAiResult.classList.remove('hidden');
      els.qbPodAiResult.innerHTML = sections.join('');
    } else {
      els.qbPodAiResult.classList.add('hidden');
      els.qbPodAiResult.innerHTML = '';
    }

    renderPodAiFollowups(entry);
  }

  async function startPodInlineAiSolve() {
    const q = podState.queue[podState.index];
    if (!q) return;

    abortPodInlineAi();
    const ctrl = new AbortController();
    podState.aiAbort = ctrl;
    podState.aiStreamingQid = q.id;

    const entry = {
      solveId: '',
      revision: 1,
      status: 'streaming',
      statusText: '正在连接 AI 私教并流式生成解题思路...',
      ideaMd: '',
      stepsMap: new Map(),
      stepOrder: [],
      answerMd: '',
      pitfalls: [],
      followups: [],
    };
    podState.aiCache.set(q.id, entry);
    renderPodAiSection(q);

    try {
      await streamPostSse({
        url: '/api/v2/solve/stream',
        body: {
          question_id: q.id,
          request_id: `pod_solve_${Date.now()}_${Math.random().toString(16).slice(2, 8)}`,
          mode: 'concurrent',
        },
        headers: getAuthHeaders(),
        signal: ctrl.signal,
        maxReconnects: 1,
        onEvent: ({ event, data }) => {
          const payload = data && typeof data === 'object' ? data : {};
          if (event === 'solve_started') {
            entry.solveId = payload.solve_id || entry.solveId;
            entry.revision = Number(payload.revision || entry.revision || 1);
            entry.statusText = 'AI 私教已就绪，正在流式拆解思路与步骤...';
          } else if (event === 'llm_reset') {
            entry.revision = Number(payload.new_revision || entry.revision + 1);
            entry.ideaMd = '';
            entry.stepsMap.clear();
            entry.stepOrder = [];
            entry.answerMd = '';
            entry.pitfalls = [];
            entry.statusText = `验算触发重算（v${entry.revision}），正在重新生成...`;
          } else if (event === 'llm_chunk') {
            const sec = payload.section;
            const delta = payload.delta ?? '';
            if (sec === 'idea') {
              entry.ideaMd += delta;
            } else if (sec === 'steps') {
              const idx = Number.isFinite(Number(payload.index)) ? Number(payload.index) : entry.stepOrder.length;
              const sid = payload.step_id || `s${idx + 1}`;
              let st = entry.stepsMap.get(sid);
              if (!st) {
                st = { index: idx, stepId: sid, text: '' };
                entry.stepsMap.set(sid, st);
                entry.stepOrder.push(sid);
              }
              if (delta) st.text += delta;
            } else if (sec === 'answer') {
              entry.answerMd += delta;
            } else if (sec === 'pitfalls') {
              const idx = Number.isFinite(Number(payload.index)) ? Number(payload.index) : 0;
              while (entry.pitfalls.length <= idx) entry.pitfalls.push('');
              entry.pitfalls[idx] += delta;
            }
          } else if (event === 'solve_done') {
            if (payload.status === 'completed') {
              entry.status = 'done';
              entry.statusText = '✨ AI 流式精讲已完成（已缓存，翻题不丢失）';
            } else if (payload.status === 'cancelled') {
              entry.status = 'done';
              entry.statusText = '已停止生成';
            } else {
              entry.status = 'error';
              entry.statusText = `精讲结束（${payload.error_code || payload.status || '异常'}）`;
            }
          }

          const cur = podState.queue[podState.index];
          if (cur && cur.id === q.id) {
            renderPodAiSection(cur);
          }
        },
      });
      if (entry.status === 'streaming') {
        entry.status = 'done';
        entry.statusText = '✨ AI 流式精讲已完成（已缓存，翻题不丢失）';
      }
    } catch (err) {
      if (err && err.name === 'AbortError') {
        entry.status = 'done';
        entry.statusText = '已停止生成';
      } else {
        const msg =
          typeof err?.message === 'string'
            ? err.message
            : typeof err === 'string'
              ? err
              : JSON.stringify(err || '未知错误');
        entry.status = 'error';
        entry.statusText = `AI 精讲暂时不可用：${msg}`;
      }
    } finally {
      if (podState.aiAbort === ctrl) {
        podState.aiAbort = null;
        podState.aiStreamingQid = '';
      }
      const cur = podState.queue[podState.index];
      if (cur && cur.id === q.id) {
        renderPodAiSection(cur);
      }
    }
  }

  async function submitPodFollowup() {
    const q = podState.queue[podState.index];
    if (!q || !els.qbPodFollowupInput) return;
    const text = els.qbPodFollowupInput.value.trim();
    if (!text) return;
    const entry = podState.aiCache.get(q.id);
    if (!entry) return;

    els.qbPodFollowupInput.value = '';
    const fuItem = { question: text, answer: '' };
    entry.followups.push(fuItem);
    renderPodAiFollowups(entry);

    const ctrl = new AbortController();
    try {
      await streamPostSse({
        url: '/api/v2/solve/text/stream',
        body: {
          parent_solve_id: entry.solveId || undefined,
          source_revision: entry.revision || 1,
          stem_md: `${q.stem_md || ''}\n\n【学生追问】${text}`,
          followup_text: text,
          followup_question: text,
          action: 'followup',
          request_id: `pod_fu_${Date.now()}_${Math.random().toString(16).slice(2, 8)}`,
        },
        headers: getAuthHeaders(),
        signal: ctrl.signal,
        maxReconnects: 1,
        onEvent: ({ event, data }) => {
          if (event === 'llm_chunk') {
            const delta = (data && data.delta) || '';
            if (delta) {
              fuItem.answer += delta;
              const cur = podState.queue[podState.index];
              if (cur && cur.id === q.id) renderPodAiFollowups(entry);
            }
          }
        },
      });
    } catch (err) {
      fuItem.answer = fuItem.answer || `追问失败：${err.message || err}`;
      const cur = podState.queue[podState.index];
      if (cur && cur.id === q.id) renderPodAiFollowups(entry);
    }
  }

  function isChoiceQuestion(q) {
    if (!q) return false;
    if (q.question_type === 'choice') return true;
    const ans = String(q.answer_md || '').trim();
    return /^(?:答案[:：]?\s*)?[A-D](?:\s*[。.）)])?$/i.test(ans);
  }

  function extractChoiceLetter(str) {
    const cleaned = String(str || '')
      .replace(/\$+/g, '')
      .replace(/\\text\{([^}]*)\}/g, '$1')
      .trim();
    const m = cleaned.match(/(?:^|[^A-Za-z])([A-D])(?=$|[^A-Za-z])/i);
    return m ? m[1].toUpperCase() : '';
  }

  function normalizeSimpleAnswer(str) {
    return String(str || '')
      .replace(/\$/g, '')
      .replace(/\\\(|\\\)|\\\[|\\\]/g, '')
      .replace(/\\left|\\right/g, '')
      .replace(/\\frac\{([^{}]+)\}\{([^{}]+)\}/g, '$1/$2')
      .replace(/\\text\{([^{}]*)\}/g, '$1')
      .replace(/[（]/g, '(')
      .replace(/[）]/g, ')')
      .replace(/[−–—]/g, '-')
      .replace(/[×·]/g, '*')
      .replace(/[÷]/g, '/')
      .replace(/^[答解][:：]?\s*/, '')
      .replace(/[。.;；，,\s]+$/g, '')
      .replace(/\s+/g, '')
      .toLowerCase();
  }

  function tryParseNumericValue(normStr) {
    if (!normStr) return null;
    if (/^[+-]?\d+(?:\.\d+)?$/.test(normStr)) {
      return Number(normStr);
    }
    const frac = normStr.match(/^([+-]?\d+(?:\.\d+)?)\/([+-]?\d+(?:\.\d+)?)$/);
    if (frac) {
      const den = Number(frac[2]);
      if (den !== 0) return Number(frac[1]) / den;
    }
    return null;
  }

  function evaluatePodAnswer(q, userRaw) {
    const raw = String(userRaw || '').trim();
    const stdRaw = String((q && q.answer_md) || '').trim();
    if (!stdRaw) {
      return {
        status: 'review',
        message: '已记录你的作答，本题暂无标准参考答案，可点击右侧「AI 私教流式精讲」核对。',
      };
    }

    if (isChoiceQuestion(q)) {
      const userOpt = extractChoiceLetter(raw);
      const stdOpt = extractChoiceLetter(stdRaw);
      if (userOpt && stdOpt) {
        if (userOpt === stdOpt) {
          return {
            status: 'correct',
            message: `🎉 回答正确（选 ${stdOpt}）！已自动标记为斩获`,
          };
        }
        return {
          status: 'wrong',
          message: `❌ 你的选择是 ${userOpt}，参考答案是 ${stdOpt}，已为你展开解析`,
        };
      }
    }

    const normUser = normalizeSimpleAnswer(raw);
    const normStd = normalizeSimpleAnswer(stdRaw);

    // 简短客观答案自动核对
    if (normStd && normStd.length <= 28 && !/[。\n]/.test(stdRaw)) {
      if (normUser === normStd) {
        return {
          status: 'correct',
          message: '🎉 回答正确！已自动标记为斩获',
        };
      }
      const numUser = tryParseNumericValue(normUser);
      const numStd = tryParseNumericValue(normStd);
      if (numUser !== null && numStd !== null && Math.abs(numUser - numStd) < 1e-6) {
        return {
          status: 'correct',
          message: '🎉 数值完全等价，回答正确！已自动标记为斩获',
        };
      }
      return {
        status: 'wrong',
        message: '❌ 与参考答案不完全一致，已为你展开答案与解析对比',
      };
    }

    return {
      status: 'review',
      message: '📘 已保存你的作答并展开参考解析，核对无误后可点右侧「✅ 斩获此题」',
    };
  }

  function syncConqueredCardBadge(qid) {
    const card = els.qbList && els.qbList.querySelector(`.qb-bento-card[data-qid="${qid}"]`);
    if (!card) return;
    const isConq = localState.qbConqueredIds.has(qid);
    card.classList.toggle('is-conquered', isConq);
    const top = card.querySelector('.qb-card-top');
    const oldBadge = top && top.querySelector('.qb-conquered-badge');
    if (isConq && top && !oldBadge) {
      top.insertAdjacentHTML('beforeend', '<span class="qb-conquered-badge">✓ 已斩获</span>');
    } else if (!isConq && oldBadge) {
      oldBadge.remove();
    }
  }

  function renderPodAnswerZone(q) {
    if (!els.qbPodAnswerZone || !q) return;
    const choiceMode = isChoiceQuestion(q);
    const saved = podState.answers.get(q.id) || null;
    podState.selectedChoice = choiceMode && saved ? saved.raw : '';

    if (els.qbPodChoiceGroup) els.qbPodChoiceGroup.classList.toggle('hidden', !choiceMode);
    if (els.qbPodInputWrap) els.qbPodInputWrap.classList.toggle('hidden', choiceMode);
    if (els.qbAnswerZoneTip) {
      els.qbAnswerZoneTip.textContent = choiceMode
        ? '点击 A / B / C / D 选项后点击「提交并核对」'
        : '输入最终答案或简要步骤（Ctrl+Enter 快捷提交）';
    }

    if (choiceMode && els.qbPodChoiceGroup) {
      const stdOpt = saved ? extractChoiceLetter(q.answer_md) : '';
      els.qbPodChoiceGroup.querySelectorAll('.qb-choice-btn').forEach((btn) => {
        const opt = btn.dataset.opt || '';
        btn.classList.toggle('selected', opt === podState.selectedChoice);
        btn.classList.toggle('is-correct', Boolean(saved && stdOpt && opt === stdOpt));
        btn.classList.toggle(
          'is-wrong',
          Boolean(saved && saved.status === 'wrong' && opt === saved.raw && opt !== stdOpt)
        );
      });
    } else if (els.qbPodAnswerInput) {
      els.qbPodAnswerInput.value = saved ? saved.raw : '';
    }

    if (els.qbPodCheckFeedback) {
      if (saved) {
        els.qbPodCheckFeedback.className = `qb-check-feedback ${saved.status}`;
        els.qbPodCheckFeedback.textContent = saved.message;
      } else {
        els.qbPodCheckFeedback.className = 'qb-check-feedback hidden';
        els.qbPodCheckFeedback.textContent = '';
      }
    }
  }

  function submitPodAnswer() {
    const q = podState.queue[podState.index];
    if (!q) return;
    const choiceMode = isChoiceQuestion(q);
    const userRaw = choiceMode
      ? podState.selectedChoice
      : (els.qbPodAnswerInput ? els.qbPodAnswerInput.value.trim() : '');

    if (!userRaw) {
      showToast(choiceMode ? '请先点选一个选项（A/B/C/D）' : '请先在作答区输入你的答案', 'error');
      return;
    }

    const result = evaluatePodAnswer(q, userRaw);
    podState.answers.set(q.id, { raw: userRaw, ...result });

    // 自动展开第 2 级参考答案与解析，便于核对
    if (els.qbPodHint2Body) els.qbPodHint2Body.classList.remove('hidden');
    if (els.btnPodHint2) els.btnPodHint2.textContent = '收起答案';

    // 答对自动标记斩获
    if (result.status === 'correct') {
      localState.qbConqueredIds.add(q.id);
      if (podState.mode === 'sprint') podState.sprintConquered.add(q.id);
      saveConqueredSet(localState.qbConqueredIds);
      updateConqueredStatUi();
      syncConqueredCardBadge(q.id);
      if (els.btnPodConquer) {
        els.btnPodConquer.classList.add('conquered');
        els.btnPodConquer.textContent = '✓ 已斩获（取消）';
      }
      if (els.qbPodNavHint && podState.mode === 'sprint') {
        els.qbPodNavHint.textContent = `冲刺进度 ${podState.index + 1}/${podState.queue.length} · 已斩获 ${podState.sprintConquered.size} 题`;
      }
      showToast('🎉 回答正确！已自动斩获此题', 'success');
    }

    renderPodAnswerZone(q);
  }

  const scratchState = {
    active: false,
    drawing: false,
    color: '#0f172a',
    strokes: [],
    currentStroke: null,
  };

  function formatTimer(sec) {
    const m = String(Math.floor(sec / 60)).padStart(2, '0');
    const s = String(sec % 60).padStart(2, '0');
    return `${m}:${s}`;
  }

  function stopSprintTimer() {
    if (podState.timerId) {
      clearInterval(podState.timerId);
      podState.timerId = null;
    }
  }

  function startSprintTimer() {
    stopSprintTimer();
    podState.elapsedSec = 0;
    if (els.qbPodTimer) els.qbPodTimer.textContent = '⏱ 00:00';
    podState.timerId = setInterval(() => {
      podState.elapsedSec += 1;
      if (els.qbPodTimer) els.qbPodTimer.textContent = `⏱ ${formatTimer(podState.elapsedSec)}`;
    }, 1000);
  }

  function redrawScratchCanvas() {
    const canvas = els.qbScratchCanvas;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (canvas.width !== Math.round(rect.width * dpr) || canvas.height !== Math.round(rect.height * dpr)) {
      canvas.width = Math.round(rect.width * dpr);
      canvas.height = Math.round(rect.height * dpr);
    }
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, rect.width, rect.height);
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    for (const stroke of scratchState.strokes) {
      if (!stroke.points || stroke.points.length === 0) continue;
      ctx.strokeStyle = stroke.color;
      ctx.lineWidth = 2.4;
      ctx.beginPath();
      ctx.moveTo(stroke.points[0].x, stroke.points[0].y);
      for (let i = 1; i < stroke.points.length; i += 1) {
        ctx.lineTo(stroke.points[i].x, stroke.points[i].y);
      }
      ctx.stroke();
    }
  }

  function clearScratch() {
    scratchState.strokes = [];
    scratchState.currentStroke = null;
    redrawScratchCanvas();
  }

  function setScratchVisible(show) {
    scratchState.active = Boolean(show);
    if (els.qbScratchLayer) els.qbScratchLayer.classList.toggle('hidden', !scratchState.active);
    if (els.btnQbPodScratch) els.btnQbPodScratch.classList.toggle('active', scratchState.active);
    if (scratchState.active) {
      requestAnimationFrame(() => redrawScratchCanvas());
    }
  }

  function initScratchCanvasEvents() {
    const canvas = els.qbScratchCanvas;
    if (!canvas) return;
    const getPos = (e) => {
      const rect = canvas.getBoundingClientRect();
      return { x: e.clientX - rect.left, y: e.clientY - rect.top };
    };
    canvas.addEventListener('pointerdown', (e) => {
      e.preventDefault();
      canvas.setPointerCapture(e.pointerId);
      scratchState.drawing = true;
      const pt = getPos(e);
      scratchState.currentStroke = { color: scratchState.color, points: [pt] };
      scratchState.strokes.push(scratchState.currentStroke);
      redrawScratchCanvas();
    });
    canvas.addEventListener('pointermove', (e) => {
      if (!scratchState.drawing || !scratchState.currentStroke) return;
      scratchState.currentStroke.points.push(getPos(e));
      redrawScratchCanvas();
    });
    const finishStroke = () => {
      scratchState.drawing = false;
      scratchState.currentStroke = null;
    };
    canvas.addEventListener('pointerup', finishStroke);
    canvas.addEventListener('pointercancel', finishStroke);

    document.querySelectorAll('.qb-ink-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        scratchState.color = btn.dataset.color || '#0f172a';
        document.querySelectorAll('.qb-ink-btn').forEach((b) => b.classList.toggle('active', b === btn));
      });
    });
    if (els.btnScratchUndo) {
      els.btnScratchUndo.addEventListener('click', () => {
        scratchState.strokes.pop();
        redrawScratchCanvas();
      });
    }
    if (els.btnScratchClear) {
      els.btnScratchClear.addEventListener('click', clearScratch);
    }
    if (els.btnScratchHide) {
      els.btnScratchHide.addEventListener('click', () => setScratchVisible(false));
    }
  }
  initScratchCanvasEvents();

  async function fetchQuestionDetailCached(qid) {
    if (podState.detailCache.has(qid)) return podState.detailCache.get(qid);
    try {
      const resp = await fetch(`/api/v2/questions/${qid}`, { headers: getAuthHeaders() });
      if (!resp.ok) return null;
      const detail = await resp.json();
      podState.detailCache.set(qid, detail);
      return detail;
    } catch {
      return null;
    }
  }

  function renderPodHint1(detail) {
    if (!els.qbPodHint1Body) return;
    const eps = (detail && detail.exam_points) || [];
    const tips = [];
    const pitfalls = [];
    for (const ep of eps) {
      for (const t of ep.general_tips || []) {
        if (t && !tips.includes(t)) tips.push(t);
      }
      for (const p of ep.common_pitfalls || []) {
        if (p && !pitfalls.includes(p)) pitfalls.push(p);
      }
    }
    if (!tips.length && !pitfalls.length) {
      const epNames = eps.map((e) => e.name).filter(Boolean);
      els.qbPodHint1Body.innerHTML = epNames.length
        ? `<p>建议从核心考点 <strong>${escapeHtml(epNames.join('、'))}</strong> 切入，先列出已知条件与目标关系。</p>`
        : '<p>先梳理题干已知量与未知量，可点击上方「✏️ 草稿板」画图或列式尝试。</p>';
      return;
    }
    els.qbPodHint1Body.innerHTML = `
      ${tips.length ? `<div><strong>破题思路：</strong><ul>${tips.slice(0, 4).map((t) => `<li>${escapeHtml(t)}</li>`).join('')}</ul></div>` : ''}
      ${pitfalls.length ? `<div><strong>易错避坑：</strong><ul>${pitfalls.slice(0, 3).map((p) => `<li>${escapeHtml(p)}</li>`).join('')}</ul></div>` : ''}
    `;
  }

  function renderPodCurrentQuestion() {
    const q = podState.queue[podState.index];
    if (!q || !els.qbPodModal) return;

    const podBody = els.qbPodModal.querySelector('.qb-pod-body');
    const podFooter = els.qbPodModal.querySelector('.qb-pod-footer');
    if (podBody) podBody.classList.remove('hidden');
    if (podFooter) podFooter.classList.remove('hidden');
    if (els.qbPodSprintSummary) els.qbPodSprintSummary.classList.add('hidden');

    const diffLv = Math.max(1, Math.min(5, Number(q.difficulty) || 3));
    if (els.qbPodModeBadge) {
      els.qbPodModeBadge.classList.toggle('sprint', podState.mode === 'sprint');
      els.qbPodModeBadge.textContent =
        podState.mode === 'sprint'
          ? '⚡ 5 题限时冲刺'
          : podState.mode === 'blindbox'
            ? '🎲 星际盲盒抽题'
            : '🚀 沉浸演练舱';
    }
    if (els.qbPodTitle) {
      els.qbPodTitle.textContent = `${subjectName(q.subject)} · ${gradeName(q.grade_level)} · ${typeName(q.task_type || q.question_type)}`;
    }
    if (els.qbPodSprintBar) {
      els.qbPodSprintBar.classList.toggle('hidden', podState.mode !== 'sprint');
    }
    if (els.qbPodSprintProgress && podState.mode === 'sprint') {
      els.qbPodSprintProgress.textContent = `第 ${podState.index + 1} / ${podState.queue.length} 题`;
    }

    if (els.qbPodMeta) {
      els.qbPodMeta.innerHTML = `
        <span class="tag tag-subject">${escapeHtml(subjectName(q.subject))}</span>
        <span class="tag tag-grade">${escapeHtml(gradeName(q.grade_level))}</span>
        <span class="tag">${escapeHtml(typeName(q.task_type || q.question_type))}</span>
        <span class="qb-diff-chip d${diffLv}">${diffLabel(diffLv)}</span>
        ${q.grade_detail ? `<span class="qbank-detail-tag">${escapeHtml(q.grade_detail)}</span>` : ''}
      `;
    }
    if (els.qbPodStem) {
      els.qbPodStem.innerHTML = renderStemHtml(q.stem_md);
    }

    // 考点与星河胶囊
    if (els.qbPodTags) {
      const epHtml = (q.exam_points || [])
        .map(
          (ep) =>
            `<button type="button" class="qbank-ep-pill" data-ep="${escapeHtml(ep.code)}" data-subj="${escapeHtml(q.subject)}" data-grade="${escapeHtml(q.grade_level)}">✦ ${escapeHtml(ep.name)}</button>`
        )
        .join('');
      const knHtml = (q.knowledge_nodes || [])
        .map(
          (kn) =>
            `<button type="button" class="qbank-kn-pill" data-kn="${escapeHtml(kn.code)}" data-subj="${escapeHtml(kn.subject || q.subject)}" data-grade="${escapeHtml(kn.grade_level || q.grade_level)}">☄ ${escapeHtml(kn.name)}</button>`
        )
        .join('');
      els.qbPodTags.innerHTML = epHtml + knHtml;
      els.qbPodTags.querySelectorAll('.qbank-ep-pill').forEach((btn) => {
        btn.addEventListener('click', () => {
          closePracticePod();
          openStarfieldByExamPoint(btn.dataset.ep, btn.dataset.subj, btn.dataset.grade);
        });
      });
      els.qbPodTags.querySelectorAll('.qbank-kn-pill').forEach((btn) => {
        btn.addEventListener('click', () => {
          closePracticePod();
          openGalaxyByNode(btn.dataset.kn, btn.dataset.subj, btn.dataset.grade);
        });
      });
    }

    // 重置三级提示为折叠状态（不剧透）
    if (els.qbPodHint1Body) {
      els.qbPodHint1Body.classList.add('hidden');
      els.qbPodHint1Body.innerHTML = '<span class="atlas-muted">正在加载教研破题锦囊...</span>';
    }
    if (els.btnPodHint1) els.btnPodHint1.textContent = '展开锦囊';

    if (els.qbPodHint2Body) {
      els.qbPodHint2Body.classList.add('hidden');
      els.qbPodHint2Body.innerHTML = `
        <div class="qbank-ans-row"><strong>参考答案：</strong><span>${renderStemHtml(q.answer_md || '暂无')}</span></div>
        <div class="qbank-sol-row" style="margin-top:8px;"><strong>参考解析：</strong><div>${renderStemHtml(q.solution_md || '暂无')}</div></div>
      `;
    }
    if (els.btnPodHint2) els.btnPodHint2.textContent = '查看答案';

    // 更新斩获按钮态
    const isConq = localState.qbConqueredIds.has(q.id);
    if (els.btnPodConquer) {
      els.btnPodConquer.classList.toggle('conquered', isConq);
      els.btnPodConquer.textContent = isConq ? '✓ 已斩获（取消）' : '✅ 斩获此题';
    }

    // 清空上一题草稿
    clearScratch();
    setScratchVisible(false);

    // 底部导航按钮
    if (els.btnPodPrev) {
      els.btnPodPrev.disabled = podState.index <= 0;
    }
    if (els.btnPodNext) {
      if (podState.mode === 'sprint' && podState.index >= podState.queue.length - 1) {
        els.btnPodNext.textContent = '🏁 完成冲刺结算';
        els.btnPodNext.disabled = false;
      } else {
        els.btnPodNext.textContent = '下一题 →';
        els.btnPodNext.disabled = podState.index >= podState.queue.length - 1;
      }
    }
    if (els.qbPodNavHint) {
      els.qbPodNavHint.textContent =
        podState.mode === 'sprint'
          ? `冲刺进度 ${podState.index + 1}/${podState.queue.length} · 已斩获 ${podState.sprintConquered.size} 题`
          : `当前题组第 ${podState.index + 1} / ${podState.queue.length} 题 · 先思考再逐步展开提示`;
    }

    // 切题时中止上一题在途 AI 精讲流，并同步当前题缓存态与宽屏态
    if (podState.aiStreamingQid && podState.aiStreamingQid !== q.id) {
      abortPodInlineAi();
    }
    syncPodAiWideUi();
    renderPodAiSection(q);

    // 渲染自适应作答区（选择题按钮 / 填空计算解答输入框）
    renderPodAnswerZone(q);

    // 异步拉取单题完整考点锦囊
    fetchQuestionDetailCached(q.id).then((detail) => {
      const cur = podState.queue[podState.index];
      if (cur && cur.id === q.id) {
        renderPodHint1(detail);
      }
    });
  }

  function showSprintSummary() {
    stopSprintTimer();
    const podBody = els.qbPodModal && els.qbPodModal.querySelector('.qb-pod-body');
    const podFooter = els.qbPodModal && els.qbPodModal.querySelector('.qb-pod-footer');
    if (podBody) podBody.classList.add('hidden');
    if (podFooter) podFooter.classList.add('hidden');
    if (!els.qbPodSprintSummary) return;

    const total = podState.queue.length;
    const hit = podState.sprintConquered.size;
    const rate = total ? Math.round((hit / total) * 100) : 0;
    els.qbPodSprintSummary.classList.remove('hidden');
    els.qbPodSprintSummary.innerHTML = `
      <div style="font-size:44px;line-height:1;">🏆</div>
      <h3 style="margin:0;font-size:22px;color:#0f172a;">5 题限时冲刺完成！</h3>
      <p style="margin:0;color:#64748b;font-size:13.5px;">已自动同步你的斩获记录，薄弱题目可随时在错题本或 AI 精讲中复盘。</p>
      <div class="qb-sprint-stats">
        <div class="qb-sprint-stat-box"><strong>${hit} / ${total}</strong><span>本轮斩获</span></div>
        <div class="qb-sprint-stat-box"><strong>${rate}%</strong><span>斩获率</span></div>
        <div class="qb-sprint-stat-box"><strong>${formatTimer(podState.elapsedSec)}</strong><span>总用时</span></div>
      </div>
      <div style="display:flex;gap:10px;margin-top:8px;">
        <button type="button" id="btnSprintAgain" class="btn btn-primary">⚡ 再来一轮 5 题冲刺</button>
        <button type="button" id="btnSprintDoneClose" class="btn">返回星港题库</button>
      </div>
    `;
    const againBtn = $('btnSprintAgain');
    const closeBtn = $('btnSprintDoneClose');
    if (againBtn) againBtn.addEventListener('click', () => launchSprintMission());
    if (closeBtn) closeBtn.addEventListener('click', () => closePracticePod());
  }

  function openPracticePod({ mode = 'single', queue = [], startIndex = 0 }) {
    if (!queue || queue.length === 0 || !els.qbPodModal) {
      showToast('当前筛选与难度下暂无可演练题目', 'error');
      return;
    }
    podState.open = true;
    podState.mode = mode;
    podState.queue = queue;
    podState.index = Math.max(0, Math.min(queue.length - 1, startIndex));
    podState.sprintConquered = new Set();
    podState.answers = new Map();
    podState.selectedChoice = '';
    els.qbPodModal.classList.remove('hidden');
    if (mode === 'sprint') {
      startSprintTimer();
    } else {
      stopSprintTimer();
    }
    renderPodCurrentQuestion();
  }

  function closePracticePod() {
    podState.open = false;
    stopSprintTimer();
    abortPodInlineAi();
    setScratchVisible(false);
    if (els.qbPodModal) els.qbPodModal.classList.add('hidden');
  }

  async function launchBlindboxMission() {
    try {
      const params = buildQbankQueryParams({ page: 1, pageSize: 1, sort: 'random' });
      const resp = await fetch(`/api/v2/questions?${params.toString()}`, {
        headers: getAuthHeaders(),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      if (!data.items || data.items.length === 0) {
        showToast('当前筛选与难度下暂无可抽取的盲盒题目', 'error');
        return;
      }
      openPracticePod({ mode: 'blindbox', queue: data.items, startIndex: 0 });
    } catch (err) {
      showToast(`盲盒抽题失败：${err.message}`, 'error');
    }
  }

  async function launchSprintMission() {
    try {
      const params = buildQbankQueryParams({ page: 1, pageSize: 5, sort: 'random' });
      const resp = await fetch(`/api/v2/questions?${params.toString()}`, {
        headers: getAuthHeaders(),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      if (!data.items || data.items.length === 0) {
        showToast('当前筛选与难度下暂无可组卷的题目', 'error');
        return;
      }
      openPracticePod({ mode: 'sprint', queue: data.items, startIndex: 0 });
    } catch (err) {
      showToast(`生成 5 题冲刺失败：${err.message}`, 'error');
    }
  }

  // =========================================================================
  // 视图切换与事件绑定
  // =========================================================================

  function switchView(view, { skipAutoLoad = false } = {}) {
    localState.activeView = view;
    els.navTabs.forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.view === view);
    });
    els.solveWorkspace.classList.toggle('hidden', view !== 'solve');
    els.starfieldSection.classList.toggle('hidden', view !== 'starfield');
    els.galaxySection.classList.toggle('hidden', view !== 'galaxy');
    els.qbankSection.classList.toggle('hidden', view !== 'qbank');

    // 全屏 3D 深空沉浸态切换（考点星云 & 知识星河双视图共用）与渲染循环启停
    const isStarfield = view === 'starfield';
    const isGalaxy = view === 'galaxy';
    const isImmersive = isStarfield || isGalaxy;
    document.body.classList.toggle('starfield-immersive', isImmersive);

    if (!isStarfield) {
      if (els.sfHoverTip) els.sfHoverTip.classList.add('hidden');
      if (sfEngine) sfEngine.setActive(false);
    }
    if (!isGalaxy) {
      if (els.gxHoverTip) els.gxHoverTip.classList.add('hidden');
      if (gxEngine) gxEngine.setActive(false);
    }

    if (!isImmersive) {
      document.body.classList.remove('sf-hud-hidden');
    } else if (isStarfield) {
      syncSfHudUi();
      if (sfEngine) {
        sfEngine.setActive(true);
        sfEngine.resize();
      }
    } else if (isGalaxy) {
      syncGxHudUi();
      if (gxEngine) {
        gxEngine.setActive(true);
        gxEngine.resize();
      }
    }

    if (typeof onSwitchView === 'function') onSwitchView(view);

    if (!skipAutoLoad) {
      if (view === 'starfield' && !localState.sfLoaded) loadStarfield();
      if (view === 'galaxy' && !localState.gxLoaded) loadGalaxy();
      if (view === 'qbank' && !localState.qbLoaded) loadQbank(1);
    }
  }

  function refreshActiveView() {
    if (localState.activeView === 'starfield') loadStarfield();
    if (localState.activeView === 'galaxy') loadGalaxy();
    if (localState.activeView === 'qbank') loadQbank(localState.qbPage);
  }

  els.navTabs.forEach((btn) => {
    btn.addEventListener('click', () => switchView(btn.dataset.view));
  });

  els.sfReload.addEventListener('click', loadStarfield);
  els.sfSubject.addEventListener('change', loadStarfield);
  els.sfGrade.addEventListener('change', loadStarfield);
  els.sfLimit.addEventListener('change', loadStarfield);
  els.sfKeyword.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') loadStarfield();
  });

  // 考点星云悬浮 HUD 隐藏/展开与 3D 快捷控制
  if (els.btnSfCollapseToolbar) {
    els.btnSfCollapseToolbar.addEventListener('click', () => {
      sfHudState.toolbarCollapsed = true;
      syncSfHudUi();
    });
  }
  if (els.btnSfCollapseDetail) {
    els.btnSfCollapseDetail.addEventListener('click', () => {
      sfHudState.detailCollapsed = true;
      syncSfHudUi();
    });
  }
  if (els.btnSfToggleToolbar) {
    els.btnSfToggleToolbar.addEventListener('click', () => {
      sfHudState.allHidden = false;
      sfHudState.toolbarCollapsed = !sfHudState.toolbarCollapsed;
      if (isMobileViewport() && !sfHudState.toolbarCollapsed) {
        sfHudState.detailCollapsed = true;
      }
      syncSfHudUi();
    });
  }
  if (els.btnSfToggleDetail) {
    els.btnSfToggleDetail.addEventListener('click', () => {
      sfHudState.allHidden = false;
      sfHudState.detailCollapsed = !sfHudState.detailCollapsed;
      if (isMobileViewport() && !sfHudState.detailCollapsed) {
        sfHudState.toolbarCollapsed = true;
      }
      syncSfHudUi();
    });
  }
  if (els.btnSfToggleAllHud) {
    els.btnSfToggleAllHud.addEventListener('click', () => {
      sfHudState.allHidden = !sfHudState.allHidden;
      syncSfHudUi();
    });
  }
  if (els.btnSfZoomIn) {
    els.btnSfZoomIn.addEventListener('click', () => {
      if (sfEngine) sfEngine.zoomBy(0.82);
    });
  }
  if (els.btnSfZoomOut) {
    els.btnSfZoomOut.addEventListener('click', () => {
      if (sfEngine) sfEngine.zoomBy(1.22);
    });
  }
  if (els.btnSfResetView) {
    els.btnSfResetView.addEventListener('click', () => {
      if (sfEngine) sfEngine.resetView();
    });
  }
  if (els.btnSfToggleRotate) {
    els.btnSfToggleRotate.addEventListener('click', () => {
      if (!sfEngine) return;
      const on = sfEngine.toggleAutoRotate();
      els.btnSfToggleRotate.classList.toggle('active', on);
      els.btnSfToggleRotate.textContent = on ? '⟳ 自转中' : '⟳ 已暂停';
    });
  }
  window.addEventListener('resize', () => {
    if (localState.activeView === 'starfield' || localState.activeView === 'galaxy') {
      syncSfTopbarOffset();
    }
  });

  document.addEventListener('keydown', (e) => {
    const tag = (e.target && e.target.tagName) || '';
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
    if (e.key === 'h' || e.key === 'H') {
      if (localState.activeView === 'starfield') {
        sfHudState.allHidden = !sfHudState.allHidden;
        syncSfHudUi();
      } else if (localState.activeView === 'galaxy') {
        gxHudState.allHidden = !gxHudState.allHidden;
        syncGxHudUi();
      }
    }
  });

  // 知识星河悬浮 HUD 隐藏/展开与 3D 快捷控制
  if (els.btnGxCollapseToolbar) {
    els.btnGxCollapseToolbar.addEventListener('click', () => {
      gxHudState.toolbarCollapsed = true;
      syncGxHudUi();
    });
  }
  if (els.btnGxCollapseDetail) {
    els.btnGxCollapseDetail.addEventListener('click', () => {
      gxHudState.detailCollapsed = true;
      syncGxHudUi();
    });
  }
  if (els.btnGxToggleToolbar) {
    els.btnGxToggleToolbar.addEventListener('click', () => {
      gxHudState.allHidden = false;
      gxHudState.toolbarCollapsed = !gxHudState.toolbarCollapsed;
      if (isMobileViewport() && !gxHudState.toolbarCollapsed) {
        gxHudState.detailCollapsed = true;
      }
      syncGxHudUi();
    });
  }
  if (els.btnGxToggleDetail) {
    els.btnGxToggleDetail.addEventListener('click', () => {
      gxHudState.allHidden = false;
      gxHudState.detailCollapsed = !gxHudState.detailCollapsed;
      if (isMobileViewport() && !gxHudState.detailCollapsed) {
        gxHudState.toolbarCollapsed = true;
      }
      syncGxHudUi();
    });
  }
  if (els.btnGxToggleAllHud) {
    els.btnGxToggleAllHud.addEventListener('click', () => {
      gxHudState.allHidden = !gxHudState.allHidden;
      syncGxHudUi();
    });
  }
  if (els.btnGxZoomIn) {
    els.btnGxZoomIn.addEventListener('click', () => {
      if (gxEngine) gxEngine.zoomBy(0.82);
    });
  }
  if (els.btnGxZoomOut) {
    els.btnGxZoomOut.addEventListener('click', () => {
      if (gxEngine) gxEngine.zoomBy(1.22);
    });
  }
  if (els.btnGxResetView) {
    els.btnGxResetView.addEventListener('click', () => {
      if (gxEngine) gxEngine.resetView();
    });
  }
  if (els.btnGxToggleRotate) {
    els.btnGxToggleRotate.addEventListener('click', () => {
      if (!gxEngine) return;
      const on = gxEngine.toggleAutoRotate();
      els.btnGxToggleRotate.classList.toggle('active', on);
      els.btnGxToggleRotate.textContent = on ? '⟳ 自转中' : '⟳ 已暂停';
    });
  }

  els.gxReload.addEventListener('click', () => loadGalaxy());
  els.gxSubject.addEventListener('change', () => loadGalaxy());
  els.gxGrade.addEventListener('change', () => loadGalaxy());
  els.gxLimit.addEventListener('change', () => loadGalaxy());
  els.gxKeyword.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') loadGalaxy();
  });
  if (els.gxTypePills) {
    els.gxTypePills.querySelectorAll('.gx-type-pill').forEach((btn) => {
      btn.addEventListener('click', () => {
        localState.gxNodeType = btn.dataset.nodeType || '';
        syncGxTypePillActiveUi();
        loadGalaxy();
      });
    });
  }

  // 公共题库事件绑定：难度光谱、排序、盲盒/5题冲刺、联动横幅与刷题舱
  function syncQbMobileFilterToggleUi() {
    if (!els.btnQbMobileFilterToggle || !els.qbHeroDeck) return;
    const isOpen = els.qbHeroDeck.classList.contains('mobile-filters-open');
    let activeCnt = 0;
    if (els.qbSubject && els.qbSubject.value) activeCnt += 1;
    if (els.qbGrade && els.qbGrade.value) activeCnt += 1;
    if (els.qbType && els.qbType.value) activeCnt += 1;
    if (els.qbDifficulty && els.qbDifficulty.value) activeCnt += 1;
    if (localState.qbSort && localState.qbSort !== 'default') activeCnt += 1;
    els.btnQbMobileFilterToggle.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
    els.btnQbMobileFilterToggle.classList.toggle('is-open', isOpen);
    els.btnQbMobileFilterToggle.classList.toggle('has-active', activeCnt > 0);
    if (isOpen) {
      els.btnQbMobileFilterToggle.textContent = '✕ 收起';
    } else {
      els.btnQbMobileFilterToggle.textContent = activeCnt > 0 ? `⚙ 筛选(${activeCnt})` : '⚙ 筛选';
    }
  }

  if (els.btnQbMobileFilterToggle && els.qbHeroDeck) {
    els.btnQbMobileFilterToggle.addEventListener('click', () => {
      els.qbHeroDeck.classList.toggle('mobile-filters-open');
      syncQbMobileFilterToggleUi();
    });
  }

  if (els.qbDiffSpectrum) {
    els.qbDiffSpectrum.querySelectorAll('.qb-diff-pill').forEach((pill) => {
      pill.addEventListener('click', () => {
        if (els.qbDifficulty) els.qbDifficulty.value = pill.dataset.diff || '';
        syncDiffSpectrumActiveUi();
        syncQbMobileFilterToggleUi();
        loadQbank(1);
      });
    });
  }

  if (els.qbSortGroup) {
    els.qbSortGroup.querySelectorAll('.qb-sort-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        localState.qbSort = btn.dataset.sort || 'default';
        els.qbSortGroup.querySelectorAll('.qb-sort-btn').forEach((b) => b.classList.toggle('active', b === btn));
        syncQbMobileFilterToggleUi();
        loadQbank(1);
      });
    });
  }

  if (els.btnQbBlindbox) {
    els.btnQbBlindbox.addEventListener('click', launchBlindboxMission);
  }
  if (els.btnQbSprint) {
    els.btnQbSprint.addEventListener('click', launchSprintMission);
  }

  els.qbSearch.addEventListener('click', () => loadQbank(1));
  els.qbSubject.addEventListener('change', () => {
    syncQbMobileFilterToggleUi();
    loadQbank(1);
  });
  els.qbGrade.addEventListener('change', () => {
    syncQbMobileFilterToggleUi();
    loadQbank(1);
  });
  els.qbType.addEventListener('change', () => {
    syncQbMobileFilterToggleUi();
    loadQbank(1);
  });
  els.qbDifficulty.addEventListener('change', () => {
    syncDiffSpectrumActiveUi();
    syncQbMobileFilterToggleUi();
    loadQbank(1);
  });
  els.qbKeyword.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') loadQbank(1);
  });
  els.qbClearEp.addEventListener('click', () => {
    els.qbExamPoint.value = '';
    if (els.qbKnowledgeNode) els.qbKnowledgeNode.value = '';
    syncLinkBannerUi();
    loadQbank(1);
  });
  if (els.qbBackToAtlas) {
    els.qbBackToAtlas.addEventListener('click', () => {
      switchView(localState.qbLastAtlasOrigin === 'galaxy' ? 'galaxy' : 'starfield');
    });
  }

  // 沉浸式刷题舱交互绑定
  if (els.qbPodChoiceGroup) {
    els.qbPodChoiceGroup.querySelectorAll('.qb-choice-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        podState.selectedChoice = btn.dataset.opt || '';
        els.qbPodChoiceGroup.querySelectorAll('.qb-choice-btn').forEach((b) => {
          b.classList.toggle('selected', b === btn);
          b.classList.remove('is-correct', 'is-wrong');
        });
      });
    });
  }
  if (els.btnPodSubmitAnswer) {
    els.btnPodSubmitAnswer.addEventListener('click', submitPodAnswer);
  }
  if (els.btnPodClearAnswer) {
    els.btnPodClearAnswer.addEventListener('click', () => {
      const q = podState.queue[podState.index];
      if (!q) return;
      podState.answers.delete(q.id);
      podState.selectedChoice = '';
      renderPodAnswerZone(q);
    });
  }
  if (els.qbPodAnswerInput) {
    els.qbPodAnswerInput.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
        e.preventDefault();
        submitPodAnswer();
      }
    });
  }
  if (els.btnQbPodClose) els.btnQbPodClose.addEventListener('click', closePracticePod);
  if (els.qbPodModal) {
    els.qbPodModal.addEventListener('click', (e) => {
      if (e.target === els.qbPodModal) closePracticePod();
    });
  }
  if (els.btnQbPodScratch) {
    els.btnQbPodScratch.addEventListener('click', () => setScratchVisible(!scratchState.active));
  }
  if (els.btnQbPodReroll) {
    els.btnQbPodReroll.addEventListener('click', async () => {
      try {
        const params = buildQbankQueryParams({ page: 1, pageSize: 1, sort: 'random' });
        const resp = await fetch(`/api/v2/questions?${params.toString()}`, { headers: getAuthHeaders() });
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const data = await resp.json();
        if (!data.items || !data.items.length) {
          showToast('当前条件下没有更多可切换的题目', 'error');
          return;
        }
        podState.queue[podState.index] = data.items[0];
        renderPodCurrentQuestion();
      } catch (err) {
        showToast(`换题失败：${err.message}`, 'error');
      }
    });
  }
  if (els.btnPodHint1) {
    els.btnPodHint1.addEventListener('click', () => {
      if (!els.qbPodHint1Body) return;
      const hidden = els.qbPodHint1Body.classList.toggle('hidden');
      els.btnPodHint1.textContent = hidden ? '展开锦囊' : '收起锦囊';
    });
  }
  if (els.btnPodHint2) {
    els.btnPodHint2.addEventListener('click', () => {
      if (!els.qbPodHint2Body) return;
      const hidden = els.qbPodHint2Body.classList.toggle('hidden');
      els.btnPodHint2.textContent = hidden ? '查看答案' : '收起答案';
    });
  }
  if (els.btnPodAiWide) {
    els.btnPodAiWide.addEventListener('click', () => {
      podState.aiWide = !podState.aiWide;
      syncPodAiWideUi();
    });
  }
  if (els.btnPodAiSolve) {
    els.btnPodAiSolve.addEventListener('click', () => {
      startPodInlineAiSolve();
    });
  }
  if (els.btnPodAiStop) {
    els.btnPodAiStop.addEventListener('click', () => {
      abortPodInlineAi();
      const q = podState.queue[podState.index];
      if (q) renderPodAiSection(q);
    });
  }
  if (els.btnPodFollowupSend) {
    els.btnPodFollowupSend.addEventListener('click', submitPodFollowup);
  }
  if (els.qbPodFollowupInput) {
    els.qbPodFollowupInput.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        submitPodFollowup();
      }
    });
  }
  if (els.btnPodAiOpenFull) {
    els.btnPodAiOpenFull.addEventListener('click', () => {
      const q = podState.queue[podState.index];
      if (!q) return;
      closePracticePod();
      switchView('solve');
      if (typeof onSolvePublishedQuestion === 'function') {
        onSolvePublishedQuestion(q.id);
      }
    });
  }
  if (els.btnPodMistake) {
    els.btnPodMistake.addEventListener('click', () => {
      const q = podState.queue[podState.index];
      if (q && typeof onSavePublishedMistake === 'function') {
        onSavePublishedMistake(q.id);
      }
    });
  }
  if (els.btnPodConquer) {
    els.btnPodConquer.addEventListener('click', () => {
      const q = podState.queue[podState.index];
      if (!q) return;
      if (localState.qbConqueredIds.has(q.id)) {
        localState.qbConqueredIds.delete(q.id);
        podState.sprintConquered.delete(q.id);
      } else {
        localState.qbConqueredIds.add(q.id);
        if (podState.mode === 'sprint') podState.sprintConquered.add(q.id);
        showToast('🏆 已斩获此题！', 'success');
      }
      saveConqueredSet(localState.qbConqueredIds);
      updateConqueredStatUi();
      renderPodCurrentQuestion();
      // 同步刷新卡片网格上的“已斩获”角标
      const card = els.qbList && els.qbList.querySelector(`.qb-bento-card[data-qid="${q.id}"]`);
      if (card) {
        const isConq = localState.qbConqueredIds.has(q.id);
        card.classList.toggle('is-conquered', isConq);
        const top = card.querySelector('.qb-card-top');
        const oldBadge = top && top.querySelector('.qb-conquered-badge');
        if (isConq && top && !oldBadge) {
          top.insertAdjacentHTML('beforeend', '<span class="qb-conquered-badge">✓ 已斩获</span>');
        } else if (!isConq && oldBadge) {
          oldBadge.remove();
        }
      }
    });
  }
  if (els.btnPodPrev) {
    els.btnPodPrev.addEventListener('click', () => {
      if (podState.index > 0) {
        podState.index -= 1;
        renderPodCurrentQuestion();
      }
    });
  }
  if (els.btnPodNext) {
    els.btnPodNext.addEventListener('click', () => {
      if (podState.index < podState.queue.length - 1) {
        podState.index += 1;
        renderPodCurrentQuestion();
      } else if (podState.mode === 'sprint') {
        showSprintSummary();
      }
    });
  }

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && podState.open) {
      closePracticePod();
    }
  });
  window.addEventListener('resize', () => {
    if (podState.open && scratchState.active) redrawScratchCanvas();
  });

  // 首页星图入口状态条：点击跳转对应视图，并静默拉取全库 facets 数量
  const homeStatsStrip = $('homeAtlasStats');
  if (homeStatsStrip) {
    homeStatsStrip.querySelectorAll('[data-jump-view]').forEach((chip) => {
      chip.addEventListener('click', () => {
        const target = chip.dataset.jumpView;
        if (target) switchView(target);
      });
    });
    fetch('/api/v2/atlas/exam-points?limit=1', {
      headers: typeof getAuthHeaders === 'function' ? getAuthHeaders() : {},
    })
      .then((resp) => (resp.ok ? resp.json() : null))
      .then((data) => {
        if (data && data.facets) populateFacetOptions(data.facets);
      })
      .catch(() => {
        // 静默降级，不阻断首页上传解题
      });
  }

  return { switchView, refreshActiveView, openStarfieldByExamPoint, openGalaxyByNode };
}
