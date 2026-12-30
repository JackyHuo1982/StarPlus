// No credentials are kept in browser storage or read back into the form.
export function createSpeechSettings(adminFetch) {
  const $ = suffix => document.getElementById('speech' + suffix);
  const endpoint = '/api/admin/speech';
  const audio = $('Audio');
  let request, audioURL, version, hasKey = false, baseURL = '';
  function message(text = '', error = false) {
    $('Message').textContent = text;
    $('Message').dataset.error = String(error);
  }
  function clearAudio() {
    if (!audioURL) return;
    audio.pause();
    audio.removeAttribute('src');
    audio.load();
    URL.revokeObjectURL(audioURL);
    audioURL = null;
    audio.classList.add('hidden');
  }
  function stop() {
    if (request?.kind === 'preview') {
      request.ctrl.abort();
      request = null;
      busy(false);
      message();
    }
    clearAudio();
  }
  function reset() {
    request?.ctrl.abort();
    request = null;
    clearAudio();
    $('Key').value = '';
    $('Sample').value = $('Sample').defaultValue;
    hasKey = false;
    $('KeyInfo').textContent = '';
    $('Fields').disabled = true;
    $('Reload').disabled = false;
    message();
  }
  function busy(value) {
    $('Fields').disabled = value;
    $('Reload').disabled = value;
  }
  function showOther() {
    $('OtherRow').classList.toggle('hidden', !!$('Voice').value);
  }
  function render(data) {
    if (!data || typeof data.enabled !== 'boolean' || !data.voice || !data.base_url) {
      throw new Error('语音配置不完整，请刷新后重试');
    }
    baseURL = data.base_url;
    version = data.version;
    hasKey = !!data.has_api_key;
    $('Key').value = '';
    $('KeyInfo').textContent = data.key_source === 'qianwen' ? '沿用千问密钥' : hasKey ? '已设置独立密钥' : '尚未配置';
    $('State').textContent = data.enabled ? '已启用' : '未启用';
    $('State').className = 'pill' + (data.enabled ? ' ok' : '');
    $('Enabled').checked = data.enabled;
    $('Autoplay').checked = !!data.autoplay;
    $('Cache').checked = !!data.cache_enabled;
    $('Rate').value = data.rate ?? 1;
    $('Voice').value = data.voice;
    $('Other').value = $('Voice').value ? '' : data.voice;
    if (!$('Voice').value) $('Voice').value = '';
    showOther();
  }
  function values(preview) {
    const key = $('Key').value.trim();
    const data = {
      enabled: $('Enabled').checked, base_url: baseURL, version,
      model: 'qwen-audio-3.1-tts-flash',
      voice: $('Voice').value || $('Other').value.trim(),
      rate: $('Rate').valueAsNumber,
      autoplay: $('Autoplay').checked,
      cache_enabled: $('Cache').checked,
    };
    if (!key && !hasKey && (preview || data.enabled)) {
      $('Key').focus();
      throw new Error('请先填写千问语音密钥');
    }
    if (key) data.api_key = key;
    if (!/^[A-Za-z0-9_.-]{1,128}$/.test(data.voice)) {
      $('Other').focus();
      throw new Error('请填写有效的音色 ID');
    }
    if (!$('Rate').checkValidity()) {
      $('Rate').focus();
      throw new Error('请填写 0.5 到 2 之间的播放速度');
    }
    if (preview) {
      data.text = $('Sample').value.trim();
      if (!data.text || data.text.length > 500) {
        $('Sample').focus();
        throw new Error('请填写 1 至 500 字的试听文本');
      }
    }
    return data;
  }
  async function run(kind) {
    if (request) return;
    const read = kind === 'load', preview = kind === 'preview';
    let data;
    if (!read) {
      try { data = values(preview); } catch (err) { message(err.message, true); return; }
    }
    const ctrl = new AbortController();
    request = { ctrl, kind };
    clearAudio();
    busy(true);
    message(preview ? '正在生成试听…' : read ? '正在读取语音配置…' : '正在保存…');
    const timeout = setTimeout(() => ctrl.abort(), 60000);
    let failedLoad = false;
    try {
      const result = await adminFetch(endpoint + (preview ? '/preview' : ''), {
        signal: ctrl.signal, cache: 'no-store',
        method: preview ? 'POST' : read ? 'GET' : 'PUT',
        body: read ? undefined : JSON.stringify(data),
        asAudio: preview,
      });
      if (request?.ctrl !== ctrl) return;
      if (!preview) {
        render(result);
        message(read ? '' : '语音配置已保存。');
        return;
      }
      audioURL = URL.createObjectURL(result);
      audio.src = audioURL;
      audio.classList.remove('hidden');
      audio.playbackRate = data.rate;
      try {
        await audio.play();
        if (request?.ctrl === ctrl) message('试听已生成，可直接重播。');
      } catch (err) {
        if (err.name !== 'NotAllowedError') throw new Error('此浏览器无法播放返回的音频');
        if (request?.ctrl === ctrl) message('请点击播放器开始试听。');
      }
    } catch (err) {
      if (request?.ctrl !== ctrl) return;
      failedLoad = read;
      if (read) $('State').textContent = '读取失败';
      if (preview) clearAudio();
      const detail = ctrl.signal.aborted ? '请求超时，请重试' : err.message;
      const safe = data?.api_key ? detail.replaceAll(data.api_key, '***') : detail;
      message((read ? '读取失败，' : preview ? '试听失败，' : '保存失败，') + safe, true);
    } finally {
      clearTimeout(timeout);
      if (request?.ctrl === ctrl) {
        request = null;
        busy(false);
        if (failedLoad) $('Fields').disabled = true;
      }
    }
  }
  $('Voice').addEventListener('change', showOther);
  $('Fields').addEventListener('input', event => {
    if (event.target === audio) return;
    if (event.target === $('Rate') && audioURL && $('Rate').checkValidity()) {
      audio.playbackRate = $('Rate').valueAsNumber;
    } else if (!['Autoplay','Enabled','Cache'].some(name => event.target === $(name))) {
      clearAudio();
    }
    message();
  });
  $('Reload').addEventListener('click', () => run('load'));
  $('Preview').addEventListener('click', () => run('preview'));
  $('Save').addEventListener('click', () => run('save'));
  window.addEventListener('pagehide', stop);
  return { load: () => run('load'), reset, stop };
}
