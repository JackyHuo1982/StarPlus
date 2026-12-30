/**
 * 解题流仍然使用原始 stepId 和完整正文。仅在展示层识别小问路径，
 * 兼容旧版标记【第(2)问①】及任意深度的完整路径【第2.1.1问】。
 */
const CIRCLES = '①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳';
const ROMAN = ['', 'I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X', 'XI', 'XII'];
const CN = '零一二三四五六七八九';

function part(token) {
  if (CIRCLES.includes(token)) return { n: CIRCLES.indexOf(token) + 1, kind: 'circle' };
  const s = token.normalize('NFKC');
  if (/^[1-9]\d{0,2}$/.test(s)) return { n: Number(s), kind: 'number' };
  if (/^[一二三四五六七八九]?十[一二三四五六七八九]?$/.test(s)) {
    const [hi, lo] = s.split('十');
    return { n: (hi ? CN.indexOf(hi) : 1) * 10 + CN.indexOf(lo), kind: 'number' };
  }
  if (s.length === 1 && CN.indexOf(s) > 0) return { n: CN.indexOf(s), kind: 'number' };
  const index = ROMAN.indexOf(s.toUpperCase());
  if (index > 0) return { n: index, kind: 'roman' };
  if (/^[a-z]$/i.test(s)) return { n: s.toLowerCase().charCodeAt(0) - 96, kind: 'letter' };
  return null;
}

// Only consume a contiguous prefix. Numbered expressions inside the explanation
// must never change which question owns a step.
const TOKEN = /^(?:第\s*)?(?:[(（]\s*([^\s()（）]{1,4})\s*[)）]|([①-⑳])|(?:小问|问题|题)?\s*([0-9０-９]{1,3}|[一二三四五六七八九十]{1,3}|[Ⅰ-Ⅻⅰ-ⅻ]|[ivxIVX]{1,4}))\s*(?:小?[问题])?/;

function readHeading(raw) {
  const text = raw.trimStart().replace(/^(?:#{1,5}\s+)?(?:\*\*)?\s*(?:(?:解|证明)\s*[:：]\s*)?/, '');
  const bracket = /^【([^】\n]+)】/.exec(text);
  const head = bracket ? bracket[1].trim() : text;
  const titled = /^(?:第|小问|问题|题)/.test(head);
  const exam = /^(?:题|第[^问【】]*?题)/.test(head);
  // “第一步” “第2个条件” 与 “第3次计算” 是推理正文。
  if (head.startsWith('第') && !/^第[\s0-9０-９一二三四五六七八九十()（）①-⑳Ⅰ-Ⅻⅰ-ⅻivxIVX.．]+小?[问题]/.test(head)) return null;
  const path = [];
  let rest = head;
  while (rest) {
    const sep = path.length ? /^[\s.．·、・—-]*/.exec(rest)[0] : '';
    const match = TOKEN.exec(rest.slice(sep.length));
    if (!match) break;
    // Unadorned numbers are accepted only inside labels or dotted paths.
    if (match[3] && !/^(?:第|小问|问题|题)/.test(match[0]) &&
        !/[问题]/.test(match[0]) && !((bracket || titled) && (/[.．]/.test(sep) || /^[.．]/.test(rest.slice(match[0].length))))) break;
    const token = part(match[1] || match[2] || match[3]);
    if (!token) break;
    path.push(token);
    rest = rest.slice(sep.length + match[0].length);
  }
  if (!path.length || (bracket && rest.trim())) return null;
  let tail = bracket ? text.slice(bracket[0].length) : rest;
  // Legacy variants write the child after the parent's closing bracket.
  if (bracket) {
    while (tail) {
      const child = /^\s*(?:【\s*([①-⑳]|[(（][^()（）\s]{1,4}[)）])\s*】|([①-⑳]|[(（][ivxIVXⅠ-Ⅻⅰ-ⅻ]{1,4}[)）]))/.exec(tail);
      if (!child) break;
      const token = part((child[1] || child[2]).replace(/[()（）]/g, ''));
      if (!token) break;
      path.push(token);
      tail = tail.slice(child[0].length);
    }
  }
  if (!bracket && !titled && /^[=+*/^_<>]/.test(tail)) return null;
  return { path, exam, strong: Boolean(bracket || titled), body: tail.replace(/^\s*(?:\*\*)?\s*[:：、]?\s*/, '') };
}

// For older solutions that only mark a child (e.g. ② or (ii)), replace the
// sibling component of the same style, retaining all ancestors above it.
function resolve(heading, current) {
  const { path } = heading;
  const kind = path[0].kind;
  if (kind === 'number' || heading.exam) return path;
  const depth = current.map(p => p.kind).lastIndexOf(kind);
  const base = depth < 0 ? current : current.slice(0, depth);
  return base.concat(path);
}

function labelFor(path, exam) {
  const root = '第 ' + path[0] + (exam ? ' 题' : ' 问');
  return [root, ...path.slice(1).map((n, i) => i === 0 && CIRCLES[n - 1] ? CIRCLES[n - 1] : '(' + n + ')')].join(' · ');
}

/** A stable numeric key represents the whole route, not a child number. */
export function groupStepsBySubQuestion(steps, stemMd = '') {
  if (!Array.isArray(steps) || !steps.length) return { isMulti: false, groups: [] };
  const stem = String(stemMd || '').replace(/\$\$[\s\S]*?\$\$|\$[^$\n]*\$/g, '');
  const tagged = steps.map(step => {
    const rawText = String(step.text || '');
    return { step, rawText, heading: readHeading(rawText) };
  }).filter(({ step, rawText, heading }) => {
    if (step.frozen !== false) return true;
    // Keep an unfinished prefix out of the preceding group when the user
    // masters its final step before the next SSE packet arrives.
    if (heading) return Boolean(heading.body);
    return Boolean(rawText.trim()) && !/^\s*(?:\*\*)?【[^】\n]*$/.test(rawText);
  });
  if (!tagged.length) return { isMulti: false, groups: [] };
  const strong = tagged.some(t => t.heading?.strong);
  const weak = new Set(tagged.filter(t => t.heading).map(t => t.heading.path.map(v => v.n).join('.')));
  // 不把单问题中的推理序号、命题标号、公式编号当成独立解锁入口。
  const kinds = new Set();
  if (/[①-⑳]/.test(stem)) kinds.add('circle');
  if (/第.{1,6}问/.test(stem)) kinds.add('number');
  for (const m of stem.matchAll(/[(（]\s*([^\s()（）]{1,4})\s*[)）]/g)) {
    const token = part(m[1]);
    if (token) kinds.add(token.kind);
  }
  const isMulti = strong || (weak.size > 1 && (!stem || kinds.size > 0));
  const groups = new Map();
  let current = [];
  let exam = false;
  for (const { step, rawText, heading } of tagged) {
    const marker = isMulti && heading && (heading.strong || !stem || kinds.has(heading.path[0].kind)) ? heading : null;
    if (marker) {
      current = resolve(marker, current);
      if (current.length === marker.path.length) exam = marker.exam;
    }
    const path = current.map(v => v.n);
    const key = path.length ? path.join('.') : isMulti ? 'common' : 'main';
    if (!groups.has(key)) {
      const label = path.length ? labelFor(path, exam) : isMulti ? '公共步骤' : '';
      groups.set(key, { key, path, label, isSubLevel: path.length > 1, items: [] });
    }
    const { items } = groups.get(key);
    const displayText = marker ? (marker.body || (step.frozen ? rawText : '')) : rawText;
    items.push({ step, localIndex: items.length, displayText, rawText });
  }
  return { isMulti, groups: [...groups.values()] };
}
