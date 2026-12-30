/**
 * StarPlus 1.0 离屏 2x 高清长图导出器（原生 ESM）
 * 严格遵循第 11.4、13.3 节：
 * - 使用离屏 #posterStage 装配题干、标准考点与选定解答版本
 * - 默认剔除原照、操作按钮、四级反馈标志与个人资料（可由学生主动选择附原题裁剪图）
 * - 强制写入显式 AI 生成标识与元数据属性，标识校验失败则阻止导出
 * - 导出前执行 await document.fonts.ready 等待 KaTeX 字体就绪
 * - 使用 modern-screenshot 导出 2x PNG；若无网络 CDN 失败则安全降级提示
 */

import { renderStemHtml, escapeHtml } from './render.js?v=20261221i';

import { groupStepsBySubQuestion } from './step_tree.js?v=20261224a';

const AI_EXPLICIT_WATERMARK = '本解答由星奕辅导生成，仅供参考学习，请以教材与教师指导为准。';

/**
 * 快速采样检测导出 PNG 是否为纯白空白图（仅在浏览器 Canvas 环境执行，Node 单测直接跳过）
 */
async function isLikelyBlankPng(dataUrl) {
  if (typeof Image !== 'function' || typeof document === 'undefined' || typeof document.createElement !== 'function') {
    return false;
  }
  try {
    const img = await new Promise((resolve, reject) => {
      const el = new Image();
      el.onload = () => resolve(el);
      el.onerror = reject;
      el.src = dataUrl;
    });
    const probeW = Math.min(240, img.naturalWidth || 240);
    const probeH = Math.min(360, img.naturalHeight || 360);
    const cvs = document.createElement('canvas');
    if (!cvs || typeof cvs.getContext !== 'function') return false;
    cvs.width = probeW;
    cvs.height = probeH;
    const ctx = cvs.getContext('2d');
    if (!ctx) return false;
    ctx.drawImage(img, 0, 0, probeW, probeH);
    const data = ctx.getImageData(0, 0, probeW, probeH).data;
    let nonWhite = 0;
    const total = probeW * probeH;
    for (let i = 0; i < data.length; i += 16) {
      if (data[i] < 248 || data[i + 1] < 248 || data[i + 2] < 248) {
        nonWhite++;
      }
    }
    return nonWhite < Math.max(8, Math.floor((total / 4) * 0.002));
  } catch {
    return false;
  }
}

/**
 * 将私有/同源配图 URL 预取并内联为 data URL，避免 modern-screenshot 二次拉取丢失鉴权头导致裂图
 */
async function resolveInlineImageUrl(url, authHeaders = {}) {
  if (!url) return '';
  if (url.startsWith('data:')) return url;
  try {
    const resp = await fetch(url, {
      headers: authHeaders || {},
      credentials: 'same-origin',
    });
    if (!resp.ok) return url;
    const blob = await resp.blob();
    return await new Promise((resolve) => {
      const reader = new FileReader();
      reader.onloadend = () => resolve(typeof reader.result === 'string' ? reader.result : url);
      reader.onerror = () => resolve(url);
      reader.readAsDataURL(blob);
    });
  } catch {
    return url;
  }
}

/**
 * 装配离屏海报并导出 2x PNG
 * @param {{
 *   stageEl: HTMLElement,
 *   stemMd: string,
 *   metaTags: string[],
 *   examPoints: Array<{code?: string, name: string}>,
 *   ideaMd: string,
 *   steps: Array<{stepId: string, text: string}>,
 *   answerMd: string,
 *   pitfalls: string[],
 *   verifyLabel?: string,
 *   includeDiagrams?: boolean,
 *   diagramUrls?: string[],
 *   solveId?: string,
 *   revision?: number,
 * }} payload
 */
export async function exportSolutionPoster(payload) {
  const {
    stageEl,
    stemMd,
    metaTags = [],
    examPoints = [],
    ideaMd = '',
    steps = [],
    answerMd = '',
    pitfalls = [],
    verifyLabel = '',
    includeDiagrams = false,
    diagramUrls = [],
    authHeaders = {},
    solveId = 'solution',
    revision = 1,
  } = payload;

  if (!stageEl) {
    throw new Error('未找到离屏海报容器 #posterStage');
  }

  const resolvedDiagramUrls = includeDiagrams && diagramUrls.length > 0
    ? (await Promise.all(diagramUrls.map((u) => resolveInlineImageUrl(u, authHeaders)))).filter(Boolean)
    : [];

  const timestamp = new Date().toISOString().slice(0, 19).replace('T', ' ');
  const diagramsHtml = includeDiagrams && resolvedDiagramUrls.length > 0
    ? `<div class="poster-section">
         <div class="poster-section-title">原题配图</div>
         <div style="display:flex;gap:10px;flex-wrap:wrap;">
           ${resolvedDiagramUrls.map((u) => `<img src="${escapeHtml(u)}" style="max-width:300px;max-height:200px;border:1px solid #e2e8f0;border-radius:6px;display:block;" alt="原题配图" />`).join('')}
         </div>
       </div>`
    : '';

  const epHtml = examPoints.length > 0
    ? `<div class="poster-section">
         <div class="poster-section-title">关联标准考点</div>
         <div style="display:flex;gap:8px;flex-wrap:wrap;">
           ${examPoints.map((ep) => `<span style="padding:3px 10px;border-radius:999px;background:#eef2ff;color:#3730a3;font-size:12.5px;font-weight:600;">${escapeHtml(ep.name)}</span>`).join('')}
         </div>
       </div>`
    : '';

  const groupedSteps = groupStepsBySubQuestion(steps, stemMd);
  const stepsHtml = steps.length > 0
    ? `<div class="poster-section">
         <div class="poster-section-title">详细步骤</div>
         ${groupedSteps.isMulti
           ? groupedSteps.groups.map((g) => `
               <div style="margin-bottom:14px;${g.isSubLevel ? 'margin-left:14px;border:1px solid #e0e7ff;border-left:4px solid #4f46e5;background:#fafaff;' : 'border:1px solid #dbeafe;border-left:4px solid #2563eb;background:#f8fbff;'}padding:12px 14px;border-radius:10px;">
                 <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:10px;">
                   <span style="display:inline-block;padding:2px 10px;border-radius:999px;background:${g.isSubLevel ? '#4f46e5' : '#2563eb'};color:#fff;font-size:12.5px;font-weight:700;">${escapeHtml(g.label)}</span>
                   <span style="font-size:12px;color:#64748b;">共 ${g.items.length} 步</span>
                 </div>
                 ${g.items.map((item) => `
                   <div class="poster-step">
                     <div style="font-size:12px;font-weight:700;color:#2563eb;margin-bottom:4px;">步骤 ${item.localIndex + 1}</div>
                     <div>${renderStemHtml(item.displayText)}</div>
                   </div>
                 `).join('')}
               </div>
             `).join('')
           : steps.map((s, idx) => `
               <div class="poster-step">
                 <div style="font-size:12px;font-weight:700;color:#2563eb;margin-bottom:4px;">步骤 ${idx + 1}</div>
                 <div>${renderStemHtml(s.text)}</div>
               </div>
             `).join('')}
       </div>`
    : '';

  const pitfallsHtml = pitfalls.length > 0
    ? `<div class="poster-section">
         <div class="poster-section-title">本题避坑点</div>
         <ul style="margin:0;padding-left:18px;">
           ${pitfalls.map((p) => `<li>${renderStemHtml(p)}</li>`).join('')}
         </ul>
       </div>`
    : '';

  stageEl.setAttribute('data-ai-generated', 'true');
  stageEl.setAttribute('data-ai-provider', 'StarPlus-1.0');
  stageEl.setAttribute('data-generated-at', timestamp);

  // 注意：外层 #posterStage 带有 position:fixed; left:-99999px;
  // 若直接对 stageEl 截图，modern-screenshot 会克隆该偏移导致画布内容全部落在视口外变成纯白图。
  // 因此在内部嵌套 position:static 的 .poster-canvas 作为实际截图目标。
  stageEl.innerHTML = `
    <div class="poster-canvas" data-ai-generated="true" data-ai-provider="StarPlus-1.0" data-generated-at="${escapeHtml(timestamp)}" style="position:static;left:auto;top:auto;width:720px;background:#ffffff;color:#172033;padding:32px 36px;box-sizing:border-box;font-family:var(--font-sans,system-ui,-apple-system,sans-serif);line-height:1.7;">
    <div class="poster-header">
      <div>
        <div class="poster-brand">星奕辅导 · 智能解题笔记</div>
        <div style="font-size:12px;color:#64748b;margin-top:2px;">${metaTags.map(escapeHtml).join(' · ') || 'K12 智能辅导'}</div>
      </div>
      <div style="font-size:12px;font-weight:600;color:#2563eb;background:#eff6ff;border:1px solid #bfdbfe;padding:4px 10px;border-radius:999px;white-space:nowrap;flex-shrink:0;">
        AI 辅助生成
      </div>
    </div>

    <div class="poster-section">
      <div class="poster-section-title">题目</div>
      <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;padding:12px 14px;">
        ${renderStemHtml(stemMd || '（无题干）')}
      </div>
    </div>

    ${diagramsHtml}
    ${epHtml}

    ${ideaMd ? `
      <div class="poster-section">
        <div class="poster-section-title">解题思路</div>
        <div>${renderStemHtml(ideaMd)}</div>
      </div>` : ''}

    ${stepsHtml}

    ${answerMd ? `
      <div class="poster-section">
        <div class="poster-section-title">最终答案 ${verifyLabel ? `· ${escapeHtml(verifyLabel)}` : ''}</div>
        <div style="background:#eff6ff;border-left:4px solid #2563eb;padding:10px 14px;border-radius:6px;font-weight:600;">
          ${renderStemHtml(answerMd)}
        </div>
      </div>` : ''}

    ${pitfallsHtml}

    <div class="poster-footer" data-ai-watermark="required">
      <span>${escapeHtml(AI_EXPLICIT_WATERMARK)}</span>
      <span>${escapeHtml(timestamp)} · v${escapeHtml(String(revision))}</span>
    </div>
    </div>
  `;

  const canvasEl = stageEl.querySelector('.poster-canvas') || stageEl;

  // 合规强校验（第 13.3 节）：显式 AI 标识缺失则阻止导出
  const wmEl = canvasEl.querySelector('[data-ai-watermark="required"]');
  if (!wmEl || !wmEl.textContent.includes('AI')) {
    throw new Error('显式 AI 生成标识校验失败，已阻止导出');
  }

  // 等待字体（含 KaTeX 字体）加载完成
  if (document.fonts && document.fonts.ready) {
    try {
      await document.fonts.ready;
    } catch {
      // ignore
    }
  }

  // 等待离屏容器内图片加载完成
  const imgs = Array.from(canvasEl.querySelectorAll('img'));
  await Promise.all(
    imgs.map((img) => {
      if (img.complete) return Promise.resolve();
      return new Promise((resolve) => {
        img.addEventListener('load', resolve, { once: true });
        img.addEventListener('error', resolve, { once: true });
      });
    })
  );

  // 等待浏览器完成离屏布局绘制（兼容 Node.js 单测环境无 requestAnimationFrame）
  if (typeof requestAnimationFrame === 'function') {
    await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  }

  const ms = typeof window !== 'undefined' ? window.modernScreenshot : null;
  if (!ms || typeof ms.domToPng !== 'function') {
    throw new Error('导出组件（modern-screenshot）未加载，请检查网络或使用浏览器打印保存');
  }

  const targetWidth = Math.max(720, Math.ceil(canvasEl.scrollWidth || 720));
  const targetHeight = Math.max(200, Math.ceil(canvasEl.scrollHeight || 400));

  let dataUrl = await ms.domToPng(canvasEl, {
    scale: 2,
    width: targetWidth,
    height: targetHeight,
    backgroundColor: '#ffffff',
  });

  // 浏览器端防白图自检：若首帧疑似纯白（常见于首帧字体/GPU 合成延迟或超大画布），降倍率重拍一次
  if (dataUrl && dataUrl.startsWith('data:image/png') && (await isLikelyBlankPng(dataUrl))) {
    if (typeof requestAnimationFrame === 'function') {
      await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    }
    const retryScale = targetHeight > 3500 ? 1.5 : 2;
    dataUrl = await ms.domToPng(canvasEl, {
      scale: retryScale,
      width: targetWidth,
      height: targetHeight,
      backgroundColor: '#ffffff',
      features: { removeControlCharacter: true },
    });
  }

  if (!dataUrl || !dataUrl.startsWith('data:image/png')) {
    throw new Error('导出 PNG 数据异常');
  }

  const link = document.createElement('a');
  link.href = dataUrl;
  link.download = `StarPlus_${String(solveId).slice(0, 12)}_v${revision}.png`;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  return dataUrl;
}
