/**
 * 冻结步骤的四级反馈。主解题流始终保留原步骤节点；只在独立对话框中放大本步和讲解。
 * 理解确认立即交给当前解题页处理，反馈入库与单步讲解永不阻塞主流。
 */
import { streamPostSse } from './sse.js';
import { StepSpeech, clearSpeechCache } from './step_speech.js?v=110';
import { renderIntoElement, quickHash, escapeHtml } from './render.js?v=20261221i';

export const STEP_FEEDBACK_LEVELS = [
  { level: 'completely_lost', label: '完全不理解', title: '深度拆解', needsExplain: true },
  { level: 'slightly_confused', label: '不太理解', title: '关键点拨', needsExplain: true },
  { level: 'understood', label: '基本理解', needsExplain: false },
  { level: 'mastered', label: '完全理解', needsExplain: false },
];

function feedbackButtons() {
  return `<div class="step-feedback-buttons" role="group" aria-label="步骤理解反馈">
    ${STEP_FEEDBACK_LEVELS.map(({ level, label, needsExplain }) =>
      `<button type="button" class="fb-btn" aria-pressed="false" data-level="${level}"
       ${needsExplain ? 'aria-haspopup="dialog"' : ''}>${label}</button>`
    ).join('')}
  </div>`;
}

function highlight(container, level) {
  container.querySelectorAll('.fb-btn').forEach(btn => {
    const pressed = btn.dataset.level === level;
    btn.classList.toggle('active', pressed);
    btn.setAttribute('aria-pressed', String(pressed));
  });
}

export class StepExplainController {
  constructor(opts) {
    this.getAuthHeaders = opts.getAuthHeaders;
    this.getOwnerKey = opts.getOwnerKey;
    this.onToast = opts.onToast || (() => {});
    this.onMastered = opts.onMastered || (() => {});
    this.inflight = new Map();
    this.cache = new Map();
    this.stepState = new Map();
    this.focus = null;
  }

  _stepKey(solveId, revision, stepId) {
    return `${solveId}:${revision}:${stepId}`;
  }

  _cacheKey(solveId, revision, stepId, level, stepBody) {
    return `${this.getOwnerKey()}|${solveId}|${revision}|${stepId}|${level}|${quickHash(stepBody)}`;
  }

  mountFeedbackBar(stepCardEl, meta) {
    const { solveId, revision, stepId, getStepBody } = meta;
    const fb = stepCardEl.querySelector('.step-feedback');
    if (!fb || fb.dataset.bound === '1') return;
    fb.classList.remove('hidden');
    fb.dataset.bound = '1';
    fb.innerHTML = feedbackButtons() + '<span class="step-feedback-badge hidden" aria-live="polite"></span>';
    fb.addEventListener('click', event => {
      const btn = event.target.closest('.fb-btn');
      if (!btn || !stepCardEl.isConnected) return;
      this.handleSelectLevel({
        stepCardEl, solveId, revision, stepId, level: btn.dataset.level, stepBody: getStepBody(), board:meta.getBoardContext?.(),
      });
    });
  }

  _cancel(key) {
    const task = this.inflight.get(key);
    this.inflight.delete(key);
    task?.abortController.abort();
  }

  _closeFocus(restore = true) {
    if (!this.focus) return;
    const { dialog, key, opener, speech } = this.focus;
    dialog.spBoard?.destroy();
    speech?.close();
    this.focus = null;
    this._cancel(key);
    dialog.close();
    dialog.remove();
    if (restore && opener?.isConnected) opener.focus({ preventScroll: true });
  }

  _openFocus(args, key) {
    const { stepCardEl, level } = args;
    if (this.focus?.key === key) return this.focus.dialog;
    this._closeFocus(false);
    const dialog = document.createElement('dialog');
    dialog.className = 'step-focus';
    dialog.setAttribute('aria-labelledby', 'focus-step-title');
    dialog.innerHTML = `
      <header class="focus-header">
        <h2 id="focus-step-title"></h2>
        <button type="button" class="focus-close" aria-label="关闭单步讲解" autofocus>×</button>
      </header>
      <section class="focus-scroll" tabindex="0" aria-label="当前步骤和 AI 讲解">
        <div class="step-explain"></div>
      </section>
      <footer class="focus-actions">${feedbackButtons()}</footer>`;
    const group = stepCardEl.closest('.subq-group')?.querySelector('.subq-badge')?.textContent;
    const index = stepCardEl.querySelector('.step-index-badge')?.textContent || '当前步骤';
    dialog.querySelector('h2').textContent = [group, index].filter(Boolean).join(' · ');
    const original = stepCardEl.querySelector('.step-body');
    // 仅复制已经安全渲染的当前正文和公式，不移动原卡、不复制后续步骤。
    const copy = original.cloneNode(true);
    copy.removeAttribute('id');
    copy.querySelectorAll('[id]').forEach(el => el.removeAttribute('id'));
    dialog.querySelector('.focus-scroll').prepend(copy);
    const close = () => { if (this.focus?.dialog === dialog) this._closeFocus(); };
    dialog.querySelector('.focus-close').addEventListener('click', close);
    dialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
    dialog.addEventListener('close', close);
    dialog.addEventListener('click', event => {
      if (event.target === dialog) {
        const r = dialog.getBoundingClientRect();
        if (event.clientX < r.left || event.clientX > r.right ||
            event.clientY < r.top || event.clientY > r.bottom) close();
      }
      const btn = event.target.closest('.fb-btn');
      if (btn && this.focus?.dialog === dialog) {
        this.handleSelectLevel({ ...args, level: btn.dataset.level });
      }
    });
    const opener = stepCardEl.querySelector(`.fb-btn[data-level="${level}"]`);
    this.focus = { key, dialog, opener };
    document.body.appendChild(dialog);
    dialog.showModal();
    const subject = ({math:'math',physics:'physics',chemistry:'chemistry','数学':'math','物理':'physics','化学':'chemistry'})[args.board?.subject];
    if (typeof subject==='string') {
      const launch=document.createElement('button');
      launch.className='btn btn-sm';
      launch.type='button';
      launch.textContent='动态板书';
      launch.setAttribute('aria-expanded','false');
      launch.style.marginRight='8px';
      copy.after(launch);
      launch.onclick=async()=>{
        if(dialog.spBoard){dialog.spBoard.destroy();return}
        launch.disabled=true;
        try{
          const module=await import('./board.js?v=110b');
          if(dialog.open) await module.openBoard(dialog, launch, {body:args.stepBody,stem:args.board.stem||'',subject});
        }catch{launch.textContent='重新加载板书'}
        finally{launch.disabled=false}
      };
    }
    return dialog;
  }

  async _record(args, signal) {
    const { solveId, revision, stepId, level, stepBody } = args;
    const resp = await fetch('/api/v2/telemetry/step-feedback', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...this.getAuthHeaders() },
      body: JSON.stringify({
        solve_id: solveId, revision, step_id: stepId, level,
        request_id: `fb_${solveId}_${revision}_${stepId}_${level}`,
        step_body_hash: quickHash(stepBody),
      }),
      signal,
    });
    if (!resp.ok) throw new Error('反馈记录失败，请稍后重试。');
    const data = await resp.json();
    if (!data.feedback_id) throw new Error('未收到反馈确认，请重试。');
    return data.feedback_id;
  }

  async handleSelectLevel(args) {
    const { stepCardEl, solveId, revision, stepId, level, stepBody } = args;
    const meta = STEP_FEEDBACK_LEVELS.find(item => item.level === level);
    if (!meta || !stepCardEl.isConnected) return;
    const key = this._stepKey(solveId, revision, stepId);
    if (this.inflight.get(key)?.level === level) return;
    this._cancel(key);
    const badge = stepCardEl.querySelector('.step-feedback-badge');
    stepCardEl.classList.add('has-feedback');
    highlight(stepCardEl, level);

    if (!meta.needsExplain) {
      this._closeFocus();
      badge.className = `step-feedback-badge ${level}`;
      badge.textContent = level === 'mastered' ? '✓ 完全理解' : '点「完全理解」后继续';
      if (level === 'mastered' && this.stepState.get(key) !== 'mastered') {
        this.onMastered({ solveId, revision, stepId });
      }
    } else {
      badge.classList.add('hidden');
    }
    this.stepState.set(key, level);

    const dialog = meta.needsExplain ? this._openFocus(args, key) : null;
    const panel = dialog?.querySelector('.step-explain');
    if (dialog) {
      dialog.spBoard?.reset();
      dialog.spSpeech=null;
      this.focus.speech?.close();
      highlight(dialog, level);
      panel.className = `step-explain level-${level}`;
      panel.innerHTML = `
        <div class="step-explain-head">
          <span>AI 讲解 · ${meta.title}</span>
          <span class="step-explain-status" role="status">正在准备…</span>
        </div>
        <div class="step-explain-body"></div>
        <div class="step-explain-error hidden" role="alert"></div>`;
    }

    const abortController = new AbortController();
    const task = { level, abortController };
    this.inflight.set(key, task);
    const current = () => this.inflight.get(key) === task && !abortController.signal.aborted;
    const status = panel?.querySelector('.step-explain-status');
    const body = panel?.querySelector('.step-explain-body');
    let frame = 0;
    try {
      const feedbackId = await this._record(args, abortController.signal);
      if (!current() || !panel) return;
      const cacheKey = this._cacheKey(solveId, revision, stepId, level, stepBody);
      const speech = dialog.spSpeech = this.focus.speech = new StepSpeech({
        dialog, body, feedbackId, cacheKey, getHeaders: this.getAuthHeaders,
      });
      const cached = this.cache.get(cacheKey);
      if (cached) {
        renderIntoElement(body, cached, { streaming: false });
        speech.update(cached, true);
        status.textContent = '已完成';
        return;
      }
      const requestId = 'ex_' + (globalThis.crypto?.randomUUID?.() ||
        `${Date.now()}_${Math.random().toString(16).slice(2)}`);
      let content = '';
      let done = false;
      let failed = '';
      await streamPostSse({
        url: '/api/v2/solve/step-explain/stream',
        body: {
          solve_id: solveId, revision, step_id: stepId, feedback_id: feedbackId,
          request_id: requestId, level,
        },
        headers: this.getAuthHeaders(),
        signal: abortController.signal,
        maxReconnects: 1,
        isTerminalEvent: event => event === 'explain_done' || event === 'explain_error',
        onEvent: ({ event, data }) => {
          if (!current() || done || failed) return;
          if (data?.explain_request_id && data.explain_request_id !== requestId) return;
          if (event === 'explain_started') {
            status.textContent = '正在讲解…';
          } else if (event === 'explain_chunk') {
            content += typeof data === 'string' ? data : data?.delta || '';
            if (!frame) {
              frame = requestAnimationFrame(() => {
                frame = 0;
                if (current() && !done && !failed) {
                  renderIntoElement(body, content, { streaming: true });
                  speech.update(content, false);
                }
              });
            }
          } else if (event === 'explain_done') {
            if (data?.status && data.status !== 'completed') {
              failed = '本次讲解已中断。';
              return;
            }
            content ||= data?.content_md || '';
            done = !!content.trim();
          } else if (event === 'explain_error') {
            failed = data?.message || '讲解暂时不可用。';
          }
        },
      });
      if (!current()) return;
      if (!done || failed) throw new Error(failed || '未收到完整讲解。');
      renderIntoElement(body, content, { streaming: false });
      speech.update(content, true);
      status.textContent = '已完成';
      this.cache.set(cacheKey, content);
    } catch (err) {
      if (!current()) return;
      if (!panel) {
        this.onToast('反馈暂未保存，可以继续阅读。', 'warning');
        return;
      }
      status.textContent = '未完成';
      this.focus?.speech?.close();
      const error = panel.querySelector('.step-explain-error');
      error.classList.remove('hidden');
      error.innerHTML = `
        <span>${escapeHtml(err.message || '讲解生成失败。')}</span>
        <button type="button" class="btn btn-sm btn-retry-explain">重试本步</button>`;
      error.querySelector('button').addEventListener('click', () => this.handleSelectLevel(args));
    } finally {
      if (frame) cancelAnimationFrame(frame);
      if (current()) this.inflight.delete(key);
    }
  }

  abortAllAndClear(solveId = null, oldRevision = null) {
    clearSpeechCache(solveId, oldRevision);
    const matches = key => !solveId || key.startsWith(
      oldRevision == null ? `${solveId}:` : `${solveId}:${oldRevision}:`
    );
    if (this.focus && matches(this.focus.key)) this._closeFocus(false);
    for (const key of this.inflight.keys()) if (matches(key)) this._cancel(key);
    for (const key of this.stepState.keys()) if (matches(key)) this.stepState.delete(key);
    if (solveId && oldRevision != null) {
      const prefix = `|${solveId}|${oldRevision}|`;
      for (const key of this.cache.keys()) if (key.includes(prefix)) this.cache.delete(key);
    }
  }
}
