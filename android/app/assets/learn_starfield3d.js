/**
 * StarPlus 1.0 · 3D 真实发光考点星云引擎（原生 HTML5 Canvas，零外部依赖）
 *
 * 视觉与交互特性：
 * - 真实恒星光学贴图（炽白星核 + 色温日冕 + 十字/45° 衍射星芒 + 加法混合）
 * - 三层深空背景：星云渐变 + 1600 颗 3D 球壳远景微星 + 呼吸闪烁视差
 * - 3D 球团/星系排布 + 星座光轨连线（选中高亮流光脉冲）
 * - 默认缓慢自转；鼠标右键拖动 3D 上下左右旋转（带惯性阻尼）；左键拖动平移；滚轮无极缩放
 * - 点击星辰触发相机 Fly-To 平滑飞向聚焦 + LOD 防重叠中文标签
 */

// 多层级恒星光学色谱（按学段层级 + 学科色温 + 核心高星等主星分层着色）
const STAR_PALETTES = {
  primary: {
    label: '小学层级',
    core: '#ecfdf5',
    inner: '#a7f3d0',
    mid: '#34d399',
    outer: '#047857',
    hex: '#34d399',
  },
  junior_high: {
    label: '初中层级',
    core: '#f0f9ff',
    inner: '#bae6fd',
    mid: '#38bdf8',
    outer: '#0369a1',
    hex: '#38bdf8',
  },
  high_school: {
    label: '高中层级',
    core: '#f5f3ff',
    inner: '#ddd6fe',
    mid: '#a78bfa',
    outer: '#6d28d9',
    hex: '#a78bfa',
  },
  core_gold: {
    label: '核心高频主星',
    core: '#fffbeb',
    inner: '#fde68a',
    mid: '#fbbf24',
    outer: '#b45309',
    hex: '#fbbf24',
  },
  rose_pink: {
    label: '语文星域',
    core: '#fdf2f8',
    inner: '#fbcfe8',
    mid: '#f472b6',
    outer: '#be185d',
    hex: '#f472b6',
  },
  coral_orange: {
    label: '史地政星域',
    core: '#fff7ed',
    inner: '#fed7aa',
    mid: '#fb923c',
    outer: '#c2410c',
    hex: '#fb923c',
  },
  aqua_teal: {
    label: '理化生星域',
    core: '#f0fdfa',
    inner: '#99f6e4',
    mid: '#2dd4bf',
    outer: '#0f766e',
    hex: '#2dd4bf',
  },
  selected: {
    label: '当前聚焦',
    core: '#ffffff',
    inner: '#fef3c7',
    mid: '#facc15',
    outer: '#d97706',
    hex: '#fde047',
  },
};

function resolveStarPaletteKey(node, magnitude) {
  // 高频核心主星或已点亮考点：呈现炽亮恒星金橙
  if (node.mastery_status === 'weak') return 'coral_orange';
  if (node.mastery_status === 'mastered') return 'primary';
  if (magnitude >= 1.82) return 'core_gold';

  // 非数学学科在“全部学科”下赋予各自星域色温，避免单一色
  const subj = node.subject || 'math';
  if (subj === 'chinese') return 'rose_pink';
  if (subj === 'history' || subj === 'geography' || subj === 'politics') return 'coral_orange';
  if (subj === 'chemistry' || subj === 'biology' || subj === 'science') return 'aqua_teal';

  // 按学段层级着色（小学翡翠绿 / 初中天穹蓝 / 高中星云紫）
  if (node.grade_level === 'primary') return 'primary';
  if (node.grade_level === 'junior_high') return 'junior_high';
  if (node.grade_level === 'high_school') return 'high_school';
  return 'junior_high';
}

const BG_STAR_COLORS = [
  '219, 234, 254', // 蓝白 O/B
  '241, 245, 249', // 纯白 A
  '254, 249, 195', // 暖黄 F/G
  '254, 215, 170', // 淡橙 K
  '199, 210, 254', // 淡靛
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

function createStarSprite(style, size = 128) {
  const c = document.createElement('canvas');
  c.width = size;
  c.height = size;
  const ctx = c.getContext('2d');
  const half = size / 2;

  // 1. 柔和外层星云辉光
  const outerGrad = ctx.createRadialGradient(half, half, 0, half, half, half);
  outerGrad.addColorStop(0.0, 'rgba(255,255,255,0.95)');
  outerGrad.addColorStop(0.09, style.inner);
  outerGrad.addColorStop(0.24, `${style.mid}99`);
  outerGrad.addColorStop(0.52, `${style.outer}2e`);
  outerGrad.addColorStop(1.0, 'rgba(0,0,0,0)');
  ctx.fillStyle = outerGrad;
  ctx.fillRect(0, 0, size, size);

  // 2. 十字主衍射星芒（水平与垂直，锐利光束）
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
  // 3. 45° 次级微弱衍射星芒
  drawSpike(Math.PI / 4, half * 0.46, size * 0.014, 0.55);
  drawSpike(-Math.PI / 4, half * 0.46, size * 0.014, 0.55);
  ctx.restore();

  // 4. 炽白星核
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

export class Starfield3D {
  constructor(container, options = {}) {
    this.container = container;
    this.onSelectNode = options.onSelectNode || (() => {});
    this.onHoverNode = options.onHoverNode || (() => {});
    this.getClusterLabel = options.getClusterLabel || ((subj, grade, count) => `${subj} · ${grade} (${count})`);

    this.canvas = document.createElement('canvas');
    this.canvas.className = 'sf3d-canvas';
    this.ctx = this.canvas.getContext('2d', { alpha: false });
    this.container.innerHTML = '';
    this.container.appendChild(this.canvas);

    // 预生成多层级光学星芒贴图
    this.sprites = {};
    for (const [k, style] of Object.entries(STAR_PALETTES)) {
      this.sprites[k] = createStarSprite(style, 128);
    }

    // 相机与轨道控制状态
    this.width = 1280;
    this.height = 720;
    this.dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    this.fov = 680;

    this.yaw = -0.35;
    this.pitch = 0.22;
    this.distance = 620;
    this.targetDistance = 620;
    this.velYaw = 0;
    this.velPitch = 0;
    this.panX = 0;
    this.panY = 0;
    this.targetPanX = 0;
    this.targetPanY = 0;

    // 默认缓慢自转
    this.autoRotate = true;
    this.autoRotateSpeed = 0.0014;

    // Fly-To 动画目标
    this.flyTarget = null; // { yaw, pitch, distance, panX, panY }

    // 场景数据
    this.nodes = [];
    this.links = [];
    this.clusters = [];
    this.nodeById = new Map();
    this.adjMap = new Map();
    this.selectedId = null;
    this.hoveredId = null;
    this.projectedNodes = [];

    // 远景深空星辰（3D 球壳）
    this.bgStars = this._generateBgStars(1550);
    // 星云云团（3D 方向锚点）
    this.nebulas = [
      { x: -520, y: -220, z: -420, r: 460, color: 'rgba(37, 99, 235, 0.14)' },
      { x: 480, y: 180, z: -360, r: 420, color: 'rgba(124, 58, 237, 0.11)' },
      { x: 80, y: -340, z: 480, r: 390, color: 'rgba(14, 165, 233, 0.10)' },
    ];

    // 指针交互状态
    this.dragMode = null; // 'rotate' | 'pan' | null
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
      const u = hashFloat(`bgs_u_${i}`);
      const v = hashFloat(`bgs_v_${i}`);
      const theta = u * Math.PI * 2;
      const phi = Math.acos(2 * v - 1);
      const radius = 820 + hashFloat(`bgs_r_${i}`) * 720;
      const sinPhi = Math.sin(phi);
      arr.push({
        x: radius * sinPhi * Math.cos(theta),
        y: radius * Math.cos(phi),
        z: radius * sinPhi * Math.sin(theta),
        size: 0.55 + Math.pow(hashFloat(`bgs_s_${i}`), 2.4) * 1.9,
        alpha: 0.2 + hashFloat(`bgs_a_${i}`) * 0.72,
        twinkleSpeed: 0.8 + hashFloat(`bgs_ts_${i}`) * 2.4,
        twinklePhase: hashFloat(`bgs_tp_${i}`) * Math.PI * 2,
        color: BG_STAR_COLORS[Math.floor(hashFloat(`bgs_c_${i}`) * BG_STAR_COLORS.length)],
        hasMiniCross: hashFloat(`bgs_mc_${i}`) > 0.94,
      });
    }
    return arr;
  }

  _bindEvents() {
    this._onResize = () => this.resize();
    window.addEventListener('resize', this._onResize);

    // 仅在星空画布上屏蔽右键菜单，用于右键 3D 旋转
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

      // 非拖拽时做悬停拾取
      const hit = this._hitTest(mx, my);
      const nextHover = hit ? hit.node.id : null;
      if (nextHover !== this.hoveredId) {
        this.hoveredId = nextHover;
        this.canvas.style.cursor = nextHover ? 'pointer' : 'grab';
        this.onHoverNode(hit ? hit.node : null, hit ? { x: hit.sx, y: hit.sy } : null);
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
      this.targetDistance = clamp(this.targetDistance * factor, 175, 1180);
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

  setAutoRotate(enabled) {
    this.autoRotate = Boolean(enabled);
  }

  toggleAutoRotate() {
    this.autoRotate = !this.autoRotate;
    return this.autoRotate;
  }

  resetView() {
    this.flyTarget = {
      yaw: -0.35,
      pitch: 0.22,
      distance: 620,
      panX: 0,
      panY: 0,
    };
  }

  zoomBy(factor) {
    this.flyTarget = null;
    this.targetDistance = clamp(this.targetDistance * factor, 175, 1180);
  }

  setData(data) {
    const rawNodes = (data && data.nodes) || [];
    const rawLinks = (data && data.links) || [];

    this.nodes = [];
    this.links = [];
    this.clusters = [];
    this.nodeById.clear();
    this.adjMap.clear();
    this.selectedId = null;
    this.hoveredId = null;

    if (rawNodes.length === 0) return;

    // 统计度数以决定星等
    const degreeMap = new Map();
    for (const lk of rawLinks) {
      degreeMap.set(lk.source, (degreeMap.get(lk.source) || 0) + 1);
      degreeMap.set(lk.target, (degreeMap.get(lk.target) || 0) + 1);
    }

    // 按 (subject, grade_level) 分组构建三维星区
    const groups = new Map();
    for (const n of rawNodes) {
      const gk = `${n.subject || 'math'}|${n.grade_level || 'general'}`;
      if (!groups.has(gk)) groups.set(gk, []);
      groups.get(gk).push(n);
    }

    const groupKeys = Array.from(groups.keys());
    const groupCount = groupKeys.length;
    const goldenAngle = Math.PI * (3 - Math.sqrt(5));

    groupKeys.forEach((gk, gIdx) => {
      const list = groups.get(gk);
      const [subj, grade] = gk.split('|');

      // 星区质心：单星区居中，多星区分布在 3D 斐波那契球面上（星数越多星域越辽阔）
      let cx = 0;
      let cy = 0;
      let cz = 0;
      const denseScale = rawNodes.length > 600 ? 1.38 : rawNodes.length > 250 ? 1.18 : 1.0;
      const spreadR = groupCount <= 1 ? 0 : Math.min(390, (155 + groupCount * 15) * denseScale);
      if (groupCount > 1) {
        const yNorm = 1 - ((gIdx + 0.5) / groupCount) * 2;
        const ringR = Math.sqrt(Math.max(0, 1 - yNorm * yNorm));
        const theta = goldenAngle * gIdx;
        cx = Math.cos(theta) * ringR * spreadR;
        cy = yNorm * spreadR * 0.72;
        cz = Math.sin(theta) * ringR * spreadR;
      }

      const localR =
        groupCount <= 1
          ? Math.min(340, 265 * denseScale)
          : Math.min(185, (76 + Math.sqrt(list.length) * 11.5) * (denseScale * 0.92));
      this.clusters.push({
        key: gk,
        x: cx,
        y: cy,
        z: cz,
        label: this.getClusterLabel(subj, grade, list.length),
      });

      // 星区内按三维螺旋球团排布考点星辰
      list.forEach((n, idx) => {
        const frac = list.length <= 1 ? 0 : (idx + 0.5) / list.length;
        const r = Math.cbrt(frac) * localR * (0.72 + hashFloat(`sr_${n.code}`) * 0.36);
        const yN = 1 - 2 * hashFloat(`sy_${n.code}`);
        const ring = Math.sqrt(Math.max(0, 1 - yN * yN));
        const ang = idx * goldenAngle + hashFloat(`sa_${n.code}`) * 0.9;
        const x = cx + Math.cos(ang) * ring * r;
        const y = cy + yN * r * 0.78;
        const z = cz + Math.sin(ang) * ring * r;

        const qCount = n.question_count || 0;
        const deg = degreeMap.get(n.id) || 0;
        // 星等（1.0 ~ 2.6）
        const magnitude = clamp(
          0.95 + Math.log2(qCount + 1) * 0.24 + Math.log2(deg + 1) * 0.16,
          0.95,
          2.55
        );

        const starObj = {
          id: n.id,
          code: n.code,
          name: n.name,
          x,
          y,
          z,
          magnitude,
          paletteKey: resolveStarPaletteKey(n, magnitude),
          twinklePhase: hashFloat(`tp_${n.code}`) * Math.PI * 2,
          twinkleSpeed: 1.1 + hashFloat(`ts_${n.code}`) * 1.8,
          raw: n,
        };
        this.nodes.push(starObj);
        this.nodeById.set(n.id, starObj);
        this.adjMap.set(n.id, new Set());
      });
    });

    for (const lk of rawLinks) {
      if (!this.nodeById.has(lk.source) || !this.nodeById.has(lk.target)) continue;
      this.links.push({
        source: lk.source,
        target: lk.target,
        relation_type: lk.relation_type || 'RELATED',
      });
      this.adjMap.get(lk.source).add(lk.target);
      this.adjMap.get(lk.target).add(lk.source);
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

  focusByCode(code, shouldFly = true) {
    if (!code) return false;
    const hit = this.nodes.find((n) => n.code === code);
    if (!hit) return false;
    this.selectNode(hit.id, shouldFly);
    return true;
  }

  _flyToNode(node) {
    // 计算将目标星辰旋转到正前方（z < 0 面向相机）所需的 yaw / pitch
    const lenXZ = Math.hypot(node.x, node.z);
    const targetYaw = lenXZ > 1e-4 ? Math.atan2(-node.x, -node.z) : this.yaw;
    const totalLen = Math.hypot(node.x, node.y, node.z);
    const targetPitch = totalLen > 1e-4 ? clamp(Math.asin(clamp(node.y / totalLen, -0.92, 0.92)), -1.2, 1.2) : 0.15;

    // 选择最短角度路径
    let diffYaw = targetYaw - this.yaw;
    while (diffYaw > Math.PI) diffYaw -= Math.PI * 2;
    while (diffYaw < -Math.PI) diffYaw += Math.PI * 2;

    this.flyTarget = {
      yaw: this.yaw + diffYaw,
      pitch: targetPitch,
      distance: clamp(Math.min(this.targetDistance, 430), 260, 460),
      panX: -40, // 稍微偏左一点，给右侧浮层详情卡留出视觉呼吸感
      panY: 0,
    };
  }

  _project(x, y, z, cosY, sinY, cosP, sinP) {
    // 绕 Y 轴旋转（Yaw）
    const x1 = x * cosY - z * sinY;
    const z1 = x * sinY + z * cosY;
    // 绕 X 轴旋转（Pitch）
    const y2 = y * cosP - z1 * sinP;
    const z2 = y * sinP + z1 * cosP;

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
    // 优先拾取最靠近前景且命中半径内的星辰
    let best = null;
    let bestScore = Infinity;
    for (let i = this.projectedNodes.length - 1; i >= 0; i -= 1) {
      const p = this.projectedNodes[i];
      const hitR = Math.max(14, p.drawSize * 0.34);
      const dist = Math.hypot(mx - p.sx, my - p.sy);
      if (dist <= hitR) {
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
    // 平滑缩放
    this.distance += (this.targetDistance - this.distance) * 0.14;

    if (this.flyTarget) {
      const f = this.flyTarget;
      this.yaw += (f.yaw - this.yaw) * 0.085;
      this.pitch += (f.pitch - this.pitch) * 0.085;
      this.targetDistance += (f.distance - this.targetDistance) * 0.085;
      this.panX += (f.panX - this.panX) * 0.085;
      this.panY += (f.panY - this.panY) * 0.085;
      this.targetPanX = this.panX;
      this.targetPanY = this.panY;

      if (
        Math.abs(f.yaw - this.yaw) < 0.002 &&
        Math.abs(f.pitch - this.pitch) < 0.002 &&
        Math.abs(f.distance - this.targetDistance) < 1.5
      ) {
        this.flyTarget = null;
      }
      return;
    }

    if (!this.dragMode) {
      // 惯性阻尼滑行
      if (Math.abs(this.velYaw) > 0.00005 || Math.abs(this.velPitch) > 0.00005) {
        this.yaw += this.velYaw;
        this.pitch = clamp(this.pitch + this.velPitch, -1.38, 1.38);
        this.velYaw *= 0.93;
        this.velPitch *= 0.93;
      } else if (this.autoRotate) {
        this.yaw += this.autoRotateSpeed;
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

    // 1. 深空宇宙底色
    const bgGrad = ctx.createRadialGradient(w * 0.5, h * 0.45, 40, w * 0.5, h * 0.5, Math.max(w, h) * 0.85);
    bgGrad.addColorStop(0, '#071129');
    bgGrad.addColorStop(0.55, '#030817');
    bgGrad.addColorStop(1, '#01030a');
    ctx.fillStyle = bgGrad;
    ctx.fillRect(0, 0, w, h);

    const cosY = Math.cos(this.yaw);
    const sinY = Math.sin(this.yaw);
    const cosP = Math.cos(this.pitch);
    const sinP = Math.sin(this.pitch);

    // 2. 深空星云（随视角轻微视差移动）
    ctx.save();
    ctx.globalCompositeOperation = 'lighter';
    for (const neb of this.nebulas) {
      const p = this._project(neb.x, neb.y, neb.z, cosY, sinY, cosP, sinP);
      if (!p) continue;
      const rad = neb.r * clamp(p.scale, 0.35, 1.35);
      const ng = ctx.createRadialGradient(p.sx, p.sy, 0, p.sx, p.sy, rad);
      ng.addColorStop(0, neb.color);
      ng.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.fillStyle = ng;
      ctx.beginPath();
      ctx.arc(p.sx, p.sy, rad, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.restore();

    // 3. 远景 3D 深空微星（仅旋转不平移，产生无垠穹顶感）
    const bgCosY = Math.cos(this.yaw * 0.65);
    const bgSinY = Math.sin(this.yaw * 0.65);
    const bgCosP = Math.cos(this.pitch * 0.65);
    const bgSinP = Math.sin(this.pitch * 0.65);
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
      const r = s.size * clamp(sc * 1.4, 0.45, 1.35);
      ctx.fillStyle = `rgba(${s.color}, ${alpha.toFixed(3)})`;
      ctx.beginPath();
      ctx.arc(sx, sy, r, 0, Math.PI * 2);
      ctx.fill();

      // 少数亮背景星带极细微十字星芒
      if (s.hasMiniCross && alpha > 0.5) {
        const arm = r * 4.2;
        ctx.strokeStyle = `rgba(${s.color}, ${(alpha * 0.45).toFixed(3)})`;
        ctx.lineWidth = 0.7;
        ctx.beginPath();
        ctx.moveTo(sx - arm, sy);
        ctx.lineTo(sx + arm, sy);
        ctx.moveTo(sx, sy - arm);
        ctx.lineTo(sx, sy + arm);
        ctx.stroke();
      }
    }

    // 4. 投影所有考点星辰
    const projMap = new Map();
    const projected = [];
    const densitySizeFactor = this.nodes.length > 1000 ? 0.66 : this.nodes.length > 400 ? 0.8 : 1.0;
    for (let i = 0; i < this.nodes.length; i += 1) {
      const node = this.nodes[i];
      const p = this._project(node.x, node.y, node.z, cosY, sinY, cosP, sinP);
      if (!p) continue;
      const twinkle = 0.88 + 0.12 * Math.sin(tSec * node.twinkleSpeed + node.twinklePhase);
      const baseSize = (22 + node.magnitude * 14) * densitySizeFactor * clamp(p.scale, 0.36, 2.35) * twinkle;
      const isSelected = node.id === this.selectedId;
      const isHovered = node.id === this.hoveredId;
      const drawSize = baseSize * (isSelected ? 1.75 : isHovered ? 1.45 : 1);

      const entry = {
        node,
        sx: p.sx,
        sy: p.sy,
        scale: p.scale,
        depth: p.depth,
        drawSize,
        isSelected,
        isHovered,
      };
      projMap.set(node.id, entry);
      projected.push(entry);
    }
    // 从远到近排序（画家算法）
    projected.sort((a, b) => b.depth - a.depth);
    this.projectedNodes = projected;

    const activeFocusId = this.hoveredId || this.selectedId;
    const focusNeighbors = activeFocusId ? this.adjMap.get(activeFocusId) : null;

    // 5. 绘制星座光轨连线（大规模星海下对非高亮背景星轨做轻量步长抽样，保 60fps 流畅）
    if (this.links.length > 0) {
      ctx.save();
      const bgLinkStep = this.links.length > 900 ? Math.ceil(this.links.length / 750) : 1;
      for (let i = 0; i < this.links.length; i += 1) {
        const lk = this.links[i];
        const isHighlight = activeFocusId && (lk.source === activeFocusId || lk.target === activeFocusId);
        if (!isHighlight && bgLinkStep > 1 && i % bgLinkStep !== 0) continue;
        const a = projMap.get(lk.source);
        const b = projMap.get(lk.target);
        if (!a || !b) continue;

        if (isHighlight) {
          const lineGrad = ctx.createLinearGradient(a.sx, a.sy, b.sx, b.sy);
          lineGrad.addColorStop(0, 'rgba(56, 189, 248, 0.82)');
          lineGrad.addColorStop(0.5, 'rgba(186, 230, 253, 0.95)');
          lineGrad.addColorStop(1, 'rgba(56, 189, 248, 0.82)');
          ctx.strokeStyle = lineGrad;
          ctx.lineWidth = 1.65;
          ctx.setLineDash([]);
          ctx.beginPath();
          ctx.moveTo(a.sx, a.sy);
          ctx.lineTo(b.sx, b.sy);
          ctx.stroke();

          // 沿线流动的星光粒子脉冲
          const prog = (tSec * 0.55 + (i % 7) * 0.14) % 1;
          const px = a.sx + (b.sx - a.sx) * prog;
          const py = a.sy + (b.sy - a.sy) * prog;
          ctx.fillStyle = 'rgba(224, 242, 254, 0.95)';
          ctx.beginPath();
          ctx.arc(px, py, 2.2, 0, Math.PI * 2);
          ctx.fill();
        } else {
          const dimFactor = activeFocusId ? 0.35 : 1;
          const depthAlpha = clamp(1.2 - (a.depth + b.depth) / 2400, 0.15, 1);
          const alpha = (lk.relation_type === 'PREREQUISITE' ? 0.2 : 0.11) * dimFactor * depthAlpha;
          ctx.strokeStyle =
            lk.relation_type === 'PREREQUISITE'
              ? `rgba(125, 211, 252, ${alpha.toFixed(3)})`
              : `rgba(148, 163, 184, ${alpha.toFixed(3)})`;
          ctx.lineWidth = 0.9;
          ctx.setLineDash(lk.relation_type === 'PREREQUISITE' ? [] : [3, 4]);
          ctx.beginPath();
          ctx.moveTo(a.sx, a.sy);
          ctx.lineTo(b.sx, b.sy);
          ctx.stroke();
        }
      }
      ctx.setLineDash([]);
      ctx.restore();
    }

    // 6. 星区名称（拉远时柔和显现，拉近时淡出）
    if (this.clusters.length > 1) {
      const clusterAlpha = clamp((this.distance - 340) / 360, 0.12, 0.62);
      ctx.save();
      ctx.font = '600 12px "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif';
      ctx.textAlign = 'center';
      for (const cl of this.clusters) {
        const p = this._project(cl.x, cl.y - 36, cl.z, cosY, sinY, cosP, sinP);
        if (!p) continue;
        ctx.fillStyle = `rgba(186, 230, 253, ${(clusterAlpha * clamp(p.scale, 0.4, 1)).toFixed(3)})`;
        ctx.fillText(cl.label, p.sx, p.sy);
      }
      ctx.restore();
    }

    // 7. 考点星辰本体（加法混合叠加光学星芒贴图）
    ctx.save();
    ctx.globalCompositeOperation = 'lighter';
    for (let i = 0; i < projected.length; i += 1) {
      const p = projected[i];
      if (p.sx < -80 || p.sx > w + 80 || p.sy < -80 || p.sy > h + 80) continue;

      const isNeighbor = focusNeighbors && focusNeighbors.has(p.node.id);
      let alpha = clamp(1.25 - p.depth / 1500, 0.35, 1);
      if (activeFocusId && !p.isSelected && !p.isHovered && !isNeighbor) {
        alpha *= 0.42;
      }

      const spriteKey = p.isSelected ? 'selected' : p.node.paletteKey;
      const sprite = this.sprites[spriteKey] || this.sprites.junior_high;
      ctx.globalAlpha = alpha;
      const half = p.drawSize * 0.5;
      ctx.drawImage(sprite, p.sx - half, p.sy - half, p.drawSize, p.drawSize);
    }
    ctx.restore();

    // 8. 选中星辰的天球旋转定位环
    if (this.selectedId) {
      const sp = projMap.get(this.selectedId);
      if (sp) {
        ctx.save();
        ctx.translate(sp.sx, sp.sy);
        const ringR = Math.max(18, sp.drawSize * 0.34);
        ctx.rotate(tSec * 0.6);
        ctx.strokeStyle = 'rgba(253, 224, 71, 0.78)';
        ctx.lineWidth = 1.25;
        ctx.setLineDash([6, 5]);
        ctx.beginPath();
        ctx.arc(0, 0, ringR, 0, Math.PI * 2);
        ctx.stroke();

        ctx.rotate(-tSec * 1.1);
        ctx.strokeStyle = 'rgba(56, 189, 248, 0.55)';
        ctx.lineWidth = 1;
        ctx.setLineDash([3, 7]);
        ctx.beginPath();
        ctx.arc(0, 0, ringR + 6, 0, Math.PI * 2);
        ctx.stroke();
        ctx.restore();
      }
    }

    // 9. LOD 防重叠中文星名标签（前景与高星等优先）
    ctx.save();
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    const placedBoxes = [];
    const zoomRatio = clamp((760 - this.distance) / 480, 0, 1); // 拉近越大
    const maxLabels = Math.round(22 + zoomRatio * 52);

    // 按优先级排序：选中/悬停 > 邻接星 > 前景高星等
    const labelCandidates = projected
      .slice()
      .sort((a, b) => {
        const pa = (a.isSelected ? 1000 : 0) + (a.isHovered ? 900 : 0) + (focusNeighbors?.has(a.node.id) ? 300 : 0) + a.node.magnitude * 20 - a.depth * 0.08;
        const pb = (b.isSelected ? 1000 : 0) + (b.isHovered ? 900 : 0) + (focusNeighbors?.has(b.node.id) ? 300 : 0) + b.node.magnitude * 20 - b.depth * 0.08;
        return pb - pa;
      });

    let drawnCount = 0;
    for (let i = 0; i < labelCandidates.length && drawnCount < maxLabels; i += 1) {
      const p = labelCandidates[i];
      if (p.sx < 40 || p.sx > w - 40 || p.sy < 54 || p.sy > h - 36) continue;
      const isKey = p.isSelected || p.isHovered || (focusNeighbors && focusNeighbors.has(p.node.id));
      if (!isKey && p.scale < 0.72 && p.node.magnitude < 1.35) continue;

      const label = p.isSelected || p.isHovered
        ? p.node.name
        : p.node.name.length > 10
          ? `${p.node.name.slice(0, 10)}…`
          : p.node.name;

      const fontSize = isKey ? 12.5 : clamp(Math.round(10 + p.scale * 1.4), 10, 12);
      ctx.font = `${isKey ? '600' : '400'} ${fontSize}px "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif`;
      const tw = ctx.measureText(label).width;
      const ly = p.sy + Math.max(12, p.drawSize * 0.25);
      const box = { x1: p.sx - tw * 0.5 - 5, y1: ly - 2, x2: p.sx + tw * 0.5 + 5, y2: ly + fontSize + 4 };

      // 碰撞避让（除非是当前选中或悬停星）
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

      const textAlpha = isKey ? 0.98 : activeFocusId ? 0.34 : clamp(1.15 - p.depth / 1350, 0.42, 0.88);
      ctx.fillStyle = p.isSelected
        ? '#fef08a'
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
