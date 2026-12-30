/**
 * StarPlus 1.0 POST SSE 客户端（原生 ESM）
 * - 使用 fetch() + ReadableStream + TextDecoder UTF-8 增量解码
 * - 严格按 SSE 双换行（空行）切分完整事件，严禁按网络分片直接 JSON.parse
 * - 支持 Last-Event-ID 断线重连、request_id 幂等、忽略旧 revision 与重复/乱序 seq 帧
 */

export class HttpStreamError extends Error {
  constructor(status, message, payload = null) {
    super(message);
    this.name = 'HttpStreamError';
    this.status = status;
    this.payload = payload;
  }
}

/**
 * 解析事件 ID，兼容 "{solve_id}:{revision}:{seq}" 与 "{sid}:{seq}"
 */
export function parseEventId(eventId, fallbackRevision = 1) {
  if (!eventId || typeof eventId !== 'string') return null;
  const parts = eventId.split(':');
  if (parts.length >= 3) {
    const seq = Number(parts[parts.length - 1]);
    const revision = Number(parts[parts.length - 2]);
    const solveId = parts.slice(0, parts.length - 2).join(':');
    if (Number.isFinite(seq) && Number.isFinite(revision)) {
      return { solveId, revision, seq };
    }
  } else if (parts.length === 2) {
    const seq = Number(parts[1]);
    if (Number.isFinite(seq)) {
      return { solveId: parts[0], revision: fallbackRevision, seq };
    }
  }
  return null;
}

/**
 * 解析单个 SSE 事件块（不含末尾双换行）
 */
function parseSseBlock(block) {
  const lines = block.split(/\r?\n/);
  let eventName = 'message';
  let eventId = null;
  let retry = null;
  const dataLines = [];

  for (const line of lines) {
    if (!line || line.startsWith(':')) {
      // 空行或心跳注释帧（如 `: ping`），直接忽略
      continue;
    }
    const colonIdx = line.indexOf(':');
    let field = line;
    let value = '';
    if (colonIdx !== -1) {
      field = line.slice(0, colonIdx);
      value = line.slice(colonIdx + 1);
      if (value.startsWith(' ')) {
        value = value.slice(1);
      }
    }
    if (field === 'event') {
      eventName = value || 'message';
    } else if (field === 'data') {
      dataLines.push(value);
    } else if (field === 'id') {
      eventId = value;
    } else if (field === 'retry') {
      const ms = Number(value);
      if (Number.isFinite(ms)) retry = ms;
    }
  }

  if (dataLines.length === 0) {
    return null;
  }

  const rawData = dataLines.join('\n');
  let data = rawData;
  try {
    data = JSON.parse(rawData);
  } catch {
    // 非 JSON 负载按纯文本透传，不崩溃
  }

  return { event: eventName, id: eventId, retry, data };
}

/**
 * 发起 POST SSE 流式请求，内置断线重连与版本/序号去重保护
 *
 * @param {object} options
 * @param {string} options.url
 * @param {object} options.body 请求体（需包含 request_id 以保障幂等）
 * @param {Record<string, string>} [options.headers]
 * @param {AbortSignal} [options.signal]
 * @param {number} [options.maxReconnects=2]
 * @param {(evt: {event: string, id: string|null, data: any}) => void} options.onEvent
 * @param {(info: {attempt: number, lastEventId: string|null}) => void} [options.onReconnect]
 * @param {(event: string, data: any) => boolean} [options.isTerminalEvent]
 */
export async function streamPostSse(options) {
  const {
    url,
    body,
    headers = {},
    signal,
    maxReconnects = 2,
    onEvent,
    onReconnect,
    isTerminalEvent = (evt) => evt === 'solve_done' || evt === 'explain_done' || evt === 'explain_error',
  } = options;

  let lastEventId = null;
  let maxRevision = 0;
  let lastSeqByRevision = new Map();
  let terminalReached = false;
  let attempt = 0;

  while (!terminalReached) {
    if (signal?.aborted) {
      throw new DOMException('Aborted', 'AbortError');
    }

    const reqHeaders = {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
      ...headers,
    };
    if (lastEventId) {
      reqHeaders['Last-Event-ID'] = lastEventId;
    }

    let response;
    try {
      response = await fetch(url, {
        method: 'POST',
        headers: reqHeaders,
        body: JSON.stringify(body),
        signal,
      });
    } catch (err) {
      if (err?.name === 'AbortError' || signal?.aborted) {
        throw err;
      }
      if (attempt < maxReconnects) {
        attempt += 1;
        onReconnect?.({ attempt, lastEventId });
        await delay(Math.min(1000 * attempt, 3000), signal);
        continue;
      }
      throw err;
    }

    if (!response.ok) {
      let errPayload = null;
      let errText = `请求失败 (HTTP ${response.status})`;
      try {
        const text = await response.text();
        try {
          errPayload = JSON.parse(text);
          errText = errPayload?.detail?.message || errPayload?.detail || errPayload?.message || errText;
        } catch {
          if (text) errText = text.slice(0, 200);
        }
      } catch {
        // ignore read error
      }
      throw new HttpStreamError(response.status, String(errText), errPayload);
    }

    if (!response.body) {
      throw new Error('浏览器不支持 ReadableStream 流式响应');
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder('utf-8');
    let buffer = '';

    try {
      while (true) {
        const { value, done } = await reader.read();
        if (done) {
          buffer += decoder.decode();
          break;
        }
        buffer += decoder.decode(value, { stream: true });

        // 严格按 SSE 双换行切分事件块（兼容 \r\n\r\n 与 \n\n）
        let match;
        const delimiter = /\r?\n\r?\n/;
        while ((match = delimiter.exec(buffer)) !== null) {
          const block = buffer.slice(0, match.index);
          buffer = buffer.slice(match.index + match[0].length);

          const parsed = parseSseBlock(block);
          if (!parsed) continue;

          const accepted = checkSequenceAndDedup(parsed, {
            getMaxRevision: () => maxRevision,
            setMaxRevision: (v) => { maxRevision = v; },
            lastSeqByRevision,
          });
          if (!accepted) continue;

          if (parsed.id) {
            lastEventId = parsed.id;
          }

          onEvent(parsed);

          if (isTerminalEvent(parsed.event, parsed.data)) {
            terminalReached = true;
          }
        }
      }

      // 处理流结束时缓冲中可能残留的完整尾部事件
      if (buffer.trim()) {
        const parsed = parseSseBlock(buffer);
        if (parsed) {
          const accepted = checkSequenceAndDedup(parsed, {
            getMaxRevision: () => maxRevision,
            setMaxRevision: (v) => { maxRevision = v; },
            lastSeqByRevision,
          });
          if (accepted) {
            if (parsed.id) lastEventId = parsed.id;
            onEvent(parsed);
            if (isTerminalEvent(parsed.event, parsed.data)) {
              terminalReached = true;
            }
          }
        }
      }

      // 正常结束但未收到终态事件时：有重连额度则重试，否则抛出异常避免 UI 永久卡死加载态
      if (!terminalReached) {
        if (attempt < maxReconnects) {
          attempt += 1;
          onReconnect?.({ attempt, lastEventId });
          await delay(Math.min(1000 * attempt, 3000), signal);
          continue;
        }
        throw new Error('SSE 流在完成前意外中断，请重试');
      }
    } catch (err) {
      if (err?.name === 'AbortError' || signal?.aborted) {
        throw err;
      }
      if (attempt < maxReconnects) {
        attempt += 1;
        onReconnect?.({ attempt, lastEventId });
        await delay(Math.min(1000 * attempt, 3000), signal);
        continue;
      }
      throw err;
    } finally {
      try {
        reader.releaseLock();
      } catch {
        // ignore
      }
    }
  }
}

/**
 * 校验 revision 与 seq，忽略旧版本或重复/乱序帧
 */
function checkSequenceAndDedup(parsed, state) {
  const payload = parsed.data && typeof parsed.data === 'object' ? parsed.data : null;
  const idMeta = parseEventId(parsed.id, state.getMaxRevision() || 1);

  const revision = Number(
    payload?.new_revision ?? payload?.revision ?? idMeta?.revision ?? 0
  );
  const seq = Number(payload?.seq ?? idMeta?.seq ?? 0);

  if (parsed.event === 'llm_reset') {
    const newRev = Number(payload?.new_revision ?? (state.getMaxRevision() + 1));
    if (newRev > state.getMaxRevision()) {
      state.setMaxRevision(newRev);
    }
    return true;
  }

  if (revision > 0) {
    if (revision < state.getMaxRevision()) {
      // 丢弃旧版本帧
      return false;
    }
    if (revision > state.getMaxRevision()) {
      state.setMaxRevision(revision);
    }
  }

  if (seq > 0) {
    const revKey = revision || state.getMaxRevision() || 0;
    const prevSeq = state.lastSeqByRevision.get(revKey) || 0;
    if (seq <= prevSeq) {
      // 丢弃重复或乱序旧帧
      return false;
    }
    state.lastSeqByRevision.set(revKey, seq);
  }

  return true;
}

function delay(ms, signal) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    function onAbort() {
      clearTimeout(timer);
      reject(new DOMException('Aborted', 'AbortError'));
    }
    signal?.addEventListener('abort', onAbort, { once: true });
  });
}
