/**
 * StarPlus 1.0 · 3D 知识星河引擎（DAG 拓扑螺旋星河带，原生 HTML5 Canvas，零外部依赖）
 *
 * 与「考点星云（球面星海）」差异化设计：
 * - 3D 弯曲螺旋银河带布局：按 DAG 拓扑层（topo_layer）自星河上游向下游奔流铺展，各学科形成交织星河支流
 * - 多层级真实发光恒星光学贴图（炽白星核 + 日冕 + 十字/45° 衍射星芒 + 加法混合）
 * - 三色动态流光溯源：琥珀金流光（1~3 跳先修依赖链）+ 翡翠绿流光（直接后继解锁链）+ 幻紫光丝（横向关联）
 * - 默认缓慢自转；右键拖动 3D 上下左右旋转（带惯性阻尼）；左键平移；滚轮无极缩放；点击星团 Fly-To 飞向聚焦
 */

const GALAXY_PALETTES = {
  primary: {
    core: '#ecfdf5',
    inner: '#a7f3d0',
    mid: '#34d399',
    outer: '#047857',
  },
  junior_high: {
    core: '#f0f9ff',
    inner: '#bae6fd',
    mid: '#38bdf8',
    outer: '#0369a1',
  },
  high_school: {
    core: '#f5f3ff',
    inner: '#ddd6fe',
    mid: '#a78bfa',
    outer: '#6d28d9',
  },
  core_gold: {
    core: '#fffbeb',
    inner: '#fde68a',
    mid: '#fbbf24',
    outer: '#b45309',
  },
  rose_pink: {
    core: '#fdf2f8',
    inner: '#fbcfe8',
    mid: '#f472b6',
    outer: '#be185d',
  },
  coral_orange: {
    core: '#fff7ed',
    inner: '#fed7aa',
    mid: '#fb923c',
    outer: '#c2410c',
  },
  aqua_teal: {
    core: '#f0fdfa',
    inner: '#99f6e4',
    mid: '#2dd4bf',
    outer: '#0f766e',
  },
  experiment: {
    core: '#f0fdfa',
    inner: '#5eead4',
    mid: '#10b981',
    outer: '#047857',
  },
  skill: {
    core: '#fffbeb',
    inner: '#fde68a',
    mid: '#f59e0b',
    outer: '#b45309',
  },
  ancestor: {
    core: '#fffbeb',
    inner: '#fef08a',
    mid: '#f59e0b',
    outer: '#b45309',
  },
  successor: {
    core: '#ecfdf5',
    inner: '#a7f3d0',
    mid: '#10b981',
    outer: '#047857',
  },
  selected: {
    core: '#ffffff',
    inner: '#fef3c7',
    mid: '#facc15',
    outer: '#d97706',
  },
};

const BG_STAR_COLORS = [
  '219, 234, 254',
  '241, 245, 249',
  '233, 213, 255',
  '254, 249, 195',
  '186, 230, 253',
];

function hashFloat(str) {
  let h = 2166136261;
  for (let i = 0; i < str.length; i += 1) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return ((h >>> 0) % 100000) / 100000;
}

function clamp(v, min, max) {
  return Math.max(min, Math.min(max, v));
}

function resolveGalaxyPaletteKey(node, magnitude) {
  const nodeType = (node && node.node_type) || 'concept';
  if (nodeType === 'experiment') return 'experiment';
  if (nodeType === 'skill') return 'skill';
  if (magnitude >= 1.95) return 'core_gold';
  const subj = node.subject || 'math';
  if (subj === 'chinese') return 'rose_pink';
  if (subj === 'history' || subj === 'geography' || subj === 'politics') return 'coral_orange';
  if (subj === 'chemistry' || subj === 'biology' || subj === 'science') return 'aqua_teal';
  if (node.grade_level === 'primary') return 'primary';
  if (node.grade_level === 'junior_high') return 'junior_high';
  if (node.grade_level === 'high_school') return 'high_school';
  return 'junior_high';
}

function getEdgeStyle(relationType, alpha, isHot = false) {
  switch (relationType) {
    case 'VERIFIES':
      return {
        color: isHot ? `rgba(45, 212, 191, ${Math.min(1, alpha).toFixed(3)})` : `rgba(45, 212, 191, ${alpha.toFixed(3)})`,
        dash: [4, 3],
        width: isHot ? 1.7 : 0.9,
      };
    case 'IS_A':
      return {
        color: isHot ? `rgba(129, 140, 248, ${Math.min(1, alpha).toFixed(3)})` : `rgba(129, 140, 248, ${alpha.toFixed(3)})`,
        dash: [5, 3],
        width: isHot ? 1.65 : 0.9,
      };
    case 'LEADS_TO':
      return {
        color: isHot ? `rgba(251, 191, 36, ${Math.min(1, alpha).toFixed(3)})` : `rgba(251, 191, 36, ${alpha.toFixed(3)})`,
        dash: [6, 3],
        width: isHot ? 1.65 : 0.9,
      };
    case 'TESTS_SKILL':
      return {
        color: isHot ? `rgba(245, 158, 11, ${Math.min(1, alpha).toFixed(3)})` : `rgba(245, 158, 11, ${alpha.toFixed(3)})`,
        dash: [2, 4],
        width: isHot ? 1.5 : 0.85,
      };
    case 'PART_OF':
      return {
        color: isHot ? `rgba(148, 163, 184, ${Math.min(1, alpha).toFixed(3)})` : `rgba(148, 163, 184, ${alpha.toFixed(3)})`,
        dash: [2, 3],
        width: isHot ? 1.4 : 0.8,
      };
    case 'PREREQUISITE':
      return {
        color: isHot ? `rgba(125, 211, 252, ${Math.min(1, alpha).toFixed(3)})` : `rgba(96, 165, 250, ${alpha.toFixed(3)})`,
        dash: [],
        width: isHot ? 1.6 : 0.85,
      };
    case 'RELATED':
    default:
      return {
        color: isHot ? `rgba(148, 200, 214, ${Math.min(1, alpha).toFixed(3)})` : `rgba(148, 196, 208, ${alpha.toFixed(3)})`,
        dash: [3, 4],
        width: isHot ? 1.4 : 0.82,
      };
  }
}

function createStarSprite(style, size = 128) {
  const c = document.createElement('canvas');
  c.width = size;
  c.height = size;
  const ctx = c.getContext('2d');
  const half = size / 2;

  const outerGrad = ctx.createRadialGradient(half, half, 0, half, half, half);
  outerGrad.addColorStop(0.0, 'rgba(255,255,255,0.96)');
  outerGrad.addColorStop(0.09, style.inner);
  outerGrad.addColorStop(0.24, `${style.mid}99`);
  outerGrad.addColorStop(0.52, `${style.outer}30`);
  outerGrad.addColorStop(1.0, 'rgba(0,0,0,0)');
  ctx.fillStyle = outerGrad;
  ctx.fillRect(0, 0, size, size);

  ctx.save();
  ctx.translate(half, half);
  const drawSpike = (angle, len, width, alpha) => {
    ctx.save();
    ctx.rotate(angle);
    const g = ctx.createLinearGradient(-len, 0, len, 0);
    g.addColorStop(0.0, 'rgba(255,255,255,0)');
    g.addColorStop(0.32, `${style.mid}${Math.round(alpha * 0.42 * 255).toString(16).padStart(2, '0')}`);
    g.addColorStop(0.5, `rgba(255,255,255,${alpha})`);
    g.addColorStop(0.68, `${style.mid}${Math.round(alpha * 0.42 * 255).toString(16).padStart(2, '0')}`);
    g.addColorStop(1.0, 'rgba(255,255,255,0)');
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.moveTo(-len, 0);
    ctx.quadraticCurveTo(0, -width, len, 0);
    ctx.quadraticCurveTo(0, width, -len, 0);
    ctx.closePath();
    ctx.fill();
    ctx.restore();
  };

  drawSpike(0, half * 0.94, size * 0.022, 0.92);
  drawSpike(Math.PI / 2, half * 0.94, size * 0.022, 0.92);
  drawSpike(Math.PI / 4, half * 0.46, size * 0.014, 0.56);
  drawSpike(-Math.PI / 4, half * 0.46, size * 0.014, 0.56);
  ctx.restore();

  const coreGrad = ctx.createRadialGradient(half, half, 0, half, half, size * 0.12);
  coreGrad.addColorStop(0.0, '#ffffff');
  coreGrad.addColorStop(0.45, style.core);
  coreGrad.addColorStop(1.0, 'rgba(255,255,255,0)');
  ctx.fillStyle = coreGrad;
  ctx.beginPath();
  ctx.arc(half, half, size * 0.12, 0, Math.PI * 2);
  ctx.fill();

  return c;
}

function createTypeAuraSprite(hexColor, shape = 'ring', size = 64) {
  const c = document.createElement('canvas');
  c.width = size;
  c.height = size;
  const ctx = c.getContext('2d');
  const half = size / 2;
  ctx.save();
  ctx.translate(half, half);
  ctx.strokeStyle = hexColor;
  ctx.lineWidth = 2.1;
  ctx.globalAlpha = 0.78;
  if (shape === 'diamond') {
    const r = size * 0.34;
    ctx.beginPath();
    ctx.moveTo(0, -r);
    ctx.lineTo(r, 0);
    ctx.lineTo(0, r);
    ctx.lineTo(-r, 0);
    ctx.closePath();
    ctx.stroke();
  } else {
    ctx.setLineDash([4, 3]);
    ctx.beginPath();
    ctx.arc(0, 0, size * 0.31, 0, Math.PI * 2);
    ctx.stroke();
  }
  ctx.restore();
  return c;
}

export class Galaxy3D {
  constructor(container, options = {}) {
    this.container = container;
    this.onSelectNode = options.onSelectNode || (() => {});
    this.onHoverNode = options.onHoverNode || (() => {});
    this.getStreamLabel = options.getStreamLabel || ((subj, count) => `${subj} 星河 (${count})`);

    this.canvas = document.createElement('canvas');
    this.canvas.className = 'sf3d-canvas';
    this.ctx = this.canvas.getContext('2d', { alpha: false });
    this.container.innerHTML = '';
    this.container.appendChild(this.canvas);

    this.sprites = {};
    for (const [k, style] of Object.entries(GALAXY_PALETTES)) {
      this.sprites[k] = createStarSprite(style, 128);
    }
    // 为实验与技能预绘制极轻量辨识光环（零运行时额外绘制负担）
    this.typeRingSprites = {
      experiment: createTypeAuraSprite('#2dd4bf', 'ring'),
      skill: createTypeAuraSprite('#fbbf24', 'diamond'),
    };

    this.width = 1280;
    this.height = 720;
    this.dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    this.fov = 680;

    // 正面微俯视角：清晰展现“从左到右”横贯天际的 3D 星河
    this.defaultYaw = 0.06;
    this.defaultPitch = 0.14;
    this.defaultDistance = 760;
    this.flowSpan = 1680;
    this.yaw = this.defaultYaw;
    this.pitch = this.defaultPitch;
    this.distance = this.defaultDistance;
    this.targetDistance = this.defaultDistance;
    this.velYaw = 0;
    this.velPitch = 0;
    this.panX = 0;
    this.panY = 0;
    this.targetPanX = 0;
    this.targetPanY = 0;
    // 3D 相机注视点（世界坐标）：点击节点时精确移动到目标节点，确保其严格居中且旋转/缩放不漂移
    this.focusX = 0;
    this.focusY = 0;
    this.focusZ = 0;

    // 默认开启：视角温和 3D 呼吸微摆（保持从左到右流向清晰，右键仍可 360° 自由旋转）+ 河道星尘自左向右流动
    this.autoRotate = true;
    this.swayPhase = 0;
    this.flyTarget = null;

    this.nodes = [];
    this.edges = [];
    this.streams = [];
    this.nodeById = new Map();
    this.selectedId = null;
    this.hoveredId = null;
    this.ancestorIdSet = new Set();
    this.successorIdSet = new Set();
    this.projectedNodes = [];

    this.bgStars = this._generateBgStars(1400);
    // 沿从左到右星河主轴缓慢流淌的 260 颗动态光尘粒子
    this.flowParticles = this._generateFlowParticles(260);
    // 沿从左到右河道铺展的柔和银河星云带（克制低饱和，绝不喧宾夺主）
    this.riverNebulas = [
      { x: -520, y: 40, z: -20, r: 340, color: 'rgba(52, 211, 153, 0.08)' },
      { x: -180, y: -35, z: 30, r: 390, color: 'rgba(56, 189, 248, 0.10)' },
      { x: 180, y: 35, z: -25, r: 410, color: 'rgba(139, 92, 246, 0.11)' },
      { x: 520, y: -30, z: 20, r: 360, color: 'rgba(192, 132, 252, 0.09)' },
    ];

    this.dragMode = null;
    this.pointerId = null;
    this.lastX = 0;
    this.lastY = 0;
    this.downX = 0;
    this.downY = 0;
    this.moved = false;

    this.active = false;
    this.rafId = null;
    this.startTime = performance.now();

    this._bindEvents();
    this.resize();
  }

  _generateBgStars(count) {
    const arr = [];
    for (let i = 0; i < count; i += 1) {
      const u = hashFloat(`gxb_u_${i}`);
      const v = hashFloat(`gxb_v_${i}`);
      const theta = u * Math.PI * 2;
      const phi = Math.acos(2 * v - 1);
      const radius = 840 + hashFloat(`gxb_r_${i}`) * 720;
      const sinPhi = Math.sin(phi);
      arr.push({
        x: radius * sinPhi * Math.cos(theta),
        y: radius * Math.cos(phi),
        z: radius * sinPhi * Math.sin(theta),
        size: 0.55 + Math.pow(hashFloat(`gxb_s_${i}`), 2.3) * 1.85,
        alpha: 0.2 + hashFloat(`gxb_a_${i}`) * 0.72,
        twinkleSpeed: 0.8 + hashFloat(`gxb_ts_${i}`) * 2.2,
        twinklePhase: hashFloat(`gxb_tp_${i}`) * Math.PI * 2,
        color: BG_STAR_COLORS[Math.floor(hashFloat(`gxb_c_${i}`) * BG_STAR_COLORS.length)],
        hasMiniCross: hashFloat(`gxb_mc_${i}`) > 0.94,
      });
    }
    return arr;
  }

  _generateFlowParticles(count) {
    const arr = [];
    for (let i = 0; i < count; i += 1) {
      arr.push({
        t: hashFloat(`fp_t_${i}`),
        speed: 0.018 + hashFloat(`fp_v_${i}`) * 0.032,
        laneY: (hashFloat(`fp_y_${i}`) - 0.5) * 320,
        laneZ: (hashFloat(`fp_z_${i}`) - 0.5) * 240,
        size: 1.0 + hashFloat(`fp_s_${i}`) * 1.8,
        alpha: 0.25 + hashFloat(`fp_a_${i}`) * 0.55,
        color: BG_STAR_COLORS[Math.floor(hashFloat(`fp_c_${i}`) * BG_STAR_COLORS.length)],
      });
    }
    return arr;
  }

  _bindEvents() {
    this._onResize = () => this.resize();
    window.addEventListener('resize', this._onResize);

    this._onContextMenu = (e) => {
      e.preventDefault();
    };
    this.canvas.addEventListener('contextmenu', this._onContextMenu);

    this._onPointerDown = (e) => {
      if (e.pointerType==='touch'||e.button===2 || (e.button === 0 && (e.altKey || e.shiftKey))) {
        this.dragMode = 'rotate';
      } else if (e.button === 0) {
        this.dragMode = 'pan';
      } else {
        return;
      }
      this.pointerId = e.pointerId;
      this.lastX = e.clientX;
      this.lastY = e.clientY;
      this.downX = e.clientX;
      this.downY = e.clientY;
      this.moved = false;
      this.flyTarget = null;
      this.velYaw = 0;
      this.velPitch = 0;
      try {
        this.canvas.setPointerCapture(e.pointerId);
      } catch (_) {}
      this.canvas.style.cursor = this.dragMode === 'rotate' ? 'grabbing' : 'move';
    };

    this._onPointerMove = (e) => {
      const rect = this.canvas.getBoundingClientRect();
      const mx = e.clientX - rect.left;
      const my = e.clientY - rect.top;

      if (this.dragMode && this.pointerId === e.pointerId) {
        const dx = e.clientX - this.lastX;
        const dy = e.clientY - this.lastY;
        this.lastX = e.clientX;
        this.lastY = e.clientY;
        if (Math.hypot(e.clientX - this.downX, e.clientY - this.downY) > 4) {
          this.moved = true;
        }
        if (this.dragMode === 'rotate') {
          const sens = 0.0052;
          this.yaw += dx * sens;
          this.pitch = clamp(this.pitch + dy * sens, -1.38, 1.38);
          this.velYaw = dx * sens * 0.72;
          this.velPitch = dy * sens * 0.72;
        } else if (this.dragMode === 'pan') {
          this.targetPanX = clamp(this.targetPanX + dx, -this.width * 0.48, this.width * 0.48);
          this.targetPanY = clamp(this.targetPanY + dy, -this.height * 0.48, this.height * 0.48);
          this.panX = this.targetPanX;
          this.panY = this.targetPanY;
        }
        return;
      }

      const hit = this._hitTest(mx, my);
      const nextHover = hit ? hit.node.id : null;
      if (nextHover !== this.hoveredId) {
        this.hoveredId = nextHover;
        this.canvas.style.cursor = nextHover ? 'pointer' : 'grab';
        this.onHoverNode(hit ? hit.node.raw : null, hit ? { x: hit.sx, y: hit.sy } : null);
      }
    };

    this._onPointerUp = (e) => {
      if (this.pointerId !== e.pointerId) return;
      const wasClick = !this.moved && e.button === 0;
      const rect = this.canvas.getBoundingClientRect();
      const mx = e.clientX - rect.left;
      const my = e.clientY - rect.top;

      this.dragMode = null;
      this.pointerId = null;
      this.canvas.style.cursor = this.hoveredId ? 'pointer' : 'grab';
      try {
        this.canvas.releasePointerCapture(e.pointerId);
      } catch (_) {}

      if (wasClick) {
        const hit = this._hitTest(mx, my);
        if (hit) {
          this.selectNode(hit.node.id, true);
        }
      }
    };

    this._onWheel = (e) => {
      e.preventDefault();
      this.flyTarget = null;
      const factor = e.deltaY > 0 ? 1.11 : 0.9;
      this.targetDistance = clamp(this.targetDistance * factor, 175, 1500);
    };

    this._onDblClick = () => {
      this.resetView();
    };

    this.canvas.addEventListener('pointerdown', this._onPointerDown);
    this.canvas.addEventListener('pointermove', this._onPointerMove);
    this.canvas.addEventListener('pointerup', this._onPointerUp);
    this.canvas.addEventListener('pointercancel', this._onPointerUp);
    this.canvas.addEventListener('wheel', this._onWheel, { passive: false });
    this.canvas.addEventListener('dblclick', this._onDblClick);
  }

  resize() {
    const rect = this.container.getBoundingClientRect();
    const w = Math.max(320, Math.round(rect.width || window.innerWidth));
    const h = Math.max(320, Math.round(rect.height || window.innerHeight));
    this.width = w;
    this.height = h;
    this.dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    this.canvas.width = Math.round(w * this.dpr);
    this.canvas.height = Math.round(h * this.dpr);
    this.canvas.style.width = `${w}px`;
    this.canvas.style.height = `${h}px`;
    this.fov = Math.min(w, h) * 0.92;
  }

  setActive(active) {
    this.active = Boolean(active);
    if (this.active) {
      this.resize();
      if (!this.rafId) {
        this._loop();
      }
    } else if (this.rafId) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
  }

  toggleAutoRotate() {
    this.autoRotate = !this.autoRotate;
    return this.autoRotate;
  }

  resetView() {
    this.flyTarget = {
      yaw: this.defaultYaw,
      pitch: this.defaultPitch,
      distance: this.defaultDistance,
      panX: 0,
      panY: 0,
      focusX: 0,
      focusY: 0,
      focusZ: 0,
    };
  }

  zoomBy(factor) {
    this.flyTarget = null;
    this.targetDistance = clamp(this.targetDistance * factor, 175, 1500);
  }

  setTraceHighlight(focusId, ancestorIds = [], successorIds = []) {
    this.selectedId = focusId || this.selectedId;
    this.ancestorIdSet = new Set(ancestorIds || []);
    this.successorIdSet = new Set(successorIds || []);
  }

  setData(data) {
    const rawNodes = (data && data.nodes) || [];
    const rawEdges = (data && data.edges) || [];

    this.nodes = [];
    this.edges = [];
    this.streams = [];
    this.nodeById.clear();
    this.selectedId = null;
    this.hoveredId = null;
    this.ancestorIdSet.clear();
    this.successorIdSet.clear();
    this.flyTarget = null;
    this.velYaw = 0;
    this.velPitch = 0;
    this.swayPhase = 0;
    this.panX = 0;
    this.panY = 0;
    this.targetPanX = 0;
    this.targetPanY = 0;
    this.focusX = 0;
    this.focusY = 0;
    this.focusZ = 0;

    if (rawNodes.length === 0) {
      this.yaw = this.defaultYaw;
      this.pitch = this.defaultPitch;
      this.distance = this.defaultDistance;
      this.targetDistance = this.defaultDistance;
      return;
    }

    // 统计实际包含的学段，避免单学段/双学段筛选时被硬压在河道一侧
    const presentGrades = [];
    for (const g of ['primary', 'junior_high', 'high_school']) {
      if (rawNodes.some((n) => n.grade_level === g)) presentGrades.push(g);
    }
    const gradeSpanCount = presentGrades.length;
    const gradePosMap = new Map();
    if (gradeSpanCount === 2) {
      gradePosMap.set(presentGrades[0], 0);
      gradePosMap.set(presentGrades[1], 1);
    } else if (gradeSpanCount >= 3) {
      gradePosMap.set('primary', 0);
      gradePosMap.set('junior_high', 1);
      gradePosMap.set('high_school', 2);
    }

    // 按学科构建并行彩带支流；所有支流统一沿 X 轴从左向右（小学/先修 -> 初中 -> 高中/高阶）蜿蜒流淌
    const bySubject = new Map();
    for (const n of rawNodes) {
      const s = n.subject || 'math';
      if (!bySubject.has(s)) bySubject.set(s, []);
      bySubject.get(s).push(n);
    }

    const subjects = Array.from(bySubject.keys());
    const subjCount = subjects.length;
    const riverLength = rawNodes.length > 3500 ? 1820 : rawNodes.length > 800 ? 1560 : rawNodes.length > 300 ? 1280 : 980;

    subjects.forEach((subj, sIdx) => {
      const list = bySubject.get(subj);
      const maxTopo = list.reduce((m, n) => Math.max(m, n.topo_layer || 0), 1);
      // 各学科在河道截面（Y-Z 平面）上错落分层，避免堆叠成团
      const laneNorm = subjCount <= 1 ? 0 : (sIdx / (subjCount - 1)) * 2 - 1; // [-1, 1]
      const laneYBase = laneNorm * (subjCount > 1 ? 165 : 0);
      const laneZBase = Math.sin((sIdx + 0.5) * 1.7) * (subjCount > 1 ? 135 : 0);

      let sumX = 0;
      let sumY = 0;
      let sumZ = 0;

      list.forEach((n, idx) => {
        const topoNorm = (n.topo_layer || 0) / Math.max(1, maxTopo);
        const orderNorm = idx / Math.max(1, list.length);
        const jitterT = hashFloat(`gxt_${n.code}`);
        // 严格从左到右的演化进度 t ∈ [0, 1]；单学段/双学段自适应铺满整条星河带
        let t;
        if (gradeSpanCount <= 1) {
          t = clamp(topoNorm * 0.52 + orderNorm * 0.34 + jitterT * 0.14, 0, 1);
        } else if (gradeSpanCount === 2) {
          const gPos = gradePosMap.get(n.grade_level) ?? 0.5;
          t = clamp(gPos * 0.48 + topoNorm * 0.28 + orderNorm * 0.16 + jitterT * 0.08, 0, 1);
        } else {
          const gRank = gradePosMap.get(n.grade_level) ?? 1;
          t = clamp(gRank * 0.31 + topoNorm * 0.24 + orderNorm * 0.14 + jitterT * 0.08, 0, 1);
        }

        // 主河道 X 轴从左 (-riverLength/2) 流向右 (+riverLength/2)
        const x = (t - 0.5) * riverLength;
        // 银河 S 形蜿蜒起伏波浪（使河道优雅灵动，而不是僵硬的矩形网格）
        const riverWaveY = Math.sin(t * Math.PI * 1.7 + sIdx * 0.35) * 68;
        const riverWaveZ = Math.cos(t * Math.PI * 1.4 + sIdx * 0.45) * 58;

        // 支流横截面离散宽度（控制适中，保持“星河带”而非“球团”）
        const spreadY = subjCount <= 1 ? 82 : 34;
        const spreadZ = subjCount <= 1 ? 95 : 48;
        const jy = (hashFloat(`gx_y_${n.code}`) - 0.5) * 2 * spreadY;
        const jz = (hashFloat(`gx_z_${n.code}`) - 0.5) * 2 * spreadZ;

        const y = laneYBase + riverWaveY + jy;
        const z = laneZBase + riverWaveZ + jz;

        sumX += x;
        sumY += y;
        sumZ += z;

        const deg = (n.prereq_count || 0) + (n.successor_count || 0);
        const epCnt = n.exam_point_count || 0;
        const magnitude = clamp(
          0.95 + Math.log2(deg + 1) * 0.26 + Math.log2(epCnt + 1) * 0.18,
          0.95,
          2.45
        );

        const starObj = {
          id: n.id,
          code: n.code,
          name: n.name,
          nodeType: n.node_type || 'concept',
          x,
          y,
          z,
          magnitude,
          paletteKey: resolveGalaxyPaletteKey(n, magnitude),
          twinklePhase: hashFloat(`gxtp_${n.code}`) * Math.PI * 2,
          twinkleSpeed: 1.0 + hashFloat(`gxts_${n.code}`) * 1.8,
          raw: n,
        };
        this.nodes.push(starObj);
        this.nodeById.set(n.id, starObj);
      });

      this.streams.push({
        subject: subj,
        x: sumX / list.length,
        y: sumY / list.length,
        z: sumZ / list.length,
        label: this.getStreamLabel(subj, list.length),
      });
    });

    // 强制几何包围盒中心归零：无论筛选何种学科/学段/类型，整片星云始终严格居中于世界原点 (0,0,0)
    let minX = Infinity;
    let maxX = -Infinity;
    let minY = Infinity;
    let maxY = -Infinity;
    let minZ = Infinity;
    let maxZ = -Infinity;
    for (const n of this.nodes) {
      if (n.x < minX) minX = n.x;
      if (n.x > maxX) maxX = n.x;
      if (n.y < minY) minY = n.y;
      if (n.y > maxY) maxY = n.y;
      if (n.z < minZ) minZ = n.z;
      if (n.z > maxZ) maxZ = n.z;
    }
    const centerX = (minX + maxX) * 0.5;
    const centerY = (minY + maxY) * 0.5;
    const centerZ = (minZ + maxZ) * 0.5;
    for (const n of this.nodes) {
      n.x -= centerX;
      n.y -= centerY;
      n.z -= centerZ;
    }
    for (const st of this.streams) {
      st.x -= centerX;
      st.y -= centerY;
      st.z -= centerZ;
    }

    const spanX = Math.max(240, maxX - minX);
    const spanY = Math.max(140, maxY - minY);
    this.flowSpan = Math.max(680, spanX * 1.04);

    // 同步缩放背景星云带，确保柔和星云始终包裹在当前星河中心
    const nebScale = clamp(spanX / 1450, 0.55, 1.18);
    const nebBaseXs = [-0.36, -0.12, 0.12, 0.36];
    const nebBaseYs = [40, -35, 35, -30];
    const nebBaseZs = [-20, 30, -25, 20];
    const nebBaseRs = [340, 390, 410, 360];
    for (let i = 0; i < this.riverNebulas.length; i += 1) {
      this.riverNebulas[i].x = nebBaseXs[i] * spanX;
      this.riverNebulas[i].y = nebBaseYs[i] * nebScale;
      this.riverNebulas[i].z = nebBaseZs[i] * nebScale;
      this.riverNebulas[i].r = nebBaseRs[i] * nebScale;
    }

    // 自适应计算全景取景距离，使筛选后的整片星云饱满且完整居中落在视口内
    const safeW = Math.max(320, this.width);
    const safeH = Math.max(320, this.height);
    const fitDistX = (spanX * 0.5 * this.fov) / (safeW * 0.43);
    const fitDistY = (spanY * 0.5 * this.fov) / (safeH * 0.34);
    this.defaultDistance = clamp(Math.max(fitDistX, fitDistY, 560), 560, 1220);

    // 切换筛选条件后自动复位至全景居中视角
    this.yaw = this.defaultYaw;
    this.pitch = this.defaultPitch;
    this.distance = this.defaultDistance;
    this.targetDistance = this.defaultDistance;

    for (const e of rawEdges) {
      if (!this.nodeById.has(e.source) || !this.nodeById.has(e.target)) continue;
      this.edges.push({
        source: e.source,
        target: e.target,
        relation_type: e.relation_type || 'PREREQUISITE',
      });
    }
  }

  selectNode(id, shouldFly = false) {
    const node = this.nodeById.get(id);
    if (!node) return;
    this.selectedId = id;
    if (shouldFly) {
      this._flyToNode(node);
    }
    this.onSelectNode(node.raw);
  }

  focusById(id, shouldFly = true) {
    if (!id || !this.nodeById.has(id)) return false;
    this.selectNode(id, shouldFly);
    return true;
  }

  _flyToNode(node) {
    // 将 3D 相机注视点精确移动到目标知识点并清零屏幕偏移，确保其严格回到浏览器页面正中央
    this.flyTarget = {
      yaw: clamp(-node.x * 0.0003, -0.32, 0.32),
      pitch: clamp(node.y * 0.0004 + 0.14, -0.45, 0.45),
      distance: clamp(Math.min(this.targetDistance, 440), 260, 480),
      panX: 0,
      panY: 0,
      focusX: node.x,
      focusY: node.y,
      focusZ: node.z,
    };
  }

  _project(x, y, z, cosY, sinY, cosP, sinP) {
    const rx = x - this.focusX;
    const ry = y - this.focusY;
    const rz = z - this.focusZ;
    const x1 = rx * cosY - rz * sinY;
    const z1 = rx * sinY + rz * cosY;
    const y2 = ry * cosP - z1 * sinP;
    const z2 = ry * sinP + z1 * cosP;

    const camZ = z2 + this.distance;
    if (camZ < 24) return null;
    const scale = this.fov / camZ;
    return {
      sx: this.width * 0.5 + this.panX + x1 * scale,
      sy: this.height * 0.5 + this.panY + y2 * scale,
      scale,
      depth: camZ,
    };
  }

  _hitTest(mx, my) {
    let best = null;
    let bestScore = Infinity;
    for (let i = this.projectedNodes.length - 1; i >= 0; i -= 1) {
      const p = this.projectedNodes[i];
      const hitR = Math.max(12, p.drawSize * 0.34);
      const dx = mx - p.sx;
      if (dx > hitR || dx < -hitR) continue;
      const dy = my - p.sy;
      if (dy > hitR || dy < -hitR) continue;
      const distSq = dx * dx + dy * dy;
      if (distSq <= hitR * hitR) {
        const dist = Math.sqrt(distSq);
        const score = dist - (p.node.id === this.selectedId ? 4 : 0);
        if (score < bestScore) {
          bestScore = score;
          best = p;
        }
      }
    }
    return best;
  }

  _stepPhysics() {
    this.distance += (this.targetDistance - this.distance) * 0.14;

    if (this.flyTarget) {
      const f = this.flyTarget;
      const lerp = 0.11;
      this.yaw += (f.yaw - this.yaw) * lerp;
      this.pitch += (f.pitch - this.pitch) * lerp;
      this.targetDistance += (f.distance - this.targetDistance) * lerp;
      this.panX += (f.panX - this.panX) * lerp;
      this.panY += (f.panY - this.panY) * lerp;
      this.focusX += (f.focusX - this.focusX) * lerp;
      this.focusY += (f.focusY - this.focusY) * lerp;
      this.focusZ += (f.focusZ - this.focusZ) * lerp;
      this.targetPanX = this.panX;
      this.targetPanY = this.panY;

      if (
        Math.abs(f.yaw - this.yaw) < 0.002 &&
        Math.abs(f.pitch - this.pitch) < 0.002 &&
        Math.abs(f.distance - this.targetDistance) < 1.5 &&
        Math.abs(f.distance - this.distance) < 1.5 &&
        Math.abs(f.panX - this.panX) < 0.5 &&
        Math.abs(f.panY - this.panY) < 0.5 &&
        Math.abs(f.focusX - this.focusX) < 0.5 &&
        Math.abs(f.focusY - this.focusY) < 0.5 &&
        Math.abs(f.focusZ - this.focusZ) < 0.5
      ) {
        this.yaw = f.yaw;
        this.pitch = f.pitch;
        this.distance = f.distance;
        this.targetDistance = f.distance;
        this.panX = f.panX;
        this.panY = f.panY;
        this.targetPanX = f.panX;
        this.targetPanY = f.panY;
        this.focusX = f.focusX;
        this.focusY = f.focusY;
        this.focusZ = f.focusZ;
        this.flyTarget = null;
      }
      return;
    }

    if (!this.dragMode) {
      if (Math.abs(this.velYaw) > 0.00005 || Math.abs(this.velPitch) > 0.00005) {
        this.yaw += this.velYaw;
        this.pitch = clamp(this.pitch + this.velPitch, -1.38, 1.38);
        this.velYaw *= 0.93;
        this.velPitch *= 0.93;
      } else if (this.autoRotate) {
        // 温和 3D 呼吸微摆（±10°），始终保持从左向右星河流向不被翻转；右键仍可任意 360° 旋转
        this.swayPhase += 0.006;
        this.yaw += Math.cos(this.swayPhase) * 0.00075;
      }
    }
  }

  _render(now) {
    const ctx = this.ctx;
    const w = this.width;
    const h = this.height;
    const tSec = (now - this.startTime) * 0.001;

    ctx.save();
    ctx.scale(this.dpr, this.dpr);

    // 1. 深空星河底色（略带神秘紫靛渐变，与考点星云深蓝区分）
    const bgGrad = ctx.createRadialGradient(w * 0.5, h * 0.45, 40, w * 0.5, h * 0.5, Math.max(w, h) * 0.88);
    bgGrad.addColorStop(0, '#0c0f2c');
    bgGrad.addColorStop(0.55, '#040718');
    bgGrad.addColorStop(1, '#01030b');
    ctx.fillStyle = bgGrad;
    ctx.fillRect(0, 0, w, h);

    const cosY = Math.cos(this.yaw);
    const sinY = Math.sin(this.yaw);
    const cosP = Math.cos(this.pitch);
    const sinP = Math.sin(this.pitch);

    // 2. 银河星云带
    ctx.save();
    ctx.globalCompositeOperation = 'lighter';
    for (const neb of this.riverNebulas) {
      const p = this._project(neb.x, neb.y, neb.z, cosY, sinY, cosP, sinP);
      if (!p) continue;
      const rad = neb.r * clamp(p.scale, 0.35, 1.4);
      const ng = ctx.createRadialGradient(p.sx, p.sy, 0, p.sx, p.sy, rad);
      ng.addColorStop(0, neb.color);
      ng.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.fillStyle = ng;
      ctx.beginPath();
      ctx.arc(p.sx, p.sy, rad, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.restore();

    // 3. 3D 远景微星
    const bgCosY = Math.cos(this.yaw * 0.62);
    const bgSinY = Math.sin(this.yaw * 0.62);
    const bgCosP = Math.cos(this.pitch * 0.62);
    const bgSinP = Math.sin(this.pitch * 0.62);
    const bgFov = Math.min(w, h) * 0.85;

    for (let i = 0; i < this.bgStars.length; i += 1) {
      const s = this.bgStars[i];
      const x1 = s.x * bgCosY - s.z * bgSinY;
      const z1 = s.x * bgSinY + s.z * bgCosY;
      const y2 = s.y * bgCosP - z1 * bgSinP;
      const z2 = s.y * bgSinP + z1 * bgCosP;
      if (z2 < 80) continue;
      const sc = bgFov / (z2 + 120);
      const sx = w * 0.5 + x1 * sc;
      const sy = h * 0.5 + y2 * sc;
      if (sx < -4 || sx > w + 4 || sy < -4 || sy > h + 4) continue;

      const twinkle = 0.65 + 0.35 * Math.sin(tSec * s.twinkleSpeed + s.twinklePhase);
      const alpha = s.alpha * twinkle;
      const r = s.size * clamp(sc * 1.35, 0.45, 1.35);
      ctx.fillStyle = `rgba(${s.color}, ${alpha.toFixed(3)})`;
      ctx.beginPath();
      ctx.arc(sx, sy, r, 0, Math.PI * 2);
      ctx.fill();

      if (s.hasMiniCross && alpha > 0.52) {
        const arm = r * 4;
        ctx.strokeStyle = `rgba(${s.color}, ${(alpha * 0.42).toFixed(3)})`;
        ctx.lineWidth = 0.7;
        ctx.beginPath();
        ctx.moveTo(sx - arm, sy);
        ctx.lineTo(sx + arm, sy);
        ctx.moveTo(sx, sy - arm);
        ctx.lineTo(sx, sy + arm);
        ctx.stroke();
      }
    }

    // 3.5 从左向右奔涌的星河流光粒子（营造真实的星河流动感）
    const flowSpan = this.flowSpan || (this.nodes.length > 800 ? 1680 : 1280);
    ctx.save();
    for (let i = 0; i < this.flowParticles.length; i += 1) {
      const fp = this.flowParticles[i];
      const prog = this.autoRotate ? (fp.t + tSec * fp.speed) % 1 : fp.t;
      const fx = (prog - 0.5) * flowSpan;
      const fy = fp.laneY + Math.sin(prog * Math.PI * 1.7) * 65;
      const fz = fp.laneZ + Math.cos(prog * Math.PI * 1.4) * 55;
      const p = this._project(fx, fy, fz, cosY, sinY, cosP, sinP);
      if (!p || p.sx < -20 || p.sx > w + 20 || p.sy < -20 || p.sy > h + 20) continue;

      const edgeFade = Math.sin(prog * Math.PI); // 河源渐入、河口渐出
      const alpha = fp.alpha * edgeFade * clamp(1.1 - p.depth / 1800, 0.2, 1);
      if (alpha < 0.04) continue;

      const tailLen = (10 + fp.size * 6) * clamp(p.scale, 0.4, 1.3);
      const grad = ctx.createLinearGradient(p.sx - tailLen, p.sy, p.sx, p.sy);
      grad.addColorStop(0, `rgba(${fp.color}, 0)`);
      grad.addColorStop(1, `rgba(${fp.color}, ${alpha.toFixed(3)})`);
      ctx.strokeStyle = grad;
      ctx.lineWidth = fp.size * clamp(p.scale, 0.45, 1.15);
      ctx.beginPath();
      ctx.moveTo(p.sx - tailLen, p.sy);
      ctx.lineTo(p.sx, p.sy);
      ctx.stroke();
    }
    ctx.restore();

    // 4. 投影所有知识星团节点（全量 8k~10k 节点下跳过视口外剔除与非必要排序以稳住 60fps）
    const projMap = new Map();
    const projected = [];
    const keyProjected = [];
    const nodeCount = this.nodes.length;
    const isHugeGraph = nodeCount > 3500;
    const densitySizeFactor = nodeCount > 4000 ? 0.36 : nodeCount > 1000 ? 0.48 : nodeCount > 400 ? 0.68 : 0.92;
    const hasEdges = this.edges.length > 0;
    for (let i = 0; i < nodeCount; i += 1) {
      const node = this.nodes[i];
      const p = this._project(node.x, node.y, node.z, cosY, sinY, cosP, sinP);
      if (!p) continue;
      const isSelected = node.id === this.selectedId;
      const isHovered = node.id === this.hoveredId;
      const isAncestor = !isSelected && this.ancestorIdSet.has(node.id);
      const isSuccessor = !isSelected && this.successorIdSet.has(node.id);
      const isTrace = isSelected || isHovered || isAncestor || isSuccessor;

      const twinkle = isHugeGraph && !isTrace ? 1 : 0.88 + 0.12 * Math.sin(tSec * node.twinkleSpeed + node.twinklePhase);
      const typeBoost = node.nodeType === 'experiment' || node.nodeType === 'skill' ? 1.16 : 1;
      const baseSize = (18 + node.magnitude * 11) * densitySizeFactor * typeBoost * clamp(p.scale, 0.32, 2.2) * twinkle;
      const boost = isSelected ? 2.25 : isHovered ? 1.8 : (isAncestor || isSuccessor) ? 1.55 : 1;
      const entry = {
        node,
        sx: p.sx,
        sy: p.sy,
        scale: p.scale,
        depth: p.depth,
        drawSize: baseSize * boost,
        isSelected,
        isHovered,
        isAncestor,
        isSuccessor,
      };
      if (hasEdges || isTrace) {
        projMap.set(node.id, entry);
      }
      if (p.sx < -48 || p.sx > w + 48 || p.sy < -48 || p.sy > h + 48) continue;
      if (isTrace) {
        keyProjected.push(entry);
      }
      projected.push(entry);
    }
    if (!isHugeGraph) {
      projected.sort((a, b) => b.depth - a.depth);
    }
    this.projectedNodes = projected;

    const hasFocus = Boolean(this.selectedId);
    const ancWithSelf = new Set(this.ancestorIdSet);
    if (this.selectedId) ancWithSelf.add(this.selectedId);

    // 5. 绘制有向先修与语义星轨（PREREQUISITE / VERIFIES / IS_A / LEADS_TO / RELATED 等）
    if (this.edges.length > 0) {
      ctx.save();
      const maxBgEdges = nodeCount > 4000 ? 680 : 750;
      const bgStep = this.edges.length > 900 ? Math.ceil(this.edges.length / maxBgEdges) : 1;
      for (let i = 0; i < this.edges.length; i += 1) {
        const e = this.edges[i];
        const isPrereq = e.relation_type === 'PREREQUISITE';
        const isAncEdge = hasFocus && isPrereq && ancWithSelf.has(e.source) && ancWithSelf.has(e.target);
        const isSuccEdge = hasFocus && isPrereq && e.source === this.selectedId && this.successorIdSet.has(e.target);
        const isSelectedAdj = hasFocus && (e.source === this.selectedId || e.target === this.selectedId);
        const isHoveredAdj = this.hoveredId && (e.source === this.hoveredId || e.target === this.hoveredId);
        const isHot = isAncEdge || isSuccEdge || isSelectedAdj || isHoveredAdj;
        if (!isHot && bgStep > 1 && i % bgStep !== 0) continue;

        const a = projMap.get(e.source);
        const b = projMap.get(e.target);
        if (!a || !b) continue;
        // 双方均在屏幕外则跳过
        if (
          (a.sx < -60 && b.sx < -60) ||
          (a.sx > w + 60 && b.sx > w + 60) ||
          (a.sy < -60 && b.sy < -60) ||
          (a.sy > h + 60 && b.sy > h + 60)
        ) {
          continue;
        }

        if (isAncEdge) {
          // 琥珀金先修溯源光轨（从先修指向目标）
          const lg = ctx.createLinearGradient(a.sx, a.sy, b.sx, b.sy);
          lg.addColorStop(0, 'rgba(245, 158, 11, 0.55)');
          lg.addColorStop(0.5, 'rgba(253, 224, 71, 0.95)');
          lg.addColorStop(1, 'rgba(251, 191, 36, 0.95)');
          ctx.strokeStyle = lg;
          ctx.lineWidth = 2.0;
          ctx.setLineDash([]);
          ctx.beginPath();
          ctx.moveTo(a.sx, a.sy);
          ctx.lineTo(b.sx, b.sy);
          ctx.stroke();

          // 顺着先修方向流动的金色光点
          const prog = (tSec * 0.65 + (i % 7) * 0.14) % 1;
          const px = a.sx + (b.sx - a.sx) * prog;
          const py = a.sy + (b.sy - a.sy) * prog;
          ctx.fillStyle = '#fef08a';
          ctx.beginPath();
          ctx.arc(px, py, 2.5, 0, Math.PI * 2);
          ctx.fill();
        } else if (isSuccEdge) {
          // 翡翠青绿后继解锁光轨
          const lg = ctx.createLinearGradient(a.sx, a.sy, b.sx, b.sy);
          lg.addColorStop(0, 'rgba(52, 211, 153, 0.95)');
          lg.addColorStop(0.5, 'rgba(167, 243, 208, 0.95)');
          lg.addColorStop(1, 'rgba(16, 185, 129, 0.6)');
          ctx.strokeStyle = lg;
          ctx.lineWidth = 1.85;
          ctx.setLineDash([]);
          ctx.beginPath();
          ctx.moveTo(a.sx, a.sy);
          ctx.lineTo(b.sx, b.sy);
          ctx.stroke();

          const prog = (tSec * 0.65 + (i % 5) * 0.19) % 1;
          const px = a.sx + (b.sx - a.sx) * prog;
          const py = a.sy + (b.sy - a.sy) * prog;
          ctx.fillStyle = '#a7f3d0';
          ctx.beginPath();
          ctx.arc(px, py, 2.3, 0, Math.PI * 2);
          ctx.fill();
        } else if (isHot) {
          const st = getEdgeStyle(e.relation_type, 0.86, true);
          ctx.strokeStyle = st.color;
          ctx.lineWidth = st.width;
          ctx.setLineDash(st.dash);
          ctx.beginPath();
          ctx.moveTo(a.sx, a.sy);
          ctx.lineTo(b.sx, b.sy);
          ctx.stroke();
        } else {
          const dim = hasFocus ? 0.3 : 1;
          const depthAlpha = clamp(1.2 - (a.depth + b.depth) / 2500, 0.14, 1);
          const baseAlpha = isPrereq ? 0.2 : e.relation_type === 'VERIFIES' ? 0.24 : e.relation_type === 'IS_A' ? 0.2 : e.relation_type === 'LEADS_TO' ? 0.22 : 0.13;
          const st = getEdgeStyle(e.relation_type, baseAlpha * dim * depthAlpha, false);
          ctx.strokeStyle = st.color;
          ctx.lineWidth = st.width;
          ctx.setLineDash(st.dash);
          ctx.beginPath();
          ctx.moveTo(a.sx, a.sy);
          ctx.lineTo(b.sx, b.sy);
          ctx.stroke();
        }
      }
      ctx.setLineDash([]);
      ctx.restore();
    }

    // 6. 学科星河支流名称
    if (this.streams.length > 1) {
      const streamAlpha = clamp((this.distance - 340) / 380, 0.14, 0.62);
      ctx.save();
      ctx.font = '600 12px "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif';
      ctx.textAlign = 'center';
      for (const st of this.streams) {
        const p = this._project(st.x, st.y - 34, st.z, cosY, sinY, cosP, sinP);
        if (!p) continue;
        ctx.fillStyle = `rgba(216, 180, 254, ${(streamAlpha * clamp(p.scale, 0.4, 1)).toFixed(3)})`;
        ctx.fillText(st.label, p.sx, p.sy);
      }
      ctx.restore();
    }

    // 7. 绘制发光知识星团（大规模全量下控制普通星透明度防过曝成白团，实验/技能星叠加轻辨识环）
    ctx.save();
    ctx.globalCompositeOperation = 'lighter';
    const baseDensityAlpha = nodeCount > 4000 ? 0.5 : nodeCount > 1000 ? 0.64 : nodeCount > 400 ? 0.78 : 0.95;
    for (let i = 0; i < projected.length; i += 1) {
      const p = projected[i];
      const isTraceMember = p.isSelected || p.isHovered || p.isAncestor || p.isSuccessor;
      if (isHugeGraph && isTraceMember) continue; // 热点节点留在最后统一叠绘在最上层
      const nt = p.node.nodeType;
      const typeAlphaBoost = nt === 'experiment' || nt === 'skill' ? 1.24 : 1;
      let alpha = clamp(1.2 - p.depth / 1650, 0.3, 1) * (isTraceMember ? 1 : Math.min(0.95, baseDensityAlpha * typeAlphaBoost));
      if (hasFocus && !isTraceMember) {
        alpha *= 0.4;
      }

      const spriteKey = p.isSelected
        ? 'selected'
        : p.isAncestor
          ? 'ancestor'
          : p.isSuccessor
            ? 'successor'
            : p.node.paletteKey;
      const sprite = this.sprites[spriteKey] || this.sprites.junior_high;
      ctx.globalAlpha = alpha;
      const half = p.drawSize * 0.5;
      ctx.drawImage(sprite, p.sx - half, p.sy - half, p.drawSize, p.drawSize);

      if ((nt === 'experiment' || nt === 'skill') && (p.drawSize >= 10 || isTraceMember)) {
        const ringSprite = this.typeRingSprites[nt];
        if (ringSprite) {
          const rs = p.drawSize * 0.72;
          ctx.globalAlpha = Math.min(0.92, alpha * 0.85);
          ctx.drawImage(ringSprite, p.sx - rs * 0.5, p.sy - rs * 0.5, rs, rs);
        }
      }
    }
    if (isHugeGraph && keyProjected.length > 0) {
      for (let i = 0; i < keyProjected.length; i += 1) {
        const p = keyProjected[i];
        const spriteKey = p.isSelected
          ? 'selected'
          : p.isAncestor
            ? 'ancestor'
            : p.isSuccessor
              ? 'successor'
              : p.node.paletteKey;
        const sprite = this.sprites[spriteKey] || this.sprites.junior_high;
        ctx.globalAlpha = 1;
        const half = p.drawSize * 0.5;
        ctx.drawImage(sprite, p.sx - half, p.sy - half, p.drawSize, p.drawSize);
        const nt = p.node.nodeType;
        if (nt === 'experiment' || nt === 'skill') {
          const ringSprite = this.typeRingSprites[nt];
          if (ringSprite) {
            const rs = p.drawSize * 0.72;
            ctx.globalAlpha = 0.92;
            ctx.drawImage(ringSprite, p.sx - rs * 0.5, p.sy - rs * 0.5, rs, rs);
          }
        }
      }
    }
    ctx.restore();

    ctx.save();
    ctx.lineWidth=1.8;
    for (const p of projected) {
      const color=p.node.raw.learningColor;
      if(!color)continue;
      ctx.strokeStyle=color;
      ctx.beginPath();
      ctx.arc(p.sx,p.sy,Math.max(4,p.drawSize*.45),0,Math.PI*2);
      ctx.stroke();
    }
    ctx.restore();

    // 8. 选中星团的天球定位环 + 先修/后继轻星环
    if (this.selectedId) {
      const sp = projMap.get(this.selectedId);
      if (sp) {
        ctx.save();
        ctx.translate(sp.sx, sp.sy);
        const ringR = Math.max(18, sp.drawSize * 0.34);
        ctx.rotate(tSec * 0.6);
        ctx.strokeStyle = 'rgba(253, 224, 71, 0.82)';
        ctx.lineWidth = 1.3;
        ctx.setLineDash([6, 5]);
        ctx.beginPath();
        ctx.arc(0, 0, ringR, 0, Math.PI * 2);
        ctx.stroke();

        ctx.rotate(-tSec * 1.15);
        ctx.strokeStyle = 'rgba(192, 132, 252, 0.6)';
        ctx.lineWidth = 1;
        ctx.setLineDash([3, 7]);
        ctx.beginPath();
        ctx.arc(0, 0, ringR + 6, 0, Math.PI * 2);
        ctx.stroke();
        ctx.restore();
      }
    }

    // 9. LOD 防重叠中文星团标签
    ctx.save();
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    const placedBoxes = [];
    const zoomRatio = clamp((800 - this.distance) / 500, 0, 1);
    const maxLabels = Math.round(22 + zoomRatio * 52);

    const labelCandidates = [];
    for (let i = 0; i < projected.length; i += 1) {
      const p = projected[i];
      if (p.sx < 40 || p.sx > w - 40 || p.sy < 54 || p.sy > h - 36) continue;
      const isKey = p.isSelected || p.isHovered || p.isAncestor || p.isSuccessor;
      if (!isKey && p.scale < 0.7 && p.node.magnitude < 1.35) continue;
      if (!isKey && isHugeGraph && p.node.magnitude < 1.45 && p.node.nodeType === 'concept' && p.scale < 0.85) continue;
      labelCandidates.push(p);
    }
    labelCandidates.sort((a, b) => {
      const pa =
        (a.isSelected ? 1000 : 0) +
        (a.isHovered ? 900 : 0) +
        (a.isAncestor ? 450 : 0) +
        (a.isSuccessor ? 420 : 0) +
        (a.node.nodeType === 'experiment' ? 36 : a.node.nodeType === 'skill' ? 28 : 0) +
        a.node.magnitude * 20 -
        a.depth * 0.08;
      const pb =
        (b.isSelected ? 1000 : 0) +
        (b.isHovered ? 900 : 0) +
        (b.isAncestor ? 450 : 0) +
        (b.isSuccessor ? 420 : 0) +
        (b.node.nodeType === 'experiment' ? 36 : b.node.nodeType === 'skill' ? 28 : 0) +
        b.node.magnitude * 20 -
        b.depth * 0.08;
      return pb - pa;
    });

    let drawnCount = 0;
    for (let i = 0; i < labelCandidates.length && drawnCount < maxLabels; i += 1) {
      const p = labelCandidates[i];
      if (p.sx < 40 || p.sx > w - 40 || p.sy < 54 || p.sy > h - 36) continue;
      const isKey = p.isSelected || p.isHovered || p.isAncestor || p.isSuccessor;
      if (!isKey && p.scale < 0.7 && p.node.magnitude < 1.35) continue;

      const prefix = p.node.nodeType === 'experiment' ? '🧪 ' : p.node.nodeType === 'skill' ? '🛠 ' : '';
      const rawLabel = isKey
        ? p.node.name
        : p.node.name.length > 10
          ? `${p.node.name.slice(0, 10)}…`
          : p.node.name;
      const label = `${prefix}${rawLabel}`;

      const fontSize = isKey ? 12.5 : clamp(Math.round(10 + p.scale * 1.4), 10, 12);
      ctx.font = `${isKey ? '600' : '400'} ${fontSize}px "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif`;
      const tw = ctx.measureText(label).width;
      const ly = p.sy + Math.max(12, p.drawSize * 0.25);
      const box = { x1: p.sx - tw * 0.5 - 5, y1: ly - 2, x2: p.sx + tw * 0.5 + 5, y2: ly + fontSize + 4 };

      if (!p.isSelected && !p.isHovered) {
        let overlap = false;
        for (let j = 0; j < placedBoxes.length; j += 1) {
          const b = placedBoxes[j];
          if (!(box.x2 < b.x1 || box.x1 > b.x2 || box.y2 < b.y1 || box.y1 > b.y2)) {
            overlap = true;
            break;
          }
        }
        if (overlap) continue;
      }

      placedBoxes.push(box);
      drawnCount += 1;

      const textAlpha = isKey ? 0.98 : hasFocus ? 0.34 : clamp(1.15 - p.depth / 1400, 0.42, 0.88);
      ctx.fillStyle = p.isSelected
        ? '#fef08a'
        : p.isAncestor
          ? '#fde68a'
          : p.isSuccessor
            ? '#a7f3d0'
            : p.isHovered
              ? '#ffffff'
              : `rgba(226, 232, 240, ${textAlpha.toFixed(3)})`;
      ctx.shadowColor = 'rgba(2, 6, 23, 0.92)';
      ctx.shadowBlur = 5;
      ctx.fillText(label, p.sx, ly);
    }
    ctx.shadowBlur = 0;
    ctx.restore();

    ctx.restore();
  }

  _loop() {
    if (!this.active) return;
    this._stepPhysics();
    this._render(performance.now());
    this.rafId = requestAnimationFrame(() => this._loop());
  }

  destroy() {
    this.setActive(false);
    window.removeEventListener('resize', this._onResize);
    this.canvas.removeEventListener('contextmenu', this._onContextMenu);
    this.canvas.removeEventListener('pointerdown', this._onPointerDown);
    this.canvas.removeEventListener('pointermove', this._onPointerMove);
    this.canvas.removeEventListener('pointerup', this._onPointerUp);
    this.canvas.removeEventListener('pointercancel', this._onPointerUp);
    this.canvas.removeEventListener('wheel', this._onWheel);
    this.canvas.removeEventListener('dblclick', this._onDblClick);
  }
}
