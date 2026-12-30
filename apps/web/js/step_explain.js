/**
 * StarPlus 1.0 独立单步四级反馈与子流控制器（原生 ESM）
 * 严格遵循架构方案第 8.1、8.2、9.3 节：
 * - 四级枚举：completely_lost（暖橙深度拆解）、slightly_confused（淡紫关键点拨）、understood（淡绿）、mastered（深绿）
 * - 正反馈（understood / mastered）仅幂等落库，零模型调用
 * - 负反馈先 POST /api/v2/telemetry/step-feedback 拿 feedback_id，再 POST /api/v2/solve/step-explain/stream
 * - 并发管理：多步骤可同时展开；同一步同等级连点去重；同一步切等级自动取消旧子流并按 explain_request_id 丢弃迟到帧
 * - 前端短期缓存：按 owner/solve/revision/step/level/bodyHash 缓存完整正常结束的讲解
 * - llm_reset 时清理旧版子讲解与在途子流；正常 solve_done 绝不打断或覆盖子讲解
 */

import { streamPostSse } from './sse.js';
import { renderIntoElement, quickHash, escapeHtml } from './render.js?v=20261221d';

export const STEP_FEEDBACK_LEVELS = [
  { level: 'completely_lost', label: '完全不理解', title: '深度拆解（≤250字）', needsExplain: true },
  { level: 'slightly_confused', label: '不太理解', title: '关键点拨（≤150字）', needsExplain: true },
  { level: 'understood', label: '理解了', title: '已理解', needsExplain: false },
  { level: 'mastered', label: '非常理解', title: '非常理解', needsExplain: false },
];

function makeUuid() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `sp_${Date.now()}_${Math.random().toString(16).slice(2, 10)}`;
}

export class StepExplainController {
  /**
   * @param {{ getAuthHeaders: () => Record<string, string>, getOwnerKey: () => string, onToast?: (msg: string, type?: string) => void }} opts
   */
  constructor(opts) {
    this.getAuthHeaders = opts.getAuthHeaders;
    this.getOwnerKey = opts.getOwnerKey;
    this.onToast = opts.onToast || (() => {});

    // Map<stepKey, { level, requestId, abortController, promise }>
    this.inflight = new Map();
    // Map<cacheKey, { contentMd, savedAt }>
    this.cache = new Map();
    // Map<stepKey, { level, collapsed, feedbackId, contentMd }>
    this.stepState = new Map();
  }

  _stepKey(solveId, revision, stepId) {
    return `${solveId}:${revision}:${stepId}`;
  }

  _cacheKey(solveId, revision, stepId, level, stepBody) {
    const owner = this.getOwnerKey();
    return `${owner}|${solveId}|${revision}|${stepId}|${level}|${quickHash(stepBody)}`;
  }

  /**
   * 为指定已完成步骤渲染四级反馈按钮栏（挂载在 step-feedback 内）
   */
  mountFeedbackBar(stepCardEl, meta) {
    const { solveId, revision, stepId, getStepBody } = meta;
    const fbWrap = stepCardEl.querySelector('.step-feedback');
    if (!fbWrap) return;

    fbWrap.classList.remove('hidden');
    if (fbWrap.dataset.bound === '1') return;
    fbWrap.dataset.bound = '1';

    fbWrap.innerHTML = `
      <div class="step-feedback-buttons" role="group" aria-label="步骤理解反馈">
        ${STEP_FEEDBACK_LEVELS.map(
          (item) =>
            `<button type="button" class="fb-btn" data-level="${item.level}">${escapeHtml(item.label)}</button>`
        ).join('')}
      </div>
      <span class="step-feedback-badge hidden" aria-live="polite"></span>
    `;

    const buttons = fbWrap.querySelectorAll('.fb-btn');
    buttons.forEach((btn) => {
      btn.addEventListener('click', () => {
        const level = btn.dataset.level;
        this.handleSelectLevel({
          stepCardEl,
          solveId,
          revision,
          stepId,
          level,
          stepBody: getStepBody(),
        });
      });
    });
  }

  /**
   * 处理点击某一级理解反馈
   */
  async handleSelectLevel({ stepCardEl, solveId, revision, stepId, level, stepBody }) {
    const sKey = this._stepKey(solveId, revision, stepId);
    const meta = STEP_FEEDBACK_LEVELS.find((l) => l.level === level);
    if (!meta) return;

    // 1. 同一步 + 同等级在途连点去重
    const running = this.inflight.get(sKey);
    if (running && running.level === level) {
      return;
    }

    // 2. 同一步切换等级：取消旧子流
    if (running) {
      running.abortController.abort();
      this.inflight.delete(sKey);
    }

    // 更新按钮高亮状态
    stepCardEl.classList.add('has-feedback');
    stepCardEl.querySelectorAll('.fb-btn').forEach((b) => {
      b.classList.toggle('active', b.dataset.level === level);
    });

    const badgeEl = stepCardEl.querySelector('.step-feedback-badge');
    const explainEl = stepCardEl.querySelector('.step-explain');

    // 3. 先调用 /api/v2/telemetry/step-feedback 幂等记录自评（固定幂等键，避免重复提交）
    const fbRequestId = `fb_${solveId}_${revision}_${stepId}_${level}`;
    let feedbackId = null;
    try {
      const resp = await fetch('/api/v2/telemetry/step-feedback', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...this.getAuthHeaders(),
        },
        body: JSON.stringify({
          solve_id: solveId,
          revision,
          step_id: stepId,
          level,
          request_id: fbRequestId,
          step_body_hash: quickHash(stepBody),
        }),
      });
      if (!resp.ok) {
        const errTxt = await resp.text().catch(() => '');
        throw new Error(errTxt || `HTTP ${resp.status}`);
      }
      const data = await resp.json();
      feedbackId = data.feedback_id || data.id || `fb_local_${Date.now()}`;
    } catch (err) {
      this.onToast(`反馈记录失败：${err.message || '请稍后重试'}`, 'error');
      return;
    }

    // 4. 正向反馈（understood / mastered）：零模型调用，仅更新自评徽章
    if (!meta.needsExplain) {
      if (badgeEl) {
        badgeEl.className = `step-feedback-badge ${level}`;
        badgeEl.textContent = level === 'mastered' ? '★ 非常理解' : '✓ 已理解';
        badgeEl.classList.remove('hidden');
      }
      if (explainEl) {
        explainEl.classList.add('hidden');
      }
      this.stepState.set(sKey, { level, collapsed: true, feedbackId, contentMd: '' });
      return;
    }

    // 负向反馈：隐藏正向徽章，准备原地展开子流讲解容器
    if (badgeEl) {
      badgeEl.classList.add('hidden');
    }
    if (!explainEl) return;

    const cKey = this._cacheKey(solveId, revision, stepId, level, stepBody);
    const cached = this.cache.get(cKey);
    if (cached && cached.contentMd) {
      this._renderExplainShell(explainEl, {
        level,
        title: meta.title,
        loading: false,
        fromCache: true,
        onToggleCollapse: () => this._toggleCollapse(explainEl),
        onRetry: () => {
          this.cache.delete(cKey);
          this.handleSelectLevel({ stepCardEl, solveId, revision, stepId, level, stepBody });
        },
      });
      const bodyEl = explainEl.querySelector('.step-explain-body');
      renderIntoElement(bodyEl, cached.contentMd, { streaming: false });
      this.stepState.set(sKey, { level, collapsed: false, feedbackId, contentMd: cached.contentMd });
      return;
    }

    // 5. 发起独立单步子 SSE 流
    const explainRequestId = `ex_${makeUuid()}`;
    const abortController = new AbortController();

    this._renderExplainShell(explainEl, {
      level,
      title: meta.title,
      loading: true,
      fromCache: false,
      onToggleCollapse: () => this._toggleCollapse(explainEl),
      onRetry: () => this.handleSelectLevel({ stepCardEl, solveId, revision, stepId, level, stepBody }),
    });

    const bodyEl = explainEl.querySelector('.step-explain-body');
    const statusEl = explainEl.querySelector('.step-explain-status');
    const errorEl = explainEl.querySelector('.step-explain-error');

    let accumulated = '';
    let completedNormally = false;
    let activeExplainId = explainRequestId;
    let rafId = null;
    let pendingRender = false;

    const cancelPendingRender = () => {
      if (rafId != null && typeof cancelAnimationFrame === 'function') {
        cancelAnimationFrame(rafId);
      }
      rafId = null;
      pendingRender = false;
    };

    const scheduleStreamRender = () => {
      if (pendingRender) return;
      pendingRender = true;
      const flush = () => {
        rafId = null;
        pendingRender = false;
        const current = this.inflight.get(sKey);
        if (!current || current.requestId !== explainRequestId) return;
        if (completedNormally || abortController.signal.aborted) return;
        renderIntoElement(bodyEl, accumulated, { streaming: true });
      };
      if (typeof requestAnimationFrame === 'function') {
        rafId = requestAnimationFrame(flush);
      } else {
        queueMicrotask(flush);
      }
    };

    const taskPromise = (async () => {
      try {
        await streamPostSse({
          url: '/api/v2/solve/step-explain/stream',
          body: {
            solve_id: solveId,
            revision,
            step_id: stepId,
            feedback_id: feedbackId,
            request_id: explainRequestId,
            level,
          },
          headers: this.getAuthHeaders(),
          signal: abortController.signal,
          maxReconnects: 1,
          isTerminalEvent: (evt) => evt === 'explain_done' || evt === 'explain_error',
          onEvent: ({ event, data }) => {
            // 若该步骤已切换到新任务，忽略迟到旧帧
            const current = this.inflight.get(sKey);
            if (!current || current.requestId !== explainRequestId) return;

            if (data && typeof data === 'object') {
              if (data.explain_request_id && event === 'explain_started') {
                activeExplainId = data.explain_request_id;
              } else if (data.explain_request_id && data.explain_request_id !== activeExplainId) {
                return;
              }
            }

            if (event === 'explain_started') {
              if (statusEl) {
                statusEl.textContent = data?.from_cache ? '已命中缓存' : '正在拆解...';
              }
            } else if (event === 'explain_chunk') {
              const delta = typeof data === 'string' ? data : (data?.delta ?? '');
              if (delta) {
                accumulated += delta;
                scheduleStreamRender();
              }
            } else if (event === 'explain_done') {
              completedNormally = true;
              cancelPendingRender();
              if (data?.content_md && !accumulated) {
                accumulated = data.content_md;
              }
              renderIntoElement(bodyEl, accumulated || '讲解已完成。', { streaming: false });
              if (statusEl) statusEl.textContent = '已完成';
              if (accumulated) {
                this.cache.set(cKey, { contentMd: accumulated, savedAt: Date.now() });
              }
              this.stepState.set(sKey, { level, collapsed: false, feedbackId, contentMd: accumulated });
            } else if (event === 'explain_error') {
              cancelPendingRender();
              const msg = data?.message || '当前步骤讲解生成失败';
              if (statusEl) statusEl.textContent = '生成失败';
              this._showExplainError(errorEl, msg, () => {
                this.handleSelectLevel({ stepCardEl, solveId, revision, stepId, level, stepBody });
              });
            }
          },
        });

        if (!completedNormally && accumulated) {
          cancelPendingRender();
          renderIntoElement(bodyEl, accumulated, { streaming: false });
          if (statusEl) statusEl.textContent = '已完成';
        }
      } catch (err) {
        cancelPendingRender();
        if (err?.name === 'AbortError' || abortController.signal.aborted) {
          return;
        }
        if (statusEl) statusEl.textContent = '连接异常';
        this._showExplainError(errorEl, err.message || '单步讲解请求失败', () => {
          this.handleSelectLevel({ stepCardEl, solveId, revision, stepId, level, stepBody });
        });
      } finally {
        cancelPendingRender();
        const cur = this.inflight.get(sKey);
        if (cur && cur.requestId === explainRequestId) {
          this.inflight.delete(sKey);
        }
      }
    })();

    this.inflight.set(sKey, {
      level,
      requestId: explainRequestId,
      abortController,
      promise: taskPromise,
    });
  }

  _renderExplainShell(explainEl, { level, title, loading, fromCache, onToggleCollapse }) {
    explainEl.className = `step-explain level-${level}`;
    explainEl.classList.remove('hidden');
    explainEl.innerHTML = `
      <div class="step-explain-head">
        <span>${level === 'completely_lost' ? '🟠 深度拆解' : '🟣 关键点拨'} · ${escapeHtml(title)}</span>
        <div class="step-explain-actions">
          <span class="step-explain-status">${loading ? '正在连接...' : (fromCache ? '已缓存' : '已完成')}</span>
          <button type="button" class="btn btn-ghost btn-sm btn-toggle-explain">收起</button>
        </div>
      </div>
      <div class="step-explain-body">${loading ? '<span style="color:#64748b">正在为你准备本步详解...</span>' : ''}</div>
      <div class="step-explain-error hidden"></div>
    `;
    const toggleBtn = explainEl.querySelector('.btn-toggle-explain');
    toggleBtn?.addEventListener('click', onToggleCollapse);
  }

  _toggleCollapse(explainEl) {
    const bodyEl = explainEl.querySelector('.step-explain-body');
    const toggleBtn = explainEl.querySelector('.btn-toggle-explain');
    if (!bodyEl || !toggleBtn) return;
    const isHidden = bodyEl.classList.toggle('hidden');
    toggleBtn.textContent = isHidden ? '展开' : '收起';
  }

  _showExplainError(errorEl, message, onRetry) {
    if (!errorEl) return;
    errorEl.classList.remove('hidden');
    errorEl.innerHTML = `
      <span>⚠️ ${escapeHtml(message)}</span>
      <button type="button" class="btn btn-sm btn-retry-explain">重试本步</button>
    `;
    errorEl.querySelector('.btn-retry-explain')?.addEventListener('click', onRetry);
  }

  /**
   * 取消并清理全部在途子流与状态（用于改题、切题、llm_reset）
   */
  abortAllAndClear(solveId = null, oldRevision = null) {
    for (const [key, item] of this.inflight.entries()) {
      if (!solveId || key.startsWith(`${solveId}:`)) {
        item.abortController.abort();
        this.inflight.delete(key);
      }
    }
    if (solveId && oldRevision != null) {
      const prefix = `|${solveId}|${oldRevision}|`;
      for (const cKey of this.cache.keys()) {
        if (cKey.includes(prefix)) {
          this.cache.delete(cKey);
        }
      }
    }
  }
}
