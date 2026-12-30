import { toSpeechText } from './speech_math.js';
import { renderIntoElement } from './render.js?v=20261221i';

// Memory only. Scope to account, step, level, voice and configuration revision.
const cache = new Map();
const MAX_CACHE = 16 * 1024 * 1024;
let bytes = 0;
function forget(key) {
  bytes -= cache.get(key)?.size || 0;
  cache.delete(key);
}
export function clearSpeechCache(solveId, revision) {
  const prefix = '|' + solveId + '|' + (revision == null ? '' : revision + '|');
  for (const key of cache.keys()) if (!solveId || key.includes(prefix)) forget(key);
}
function remember(key, blob) {
  forget(key);
  if (blob.size > MAX_CACHE) return;
  while (bytes + blob.size > MAX_CACHE || cache.size >= 64) forget(cache.keys().next().value);
  bytes += blob.size;
  cache.set(key, blob);
}

// Only consume complete clauses. Do not split inside TeX, code or decimals.
export function completeSentences(source, final) {
  const parts = [];
  const tokens = /~~~|```|\$\$|\$|\\[()[\]]|[。！？!?；;\n]|[.](?=\s)|[，,]/g;
  let start = 0, close = '', match;
  while ((match = tokens.exec(source))) {
    const token = match[0];
    if (source[match.index - 1] === '\\') continue;
    if (close) {
      if (close === token) close = '';
      continue;
    }
    if (/^(?:~~~|```|\$)/.test(token)) close = token;
    else if (token === '\\(') close = '\\)';
    else if (token === '\\[') close = '\\]';
    else if (token === '\\)' || token === '\\]') continue;
    if (close || (/[，,]/.test(token) && match.index - start < 110)) continue;
    parts.push(source.slice(start, tokens.lastIndex));
    start = tokens.lastIndex;
  }
  if (final && start < source.length) parts.push(source.slice(start));
  return parts;
}

function splitSpoken(text) {
  const parts = [];
  let chars = Array.from(text.trim());
  while (chars.length > 210) {
    let cut = 210;
    while (cut > 120 && !/[，,、：:；;。！？\s]/.test(chars[cut - 1])) cut--;
    parts.push(chars.splice(0, cut).join(''));
  }
  if (chars.length) parts.push(chars.join(''));
  return parts;
}

// Use a DOM range without replacing or wrapping rendered KaTeX nodes.
function markSentence(body, sentence) {
  if (!globalThis.CSS?.highlights || !globalThis.Highlight) return false;
  CSS.highlights.delete('step-speaking');
  const needle = sentence.display;
  if (!needle) return false;
  const walker = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
  const targets = [];
  let text = '', node;
  while ((node = walker.nextNode())) {
    for (let i = 0; i < node.length; i++) {
      if (/\s/.test(node.data[i])) continue;
      targets.push([node, i]);
      text += node.data[i];
    }
  }
  let at = -needle.length;
  for (let i = 0; i <= sentence.occurrence; i++) {
    at = text.indexOf(needle, at + needle.length);
    if (at === -1) return false;
  }
  const range = document.createRange();
  range.setStart(...targets[at]);
  const [last, offset] = targets[at + needle.length - 1];
  range.setEnd(last, offset + 1);
  CSS.highlights.set('step-speaking', new Highlight(range));
  return true;
}

export class StepSpeech {
  constructor({ dialog, body, feedbackId, cacheKey, getHeaders }) {
    this.body = body;
    this.dialog = dialog;
    this.feedbackId = feedbackId;
    this.cacheKey = cacheKey;
    this.getHeaders = getHeaders;
    this.controller = new AbortController();
    this.items = [];
    this.counts = new Map();
    this.index = this.offset = this.elapsed = 0;
    this.playing = this.complete = false;
    this.configure().catch(() => this.close());
  }

  get closed() { return this.controller.signal.aborted; }

  async configure() {
    const resp = await fetch('/api/v2/speech/config', {
      headers: this.getHeaders(), signal: this.controller.signal, cache: 'no-store',
    });
    if (!resp.ok) return this.close();
    const config = await resp.json();
    if (this.closed || !config.enabled) return this.close();
    this.config = config;
    if (!config.cache_enabled) clearSpeechCache();
    const bar = this.bar = document.createElement('div');
    bar.className = 'step-speech';
    bar.setAttribute('role', 'group');
    bar.setAttribute('aria-label', 'AI 语音讲解');
    bar.innerHTML = '<div class="speech-controls">' +
      '<button type="button" class="speech-play">语音讲解</button>' +
      '<span class="speech-status" role="status"></span>' +
      '<button type="button" class="speech-repeat" aria-label="从头重播">重播</button>' +
      '<select class="speech-rate" aria-label="讲解语速"></select></div>' +
      '<progress max="1" value="0" aria-label="讲解进度"></progress>' +
      '<div class="speech-caption" hidden></div>';
    this.dialog.querySelector('.focus-actions').prepend(bar);
    this.button = bar.querySelector('.speech-play');
    this.status = bar.querySelector('.speech-status');
    this.caption = bar.querySelector('.speech-caption');
    this.repeat = bar.querySelector('.speech-repeat');
    this.progress = bar.querySelector('progress');
    this.rate = bar.querySelector('select');
    const speed = Number(config.rate) || 1;
    for (const n of [...new Set([.5, .75, 1, 1.25, 1.5, 1.75, 2, speed])].sort((a,b) => a-b)) {
      this.rate.add(new Option(n + '×', String(n), false, n === speed));
    }
    this.audio = new Audio();
    this.audio.onended = () => {
      if (this.closed || !this.current || !this.audio.ended) return;
      this.elapsed += this.audio.duration || 0;
      this.release();
      this.index++;
      this.advance();
    };
    this.audio.onloadedmetadata=()=>{
      if(this.current && this.seekPart && Number.isFinite(this.audio.duration)){
        this.audio.currentTime=this.audio.duration*this.seekPart;
        this.seekPart=0;
      }
    };
    this.audio.ontimeupdate = () => this.progressUpdate();
    this.audio.onerror = () => {
      if (this.current) {
        forget(this.current.key);
        this.current.blob = null;
        this.release();
        this.fail();
      }
    };
    this.rate.onchange = () => { this.audio.playbackRate = Number(this.rate.value); };
    this.button.onclick = () => {
      if (this.playing) {
        this.playing = false;
        this.audio.pause();
        this.show('继续', '已暂停');
      } else {
        if (this.complete && this.index >= this.items.length) return this.restart();
        this.playing = true;
        this.advance();
      }
    };
    this.repeat.onclick = () => this.restart();
    this.playing = !!config.autoplay && !this.dialog.spBoard?.isSilent();
    this.update(this.latest || '', this.complete);
    if (!this.playing) this.show('语音讲解', '点击播放');
  }

  show(label, message) {
    this.button.textContent = label;
    this.status.textContent = message;
    this.repeat.disabled = !this.items.length;
    this.progressUpdate();
  }
  progressUpdate() {
    const fraction = this.current && this.audio.duration ? this.audio.currentTime / this.audio.duration : 0;
    this.progress.value = (this.index + fraction) / Math.max(1, this.items.length);
  }

  update(source, final) {
    if (this.closed) {this.latest=source;this.complete=final;return;}
    this.latest = source;
    this.complete = final;
    if (!this.config) return;
    try {
      for (const raw of completeSentences(source.slice(this.offset), final)) {
        this.offset += raw.length;
        const speech = toSpeechText(raw);
        if (!speech.trim()) continue;
        const temp = document.createElement('div');
        renderIntoElement(temp, raw);
        const display = temp.textContent.replace(/\s/g, '');
        const occurrence = this.counts.get(display) || 0;
        this.counts.set(display, occurrence + 1);
        for (const text of splitSpoken(speech)) {
          const key = JSON.stringify([this.cacheKey, this.config.version, this.config.voice, text]);
          this.items.push({ display, occurrence, text, key, raw });
        }
      }
      this.repeat.disabled = !this.items.length;
      if (this.current) this.mark();
      else if (this.playing) this.advance();
      if (final && !this.items.length) this.close();
    } catch { this.close(); } // Never propagate speech errors into the text stream.
  }

  mark() {
    this.caption.hidden = markSentence(this.body, this.current);
    this.caption.textContent = this.caption.hidden ? '' : this.current.text;
  }

  async load(item) {
    if (item.blob) return item.blob;
    if (item.loading) return item.loading;
    if (this.config.cache_enabled && cache.has(item.key)) return item.blob = cache.get(item.key);
    item.loading = (async () => {
      const res = await fetch('/api/v2/speech', {
        method: 'POST', signal: this.controller.signal, cache: 'no-store',
        headers: { 'Content-Type': 'application/json', ...this.getHeaders() },
        body: JSON.stringify({ feedback_id: this.feedbackId, text: item.text }),
      });
      if (!res.ok) throw new Error('speech unavailable');
      const blob = await res.blob();
      if (this.closed || !blob.size) throw new Error('empty audio');
      if (this.config.cache_enabled) remember(item.key, blob);
      return item.blob = blob;
    })();
    try { return await item.loading; }
    finally { item.loading = null; }
  }

  async advance() {
    if (this.closed || !this.playing || this.pending) return;
    const item = this.items[this.index];
    if (!item) {
      if (this.complete) {
        this.playing = false;
        this.show('再听一遍', '已播完');
      } else this.show('暂停', '等待讲解');
      return;
    }
    this.pending = true;
    try {
      if (this.current !== item) {
        this.show('暂停', '准备语音');
        const blob = await this.load(item);
        if (this.closed || !this.playing || item !== this.items[this.index]) return;
        this.current = item;
        this.audio.src = URL.createObjectURL(blob);
      }
      this.rate.onchange();
      await this.audio.play();
      if (this.closed || !this.playing || this.current !== item) return;
      this.mark();
      this.show('暂停', '正在讲解');
      this.dialog.dispatchEvent(new CustomEvent('sp-sentence',{detail:{text:item.display,index:this.index,count:this.items.length}}));
      // At most one sentence ahead. A failed prefetch must not interrupt the current one.
      const next = this.items[this.index + 1];
      if (next) this.load(next).catch(() => {});
    } catch (err) {
      if (!this.closed && this.playing && item === this.items[this.index]) {
        this.fail(err?.name === 'NotAllowedError');
      }
    } finally {
      this.pending = false;
      if (this.playing && item !== this.items[this.index]) this.advance();
    }
  }

  fail(blocked = false) {
    this.playing = false;
    this.show(blocked ? '播放' : '重试', blocked ? '点击播放' : '语音暂不可用');
  }

  release() {
    this.current = null;
    globalThis.CSS?.highlights?.delete('step-speaking');
    if (this.caption) this.caption.hidden = true;
    if (this.audio) {
      this.audio.pause();
      const url = this.audio.getAttribute('src');
      this.audio.removeAttribute('src');
      if (url) URL.revokeObjectURL(url);
    }
  }

  pauseForBoard() {
    if(this.closed||!this.audio)return;
    this.playing=false;
    this.audio.pause();
    this.show('继续','已暂停');
  }

  seekForBoard(index,part) {
    if(this.closed||!this.audio||!this.items[index])return;
    this.pauseForBoard();
    this.index=index;
    this.seekPart=Math.max(0,Math.min(0.999,part));
    if(this.current===this.items[index] && Number.isFinite(this.audio.duration)){
      this.audio.currentTime=this.audio.duration*this.seekPart;
      this.seekPart=0;
    }else this.release();
    this.progress.value=(index+part)/this.items.length;
  }

  restart() {
    this.seekPart=0;
    this.index = this.elapsed = 0;
    if (this.current === this.items[0] && this.current) this.audio.currentTime = 0;
    else this.release();
    this.playing = true;
    this.advance();
  }

  close() {
    if (this.closed) return;
    this.controller.abort();
    this.playing = false;
    this.release();
    this.bar?.remove();
    this.items.length = 0;
  }
}
