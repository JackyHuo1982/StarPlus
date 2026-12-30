(function(){
/**
 * StarPlus 1.0 理科安全渲染器（原生 ESM）
 * 安全底线（第 11.2 / 11.4 / 13.1 节）：
 * 1. 全局禁用原始 HTML（转义后仅允许受控 Markdown 子集，并经 DOMPurify 清洗）
 * 2. 正确的清洗顺序：先保护 KaTeX(trust:false) 与独立严格清洗后的 SVG/代码块为不含下划线的占位符；
 *    再对正文全量 escapeHtml + 受控 Markdown 排版 + DOMPurify 清洗；最后回填占位符，绝不剥离 MathML 标签
 * 3. 前端兜底规范化 normalizeLatexClient：修复 JSON 转义损坏控制字符、统一 \[...\]/\(...\) 与裸环境
 * 4. KaTeX 强制 trust: false、strict: 'ignore'、throwOnError: true + 二次容错重试 + 优雅降级，绝不输出 .katex-error
 * 5. 支持跨行 $...$、货币金额防误判、转义 \$ 还原、流式未闭合公式安全占位保护
 * 6. 实时剥离已闭合及正在流式输出的 <coord_calc> 内部草稿
 * 7. 块级占位符不包裹 <p>，彻底消除 <p><div> 非法嵌套
 * 8. 外部 CDN（KaTeX / DOMPurify）不可用时自动安全降级，绝不崩溃
 */

const ALLOWED_TAGS = [
  'p', 'br', 'strong', 'em', 'u', 'code', 'pre', 'ul', 'ol', 'li', 'blockquote',
  'span', 'div', 'sup', 'sub', 'h4', 'hr',
  'table', 'thead', 'tbody', 'tr', 'th', 'td',
  // KaTeX 完整 MathML 标签集合（保留备查）
  'math', 'semantics', 'mrow', 'mi', 'mo', 'mn', 'msup', 'msub', 'msubsup',
  'mfrac', 'msqrt', 'mroot', 'mtext', 'mspace', 'mtable', 'mtr', 'mtd', 'annotation',
  'mover', 'munder', 'munderover', 'mstyle', 'menclose', 'mpadded', 'mphantom',
  'mmultiscripts', 'mprescripts', 'none',
  // 安全清洗后的 SVG 标签
  'svg', 'g', 'path', 'line', 'circle', 'ellipse', 'rect', 'polygon', 'polyline', 'text', 'tspan', 'defs', 'marker',
];

const KATEX_MACROS = {
  '\\degree': '^\\circ',
  '\\celsius': '^\\circ\\text{C}',
  '\\ohm': '\\Omega',
  '\\angstrom': '\\text{\\AA}',
  '\\overparen': '\\overset{\\frown}{#1}',
  '\\wideparen': '\\overset{\\frown}{#1}',
  '\\arc': '\\overset{\\frown}{#1}',
};

const BARE_LATEX_ENV_RE =
  /\\begin\{(cases|aligned|align\*?|pmatrix|bmatrix|vmatrix|matrix|array|equation\*?)\}([\s\S]*?)\\end\{\1\}/g;

const STRONG_LATEX_CMD_RE =
  /\\(?:frac|dfrac|tfrac|sqrt|ce|binom|vec|overline|widehat|left|right|sum|int|lim|prod|pm|mp|times|div|le|ge|leq|geq|ne|neq|approx|infty|pi|theta|alpha|beta|gamma|Delta|sin|cos|tan|log|ln)\b/;

const INLINE_BARE_CMD_RE = /\\(frac|dfrac|tfrac|binom|sqrt|ce)(?![A-Za-z])/g;

function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

/**
 * 实时剥离 <coord_calc>...</coord_calc> 及未闭合的尾部 <coord_calc...
 */
function stripCoordCalc(rawText) {
  if (!rawText) return '';
  let text = String(rawText);
  text = text.replace(/<coord_calc\b[^>]*>[\s\S]*?<\/coord_calc>/gi, '');
  text = text.replace(/<coord_calc\b[^>]*>[\s\S]*$/gi, '');
  return text;
}

/**
 * 判断两个 $ 之间是否更像货币金额区间（如 "$5 元，乙有 $10"），避免误判为行内公式
 */
function isLikelyCurrencySpan(inner, nextCharAfterClose) {
  const trimmed = inner.trim();
  if (!trimmed) return true;
  // 以数字开头且紧跟中文/常见货币单位
  if (/^\d[\d,.]*\s*(?:元|美元|美金|块|角|分|万|亿|港元|港币|英镑|欧元|USD|CNY|RMB)/i.test(trimmed)) {
    return true;
  }
  // 闭合 $ 紧跟数字（如 "甲有 $5，乙有 $10" 中第二个 $ 实为下个金额开头）
  if (nextCharAfterClose && /\d/.test(nextCharAfterClose) && /^\d/.test(trimmed)) {
    return true;
  }
  // 以数字开头且包含中文字符，同时不含反斜杠命令与常见数学运算符
  if (/^\d/.test(trimmed) && /[\u4e00-\u9fff]/.test(trimmed) && !/[\\=+\-*/^_<>]/.test(trimmed)) {
    return true;
  }
  return false;
}

/**
 * 在非代码区域内，对裸露的 LaTeX 环境（如 \begin{cases}...\end{cases}）自动包裹为 $$...$$
 * 已处于 $$...$$ 或 $...$ 内部的环境绝不重复包裹
 */
function wrapBareLatexEnvironments(segment) {
  if (!segment || !segment.includes('\\begin{')) return segment;
  let result = '';
  let i = 0;
  const len = segment.length;
  let plainStart = 0;

  const flushPlain = (endIdx) => {
    if (endIdx <= plainStart) return;
    const chunk = segment.slice(plainStart, endIdx);
    result += chunk.replace(BARE_LATEX_ENV_RE, (full) => `\n$$${full}$$\n`);
  };

  while (i < len) {
    const ch = segment[i];
    if (ch === '\\' && i + 1 < len) {
      i += 2;
      continue;
    }
    if (ch === '$') {
      if (segment[i + 1] === '$') {
        // 寻找闭合 $$
        let close = -1;
        for (let j = i + 2; j < len - 1; j += 1) {
          if (segment[j] === '\\') { j += 1; continue; }
          if (segment[j] === '$' && segment[j + 1] === '$') {
            close = j + 2;
            break;
          }
        }
        if (close !== -1) {
          flushPlain(i);
          result += segment.slice(i, close);
          i = close;
          plainStart = i;
          continue;
        }
      } else {
        // 寻找闭合 $（不含空行）
        let close = -1;
        for (let j = i + 1; j < len; j += 1) {
          if (segment[j] === '\\') { j += 1; continue; }
          if (segment[j] === '\n' && segment[j + 1] === '\n') break;
          if (segment[j] === '$' && segment[j + 1] !== '$') {
            const candidate = segment.slice(i + 1, j);
            if (!isLikelyCurrencySpan(candidate, segment[j + 1] || '')) {
              close = j + 1;
            }
            break;
          }
        }
        if (close !== -1) {
          flushPlain(i);
          result += segment.slice(i, close);
          i = close;
          plainStart = i;
          continue;
        }
      }
    }
    i += 1;
  }
  flushPlain(len);
  return result;
}

/**
 * 在非代码块文本中，将数学公式外部的双重转义字面量 \n / \r\n 还原为真实换行符
 * （严格跳过 $...$ 与 $$...$$ 数学块内部，且要求 \n 后非英文字母、前非反斜杠，绝不误伤 \neq/\nabla/\nu 等）
 */
function unescapeLiteralNewlinesOutsideMath(segment) {
  if (!segment || (!segment.includes('\\n') && !segment.includes('\\r\\n'))) {
    return segment;
  }
  let result = '';
  let i = 0;
  const len = segment.length;
  let plainStart = 0;

  const flushPlain = (endIdx) => {
    if (endIdx <= plainStart) return;
    const chunk = segment.slice(plainStart, endIdx);
    result += chunk.replace(/(^|[^\\])\\(?:r\\n|n)(?![A-Za-z])/g, '$1\n');
  };

  while (i < len) {
    const ch = segment[i];
    if (ch === '\\' && i + 1 < len) {
      i += 2;
      continue;
    }
    if (ch === '$') {
      if (segment[i + 1] === '$') {
        let close = -1;
        for (let j = i + 2; j < len - 1; j += 1) {
          if (segment[j] === '\\') { j += 1; continue; }
          if (segment[j] === '$' && segment[j + 1] === '$') {
            close = j + 2;
            break;
          }
        }
        if (close !== -1) {
          flushPlain(i);
          result += segment.slice(i, close);
          i = close;
          plainStart = i;
          continue;
        }
      } else {
        let close = -1;
        for (let j = i + 1; j < len; j += 1) {
          if (segment[j] === '\\') { j += 1; continue; }
          if (segment[j] === '\n' && segment[j + 1] === '\n') break;
          if (segment[j] === '$' && segment[j + 1] !== '$') {
            const candidate = segment.slice(i + 1, j);
            if (!isLikelyCurrencySpan(candidate, segment[j + 1] || '')) {
              close = j + 1;
            }
            break;
          }
        }
        if (close !== -1) {
          flushPlain(i);
          result += segment.slice(i, close);
          i = close;
          plainStart = i;
          continue;
        }
      }
    }
    i += 1;
  }
  flushPlain(len);
  return result;
}

function consumeBalancedGroup(str, pos, openCh, closeCh) {
  let i = pos;
  const len = str.length;
  while (i < len && (str[i] === ' ' || str[i] === '\t')) i += 1;
  if (i >= len || str[i] !== openCh) return -1;
  let depth = 0;
  while (i < len) {
    const ch = str[i];
    if (ch === '\\' && i + 1 < len) {
      i += 2;
      continue;
    }
    if (ch === openCh) {
      depth += 1;
    } else if (ch === closeCh) {
      depth -= 1;
      if (depth === 0) return i + 1;
    }
    i += 1;
  }
  return -1;
}

function wrapBareLatexCommandsInPlain(chunk) {
  if (!chunk || !chunk.includes('\\')) {
    return chunk;
  }
  // 情况 A：整段无换行、无汉字且包含强 LaTeX 命令（例如填空题最终答案 "\frac{3}{4}" 或 "-\frac{\sqrt{3}}{2}"）
  if (!chunk.includes('\n') && !chunk.includes('$') && !/[\u4e00-\u9fff]/.test(chunk)) {
    const m = chunk.match(/^(\s*)(.*?)([。；，]?\s*)$/);
    if (m && m[2] && STRONG_LATEX_CMD_RE.test(m[2])) {
      return `${m[1]}$${m[2]}$${m[3]}`;
    }
  }
  // 情况 B：混合正文中的裸带花括号 LaTeX 命令（\frac{a}{b}、\sqrt[n]{x}、\ce{H2O}）
  // Replace only standalone operators outside math and braced commands.
  const symbols={approx:'≈',neq:'≠',ne:'≠',leq:'≤',le:'≤',geq:'≥',ge:'≥',pm:'±',mp:'∓',cdot:'·',times:'×',div:'÷',angle:'∠',triangle:'△',perp:'⊥',parallel:'∥',circ:'°',infty:'∞',pi:'π',alpha:'α',beta:'β',gamma:'γ',theta:'θ',Delta:'Δ',Rightarrow:'⇒',rightarrow:'→',therefore:'∴',because:'∵'};
  const plain=s=>s.replace(/\\([A-Za-z]+)(?![A-Za-z])/g,(all,k)=>Object.hasOwn(symbols,k)?symbols[k]:all);
  let out = '';
  let pos = 0;
  const len = chunk.length;
  while (pos < len) {
    INLINE_BARE_CMD_RE.lastIndex = pos;
    const m = INLINE_BARE_CMD_RE.exec(chunk);
    if (!m) {
      out += plain(chunk.slice(pos));
      break;
    }
    const cmd = m[1];
    let end = m.index + m[0].length;
    if (cmd === 'frac' || cmd === 'dfrac' || cmd === 'tfrac' || cmd === 'binom') {
      const a1 = consumeBalancedGroup(chunk, end, '{', '}');
      end = a1 !== -1 ? consumeBalancedGroup(chunk, a1, '{', '}') : -1;
    } else if (cmd === 'sqrt') {
      const opt = consumeBalancedGroup(chunk, end, '[', ']');
      end = consumeBalancedGroup(chunk, opt !== -1 ? opt : end, '{', '}');
    } else if (cmd === 'ce') {
      end = consumeBalancedGroup(chunk, end, '{', '}');
    } else {
      end = -1;
    }

    if (end !== -1) {
      out += plain(chunk.slice(pos, m.index));
      out += `$${chunk.slice(m.index, end)}$`;
      pos = end;
    } else {
      out += chunk.slice(pos, m.index + m[0].length);
      pos = m.index + m[0].length;
    }
  }
  return out;
}

/**
 * 在非代码区域内，对不在 $...$ / $$...$$ 内的裸露 LaTeX 命令（如 \frac{3}{4}）自动补包 $...$
 */
function wrapBareLatexCommands(segment) {
  if (!segment || !segment.includes('\\') || !STRONG_LATEX_CMD_RE.test(segment)) {
    return segment;
  }
  let result = '';
  let i = 0;
  const len = segment.length;
  let plainStart = 0;

  const flushPlain = (endIdx) => {
    if (endIdx <= plainStart) return;
    result += wrapBareLatexCommandsInPlain(segment.slice(plainStart, endIdx));
  };

  while (i < len) {
    const ch = segment[i];
    if (ch === '\\' && i + 1 < len) {
      i += 2;
      continue;
    }
    if (ch === '$') {
      if (segment[i + 1] === '$') {
        let close = -1;
        for (let j = i + 2; j < len - 1; j += 1) {
          if (segment[j] === '\\') { j += 1; continue; }
          if (segment[j] === '$' && segment[j + 1] === '$') {
            close = j + 2;
            break;
          }
        }
        if (close !== -1) {
          flushPlain(i);
          result += segment.slice(i, close);
          i = close;
          plainStart = i;
          continue;
        }
      } else {
        let close = -1;
        for (let j = i + 1; j < len; j += 1) {
          if (segment[j] === '\\') { j += 1; continue; }
          if (segment[j] === '\n' && segment[j + 1] === '\n') break;
          if (segment[j] === '$' && segment[j + 1] !== '$') {
            const candidate = segment.slice(i + 1, j);
            if (!isLikelyCurrencySpan(candidate, segment[j + 1] || '')) {
              close = j + 1;
            }
            break;
          }
        }
        if (close !== -1) {
          flushPlain(i);
          result += segment.slice(i, close);
          i = close;
          plainStart = i;
          continue;
        }
      }
    }
    i += 1;
  }
  flushPlain(len);
  return result;
}

/**
 * 前端兜底规范化 LaTeX（修复 JSON 转义损坏控制字符、字面量 \n、统一 \[...\]/\(...\) 及裸环境/裸命令）
 * @param {string} rawText
 * @param {{ streaming?: boolean }} [opts]
 */
function normalizeLatexClient(rawText, opts = {}) {
  const { streaming = false } = opts;
  if (!rawText) return '';
  let text = String(rawText);

  // 1. 修复 JSON 转义损坏的控制字符（\f -> \frac, \b -> \begin/\beta/\bar, \t -> \text/\times/..., \r -> \right/\rho）
  text = text
    .replace(/\x0c(?=(?:rac|orall)\b)/g, '\\f')
    .replace(/\x08(?=(?:egin|eta|ar|inom|oldsymbol|oxed|ig|ullet)\b)/g, '\\b')
    .replace(/\t(?=(?:ext|imes|riangle|heta|o|an|au|herefore)\b)/g, '\\t')
    .replace(/\r(?=(?:ight|ho|angle|ceil|floor)\b)/g, '\\r');

  // 2. 跳过围栏代码块与行内代码，仅对正文统一 \[...\]、\(...\) 与裸露环境
  const codeHolders = [];
  const protectCode = (m) => {
    const idx = codeHolders.length;
    codeHolders.push(m);
    return `ZXQCODEPH${idx}ZXQ`;
  };

  text = text.replace(/```[\s\S]*?```/g, protectCode);
  if (streaming) {
    text = text.replace(/```[\s\S]*$/g, protectCode);
  }
  text = text.replace(/`[^`\n]+`/g, protectCode);

  // 统一已闭合的 \[...\] 为 $$...$$
  text = text.replace(/\\\[([\s\S]+?)\\\]/g, (_, inner) => `$$${inner}$$`);

  // 统一已闭合的 \(...\) 为 $...$（若含空行则升级为 $$...$$ 避免被拆断）
  text = text.replace(/\\\(([\s\S]+?)\\\)/g, (_, inner) => {
    if (/\r?\n\s*\r?\n/.test(inner)) {
      return `$$${inner}$$`;
    }
    return `$${inner}$`;
  });

  // 还原普通正文中的双重转义字面量 \n / \r\n（数学块与代码块内保持原样）
  text = unescapeLiteralNewlinesOutsideMath(text);

  // 非流式模式下，对裸露的 \begin{cases|aligned|...}...\end{...} 与裸 LaTeX 命令（如 \frac{3}{4}）自动包裹定界符
  if (!streaming) {
    text = wrapBareLatexEnvironments(text);
    text = wrapBareLatexCommands(text);
  }

  // 还原代码片段
  text = text.replace(/ZXQCODEPH(\d+)ZXQ/g, (_, idxStr) => codeHolders[Number(idxStr)] ?? '');
  return text;
}

/**
 * KaTeX 首次报错后的容错清洗（去多余转义、替换中文全角符号、补齐常见宏/定界符）
 */
function repairKatexTex(tex) {
  let s = String(tex || '').trim();
  // 替换常见中文全角符号与 Unicode 数学符号
  const replacements = [
    [/（/g, '('],
    [/）/g, ')'],
    [/，/g, ','],
    [/；/g, ';'],
    [/：/g, ':'],
    [/＋/g, '+'],
    [/－/g, '-'],
    [/＝/g, '='],
    [/＜/g, '<'],
    [/＞/g, '>'],
    [/×/g, '\\times '],
    [/÷/g, '\\div '],
    [/≤/g, '\\le '],
    [/≥/g, '\\ge '],
    [/≠/g, '\\ne '],
    [/≈/g, '\\approx '],
    [/±/g, '\\pm '],
    [/∞/g, '\\infty '],
    [/℃/g, '^\\circ\\text{C}'],
    [/°/g, '^\\circ '],
    [/Ω/g, '\\Omega '],
  ];
  for (const [re, rep] of replacements) {
    s = s.replace(re, rep);
  }

  // 修复常见双重反斜杠命令（如 \\frac -> \frac），不影响换行符 \\ 后接空格/换行
  s = s.replace(
    /\\\\(frac|dfrac|tfrac|sqrt|times|div|pm|mp|le|ge|ne|approx|cdot|text|mathrm|mathbf|ce|begin|end|left|right|alpha|beta|gamma|delta|theta|lambda|mu|pi|sigma|omega|sin|cos|tan|log|ln|sum|int|lim|infty|circ)\b/g,
    '\\$1'
  );

  // 补齐未闭合的 \left 定界符
  const leftCount = (s.match(/\\left\b/g) || []).length;
  const rightCount = (s.match(/\\right\b/g) || []).length;
  if (leftCount > rightCount) {
    s += ' \\right.'.repeat(leftCount - rightCount);
  }

  return s.trim();
}

/**
 * 使用 KaTeX 安全渲染（trust: false, strict: 'ignore', throwOnError: true），
 * 首次抛错执行容错清洗再试一次，仍失败则安全降级为可读 .math-fallback 纯文本，绝不显示 .katex-error
 */
function renderKatexSafe(tex, displayMode) {
  const cleaned = String(tex || '').trim();
  if (!cleaned) return '';

  const katexLib = typeof window !== 'undefined' ? window.katex : null;
  if (katexLib && typeof katexLib.renderToString === 'function') {
    const katexOpts = {
      displayMode,
      trust: false,
      throwOnError: true,
      strict: 'ignore',
      maxSize: 500,
      maxExpand: 1000,
      macros: KATEX_MACROS,
    };
    try {
      return katexLib.renderToString(cleaned, katexOpts);
    } catch {
      // 首次渲染失败：容错清洗后再试一次
      const repaired = repairKatexTex(cleaned);
      if (repaired && repaired !== cleaned) {
        try {
          return katexLib.renderToString(repaired, katexOpts);
        } catch {
          // 继续走安全降级
        }
      }
    }
  }

  if (displayMode) {
    return `<div class="math-fallback math-block-fallback">${escapeHtml(cleaned)}</div>`;
  }
  return `<span class="math-fallback">${escapeHtml(cleaned)}</span>`;
}

/**
 * 独立严格清洗 SVG 字符串（DOMPurify 启用 svg profile 并禁用危险标签/属性；无 CDN 时安全降级）
 */
function sanitizeSvg(svgCode) {
  const raw = String(svgCode || '').trim();
  if (!raw) return '';
  const purify = typeof window !== 'undefined' ? window.DOMPurify : null;
  if (purify && typeof purify.sanitize === 'function') {
    const clean = purify.sanitize(raw, {
      USE_PROFILES: { svg: true, svgFilters: false },
      FORBID_TAGS: ['script', 'foreignObject', 'iframe', 'object', 'embed', 'image', 'use'],
      FORBID_ATTR: ['onload', 'onerror', 'onclick', 'onmouseover', 'onfocus', 'href', 'xlink:href'],
    });
    return `<div class="safe-svg-wrap">${clean}</div>`;
  }
  // 无 DOMPurify CDN 时不注入原始 SVG，安全降级为提示文本
  return `<div class="stream-placeholder">辅助图预览（离线安全模式）</div>`;
}

/**
 * 仅对受控 Markdown 正文 HTML 执行 DOMPurify 清洗（在 KaTeX / SVG 占位符回填之前调用）
 */
function sanitizeMarkdownHtml(html) {
  const purify = typeof window !== 'undefined' ? window.DOMPurify : null;
  if (purify && typeof purify.sanitize === 'function') {
    return purify.sanitize(html, {
      ALLOWED_TAGS,
      ALLOWED_ATTR: ['class', 'colspan', 'rowspan'],
      ALLOW_DATA_ATTR: false,
      FORBID_TAGS: ['script', 'style', 'iframe', 'object', 'embed', 'form', 'input', 'link', 'meta'],
      FORBID_ATTR: ['onerror', 'onload', 'onclick', 'onmouseover', 'onfocus'],
    });
  }
  // 兜底：移除潜在脚本与事件属性
  return html
    .replace(/<script\b[\s\S]*?<\/script>/gi, '')
    .replace(/\son[a-z]+\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)/gi, '');
}

/**
 * 提取已闭合行内 $...$ 公式（支持跨行但不含空行 \n\n，且防货币金额误判）
 */
function extractInlineDollarMath(text, onMatch) {
  let out = '';
  let i = 0;
  const len = text.length;

  while (i < len) {
    const ch = text[i];
    // 跳过转义字符（如 \$）
    if (ch === '\\' && i + 1 < len) {
      out += ch + text[i + 1];
      i += 2;
      continue;
    }
    if (ch === '$' && text[i + 1] !== '$') {
      let closeIdx = -1;
      for (let j = i + 1; j < len; j += 1) {
        if (text[j] === '\\' && j + 1 < len) {
          j += 1;
          continue;
        }
        // 不允许跨空行
        if (text[j] === '\n') {
          let k = j + 1;
          while (k < len && (text[k] === ' ' || text[k] === '\t' || text[k] === '\r')) k += 1;
          if (text[k] === '\n') break;
        }
        if (text[j] === '$' && text[j + 1] !== '$') {
          closeIdx = j;
          break;
        }
      }

      if (closeIdx !== -1) {
        const inner = text.slice(i + 1, closeIdx);
        const nextChar = text[closeIdx + 1] || '';
        if (inner.trim() && !isLikelyCurrencySpan(inner, nextChar)) {
          out += onMatch(inner);
          i = closeIdx + 1;
          continue;
        }
      }
    }
    out += ch;
    i += 1;
  }
  return out;
}

/**
 * 保护流式模式下尾部未闭合的公式（$$... / \[... / \(... / $...），避免被 Markdown 破坏或闪烁
 */
function protectStreamingTailMath(text, pushPlaceholder) {
  // 按最明确分隔符优先匹配尾部未闭合公式
  const tailPatterns = [
    /(?<!\\)\$\$[\s\S]*$/,
    /\\\[[\s\S]*$/,
    /\\\([\s\S]*$/,
  ];
  for (const re of tailPatterns) {
    const m = re.exec(text);
    if (m) {
      const prefix = text.slice(0, m.index);
      const tail = m[0];
      return prefix + pushPlaceholder(`<span class="math-streaming">${escapeHtml(tail)}</span>`, false);
    }
  }

  // 检查尾部是否存在未闭合的单 $（不含空行，且非纯货币金额如 "$10"）
  for (let i = text.length - 1; i >= 0; i -= 1) {
    if (text[i] === '\n') {
      let k = i - 1;
      while (k >= 0 && (text[k] === ' ' || text[k] === '\t' || text[k] === '\r')) k -= 1;
      if (k >= 0 && text[k] === '\n') break;
    }
    if (text[i] === '$' && (i === 0 || text[i - 1] !== '\\') && text[i - 1] !== '$' && text[i + 1] !== '$') {
      const tail = text.slice(i);
      const afterDollar = tail.slice(1).trim();
      // 若像纯货币金额（如 "$5 元"）则不作为流式公式拦截
      if (/^\d[\d,.]*\s*(?:元|美元|美金|块|港元|港币|英镑|欧元)/.test(afterDollar)) {
        break;
      }
      const prefix = text.slice(0, i);
      return prefix + pushPlaceholder(`<span class="math-streaming">${escapeHtml(tail)}</span>`, false);
    }
  }

  return text;
}

/**
 * 受控行内 Markdown 格式化（要求星号/加号内侧非空格，绝不误伤 2 * 3 * 4 与 a++）
 */
function formatInlineMarkdown(line) {
  let s = line;
  // 受控下划线 ++...++（用于语文/英语阅读理解画线句与画线词，兼容转义后的纯 <u>...</u>）
  s = s.replace(/\+\+([^\s+](?:[^+\n]*?[^\s+])?)\+\+/g, '<u class="md-underline">$1</u>');
  s = s.replace(/&lt;u&gt;([^<\n]+?)&lt;\/u&gt;/gi, '<u class="md-underline">$1</u>');
  // 加粗 **...**
  s = s.replace(/\*\*([^\s*](?:[^*\n]*?[^\s*])?)\*\*/g, '<strong>$1</strong>');
  // 斜体 *...*（内侧严禁空白）
  s = s.replace(/(?<!\*)\*([^\s*](?:[^*\n]*?[^\s*])?)\*(?!\*)/g, '<em>$1</em>');
  return s;
}

/**
 * 解析 Markdown 管道表格行
 */
function splitTableCells(line) {
  let trimmed = line.trim();
  if (trimmed.startsWith('|')) trimmed = trimmed.slice(1);
  if (trimmed.endsWith('|')) trimmed = trimmed.slice(0, -1);
  return trimmed.split('|').map((c) => formatInlineMarkdown(c.trim()));
}

function isTableSeparatorLine(line) {
  const trimmed = line.trim();
  if (!trimmed.includes('|') || !trimmed.includes('-')) return false;
  return /^\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?$/.test(trimmed);
}

/**
 * 将理科 Markdown + LaTeX 文本安全渲染为 HTML
 * @param {string} rawText
 * @param {{ streaming?: boolean }} [opts]
 */
function renderStemHtml(rawText, opts = {}) {
  const { streaming = false } = opts;
  if (!rawText) return '';

  let text = stripCoordCalc(rawText);
  text = normalizeLatexClient(text, { streaming });

  // 每次渲染使用随机令牌前缀，避免与题干/输出正文中的字面量碰撞
  const phToken = `SPPH_${Math.random().toString(36).slice(2, 10)}_`;
  const phExactRe = new RegExp(`^${phToken}(\\d+)_$`);
  const phGlobalRe = new RegExp(`${phToken}(\\d+)_`, 'g');
  const placeholders = [];
  const pushPlaceholder = (html, block = false) => {
    const idx = placeholders.length;
    placeholders.push({ html, block });
    return `${phToken}${idx}_`;
  };

  // 1. 处理已闭合的特殊围栏代码块（svg / smiles / plot / 普通代码）
  text = text.replace(/```(svg|smiles|plot|[a-zA-Z0-9_-]*)\r?\n([\s\S]*?)```/g, (_, lang, code) => {
    const l = (lang || '').toLowerCase();
    if (l === 'svg') {
      return `\n${pushPlaceholder(sanitizeSvg(code), true)}\n`;
    }
    if (l === 'smiles') {
      return `\n${pushPlaceholder(
        `<div class="stream-placeholder">化学结构式 (SMILES): <code>${escapeHtml(code.trim())}</code></div>`,
        true
      )}\n`;
    }
    if (l === 'plot') {
      return `\n${pushPlaceholder(
        `<div class="stream-placeholder">函数图像数据已就绪（1.0 安全文本视图）</div>`,
        true
      )}\n`;
    }
    return `\n${pushPlaceholder(`<pre><code>${escapeHtml(code)}</code></pre>`, true)}\n`;
  });

  // 2. 处理流式未闭合的围栏代码块（展示骨架占位，避免闪烁）
  if (streaming) {
    text = text.replace(/```(svg|smiles|plot|[a-zA-Z0-9_-]*)[\s\S]*$/g, (_, lang) => {
      const label = lang ? `${lang.toUpperCase()} 内容生成中...` : '内容生成中...';
      return `\n${pushPlaceholder(`<div class="stream-placeholder">${escapeHtml(label)}</div>`, true)}\n`;
    });
  }

  // 3. 保护行间公式 $$...$$ 与残留 \[...\]
  text = text.replace(/(?<!\\)\$\$([\s\S]+?)(?<!\\)\$\$/g, (_, tex) => {
    return `\n${pushPlaceholder(renderKatexSafe(tex, true), true)}\n`;
  });
  text = text.replace(/\\\[([\s\S]+?)\\\]/g, (_, tex) => {
    return `\n${pushPlaceholder(renderKatexSafe(tex, true), true)}\n`;
  });

  // 4. 保护行内公式 \(...\) 与 $...$（支持跨行但不含空行，且防货币金额误判）
  text = text.replace(/\\\(([\s\S]+?)\\\)/g, (_, tex) => pushPlaceholder(renderKatexSafe(tex, false), false));
  text = extractInlineDollarMath(text, (tex) => pushPlaceholder(renderKatexSafe(tex, false), false));

  // 5. 流式模式下保护尾部未闭合公式
  if (streaming) {
    text = protectStreamingTailMath(text, pushPlaceholder);
  }

  // 6. 保护行内代码 `...`
  text = text.replace(/`([^`\n]+)`/g, (_, code) => pushPlaceholder(`<code>${escapeHtml(code)}</code>`, false));

  // 7. 非公式区转义的 \$ 保护并在最终还原为 $
  text = text.replace(/\\\$/g, () => pushPlaceholder('$', false));

  // 8. 全局禁用原始 HTML：对剩余正文全量转义
  text = escapeHtml(text);

  // 9. 受控 Markdown 块级与行内排版（块级占位符绝不包裹 <p>）
  const lines = text.split(/\r?\n/);
  const out = [];
  let inUl = false;
  let inOl = false;
  let quoteBuf = [];

  const closeLists = () => {
    if (inUl) { out.push('</ul>'); inUl = false; }
    if (inOl) { out.push('</ol>'); inOl = false; }
  };

  const flushQuote = () => {
    if (!quoteBuf.length) return;
    out.push(`<blockquote>${quoteBuf.join('<br />')}</blockquote>`);
    quoteBuf = [];
  };

  const isPureBlockPlaceholderLine = (trimmed) => {
    const tokens = trimmed.split(/\s+/);
    if (!tokens.length) return false;
    return tokens.every((tok) => {
      const m = phExactRe.exec(tok);
      return Boolean(m && placeholders[Number(m[1])]?.block);
    });
  };

  for (let idx = 0; idx < lines.length; idx += 1) {
    const line = lines[idx];
    const trimmed = line.trim();

    if (!trimmed) {
      closeLists();
      flushQuote();
      continue;
    }

    // 整行仅为块级占位符（行间公式 / SVG / 代码块）：直接输出，消除 <p><div> 非法嵌套
    if (isPureBlockPlaceholderLine(trimmed)) {
      closeLists();
      flushQuote();
      out.push(trimmed);
      continue;
    }

    // 引用块 >（经 escapeHtml 后为 &gt;）
    const quoteMatch = /^&gt;\s?(.*)$/.exec(trimmed);
    if (quoteMatch) {
      closeLists();
      quoteBuf.push(formatInlineMarkdown(quoteMatch[1]));
      continue;
    }
    flushQuote();

    // 水平分割线 --- / *** / ___
    if (/^(?:---+|\*\*\*+|___+)$/.test(trimmed)) {
      closeLists();
      out.push('<hr class="md-hr" />');
      continue;
    }

    // 标题 # ~ ####（统一转为安全可控的 <h4 class="md-heading">）
    const headingMatch = /^#{1,4}\s+(.+)$/.exec(trimmed);
    if (headingMatch) {
      closeLists();
      out.push(`<h4 class="md-heading">${formatInlineMarkdown(headingMatch[1].trim())}</h4>`);
      continue;
    }

    // 简单管道表格 | a | b |
    if (trimmed.includes('|') && idx + 1 < lines.length && isTableSeparatorLine(lines[idx + 1])) {
      closeLists();
      const headerCells = splitTableCells(trimmed);
      idx += 2; // 跳过表头和分隔行
      const bodyRows = [];
      while (idx < lines.length) {
        const rowTrimmed = lines[idx].trim();
        if (!rowTrimmed || !rowTrimmed.includes('|') || isPureBlockPlaceholderLine(rowTrimmed)) {
          idx -= 1;
          break;
        }
        bodyRows.push(splitTableCells(rowTrimmed));
        idx += 1;
      }
      const thead = `<thead><tr>${headerCells.map((c) => `<th>${c}</th>`).join('')}</tr></thead>`;
      const tbody = bodyRows.length
        ? `<tbody>${bodyRows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join('')}</tr>`).join('')}</tbody>`
        : '';
      out.push(`<div class="md-table-wrap"><table class="md-table">${thead}${tbody}</table></div>`);
      continue;
    }

    // 无序列表 / 有序列表
    const ulMatch = /^[-*]\s+(.+)$/.exec(trimmed);
    const olMatch = null; // Preserve the original item number, including non-sequential exam labels.
    if (ulMatch) {
      if (inOl) { out.push('</ol>'); inOl = false; }
      if (!inUl) { out.push('<ul>'); inUl = true; }
      out.push(`<li>${formatInlineMarkdown(ulMatch[1])}</li>`);
    } else if (olMatch) {
      if (inUl) { out.push('</ul>'); inUl = false; }
      if (!inOl) { out.push('<ol>'); inOl = true; }
      out.push(`<li>${formatInlineMarkdown(olMatch[1])}</li>`);
    } else {
      closeLists();
      out.push(`<p>${formatInlineMarkdown(line)}</p>`);
    }
  }
  closeLists();
  flushQuote();

  // 10. 先用 DOMPurify 仅清洗受控 Markdown 正文 HTML（占位符为纯文本，安全通过）
  const safeMarkdownHtml = sanitizeMarkdownHtml(out.join(''));

  // 11. 最后回填 trust: false 的 KaTeX 输出与独立严格清洗后的 SVG / 代码块 / 流式占位
  return safeMarkdownHtml.replace(phGlobalRe, (_, idxStr) => placeholders[Number(idxStr)]?.html ?? '');
}

/**
 * 将文本安全渲染进目标 DOM 节点（仅更新当前目标节点，不影响兄弟节点）
 */
function renderIntoElement(el, rawText, opts = {}) {
  if (!el) return;
  el.innerHTML = renderStemHtml(rawText, opts);
}

/**
 * 简单稳定哈希（用于步骤正文前端缓存键）
 */
function quickHash(text) {
  let h = 2166136261;
  const str = String(text || '');
  for (let i = 0; i < str.length; i += 1) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return (h >>> 0).toString(16);
}

const SUBQ_NUM_MAP = {
  '一': '1', '二': '2', '三': '3', '四': '4', '五': '5',
  '六': '6', '七': '7', '八': '8', '九': '9', '十': '10',
  '①': '1', '②': '2', '③': '3', '④': '4', '⑤': '5',
  '⑥': '6', '⑦': '7', '⑧': '8', '⑨': '9', '⑩': '10',
  'Ⅰ': '1', 'Ⅱ': '2', 'Ⅲ': '3', 'Ⅳ': '4', 'Ⅴ': '5',
  'I': '1', 'II': '2', 'III': '3', 'IV': '4', 'V': '5',
  'ⅰ': '1', 'ⅱ': '2', 'ⅲ': '3', 'ⅳ': '4', 'ⅴ': '5',
  'i': '1', 'ii': '2', 'iii': '3', 'iv': '4', 'v': '5',
};

const CIRCLED_NUM_LIST = ['', '①', '②', '③', '④', '⑤', '⑥', '⑦', '⑧', '⑨', '⑩'];

function normalizeSubQuestionToken(rawToken) {
  const token = String(rawToken || '').trim();
  if (!token) return '';
  if (/^\d+$/.test(token)) return token;
  if (SUBQ_NUM_MAP[token]) return SUBQ_NUM_MAP[token];
  return token;
}

function formatSubChildBadge(subNum) {
  const n = Number(subNum);
  if (Number.isInteger(n) && n >= 1 && n < CIRCLED_NUM_LIST.length) {
    return CIRCLED_NUM_LIST[n];
  }
  return `(${subNum})`;
}

/**
 * 解析单条步骤开头的小问归属标记（支持单级【第(1)问】/(1)/① 与两级嵌套【第(2)问①】/(2)①/(2)(i)）
 * @param {string} rawText
 * @returns {{
 *   key: string,
 *   parentNum: string,
 *   subNum: string,
 *   style: '' | 'primary' | 'circled' | 'roman',
 *   label: string,
 *   body: string,
 *   explicit: boolean,
 *   strong: boolean,
 *   isSubLevel: boolean,
 * }}
 */
function parseStepSubQuestion(rawText) {
  const text = String(rawText || '');
  const trimmed = text.trimStart();
  const empty = {
    key: '',
    parentNum: '',
    subNum: '',
    style: '',
    label: '',
    body: text,
    explicit: false,
    strong: false,
    isSubLevel: false,
  };
  if (!trimmed) return empty;

  const P = '([1-9]\\d?|[一二三四五六七八九十ⅠⅡⅢⅣⅤ]|I{1,3}|IV|V)';
  const S = '([①②③④⑤⑥⑦⑧⑨⑩]|[(（]\\s*(?:[1-9]\\d?|[iⅰ]{1,3}|iv|v|ⅱ|ⅲ|ⅳ|ⅴ)\\s*[)）]|第\\s*[1-9]\\d?\\s*小问)';

  // 1. 显式两级嵌套强标记：【第(2)问①】、【第(2)问-①】、【(2)①】、【第(2)问(i)】、【(2)(ii)】
  const nestedBracketRe = new RegExp(
    `^(?:\\*\\*)?\\s*【\\s*(?:第\\s*[(（]?\\s*${P}\\s*[)）]?\\s*小?问|[(（]\\s*${P}\\s*[)）])\\s*[\\-—·・、\\s]*${S}\\s*】\\s*(?:\\*\\*)?\\s*[:：\\-—、]?\\s*`,
    'i'
  );
  let m = nestedBracketRe.exec(trimmed);
  if (m) {
    const parentNum = normalizeSubQuestionToken(m[1] || m[2]);
    const rawSub = (m[3] || '').replace(/^[(（]|第|小问|[)）]$/g, '').trim();
    const subNum = normalizeSubQuestionToken(rawSub);
    const rest = trimmed.slice(m[0].length).trimStart();
    return {
      key: `subq_${parentNum}_${subNum}`,
      parentNum,
      subNum,
      style: 'primary',
      label: `第 (${parentNum}) 问 · ${formatSubChildBadge(subNum)}`,
      body: rest || trimmed,
      explicit: true,
      strong: true,
      isSubLevel: true,
    };
  }

  // 2. 常见两级嵌套写法：第(2)问①： / (2)① / （2）② / (2)(i)
  const nestedPlainRe = new RegExp(
    `^(?:\\*\\*)?\\s*(?:(?:解|证明)\\s*[:：]?\\s*)?(?:第\\s*[(（]?\\s*${P}\\s*[)）]?\\s*小?问|[(（]\\s*${P}\\s*[)）])\\s*[\\-—·・\\s]*([①②③④⑤⑥⑦⑧⑨⑩]|[(（]\\s*(?:[iⅰ]{1,3}|iv|v|ⅱ|ⅲ|ⅳ|ⅴ)\\s*[)）])\\s*(?:\\*\\*)?\\s*(?:[:：\\-—、]\\s*|\\s+|(?=[\\u4e00-\\u9fff$]))`,
    'i'
  );
  m = nestedPlainRe.exec(trimmed);
  if (m) {
    const parentNum = normalizeSubQuestionToken(m[1] || m[2]);
    const rawSub = (m[3] || '').replace(/^[(（]|[)）]$/g, '').trim();
    const subNum = normalizeSubQuestionToken(rawSub);
    const rest = trimmed.slice(m[0].length).trimStart();
    return {
      key: `subq_${parentNum}_${subNum}`,
      parentNum,
      subNum,
      style: 'primary',
      label: `第 (${parentNum}) 问 · ${formatSubChildBadge(subNum)}`,
      body: rest || trimmed,
      explicit: true,
      strong: true,
      isSubLevel: true,
    };
  }

  // 2.5. 阅读理解/综合题大题号标记：【第12题】、【第12小题】、【题12】、第12题：
  const numberedQuestionRe = /^(?:\*\*)?\s*(?:【\s*(?:第\s*([1-9]\d{0,2})\s*小?题|题\s*([1-9]\d{0,2}))\s*】\s*(?:\*\*)?\s*[:：\-—、]?\s*|第\s*([1-9]\d{0,2})\s*小?题\s*(?:\*\*)?\s*[:：\-—、]\s*)/;
  m = numberedQuestionRe.exec(trimmed);
  if (m) {
    const qNum = normalizeSubQuestionToken(m[1] || m[2] || m[3]);
    const rest = trimmed.slice(m[0].length).trimStart();
    return {
      key: `subq_q${qNum}`,
      parentNum: qNum,
      subNum: '',
      style: 'primary',
      label: `第 ${qNum} 题`,
      body: rest || trimmed,
      explicit: true,
      strong: true,
      isSubLevel: false,
    };
  }

  // 3. 单级强标记：【第(1)问】、【第1问】、【(1)】、【小问1】、【①】
  const bracketRe = /^(?:\*\*)?\s*【\s*(?:第\s*[(（]?\s*([1-9]\d?|[一二三四五六七八九十ⅠⅡⅢⅣⅤ]|I{1,3}|IV|V)\s*[)）]?\s*小?问|(?:小问|问题)\s*([1-9]\d?|[一二三四五六七八九十])|[(（]\s*([1-9]\d?|[一二三四五六七八九十ⅠⅡⅢⅣⅤ]|I{1,3}|IV|V)\s*[)）]|([①②③④⑤⑥⑦⑧⑨⑩]))\s*】\s*(?:\*\*)?\s*[:：\-—、]?\s*/;
  m = bracketRe.exec(trimmed);
  if (m) {
    const isCircled = Boolean(m[4]);
    const num = normalizeSubQuestionToken(m[1] || m[2] || m[3] || m[4]);
    const rest = trimmed.slice(m[0].length).trimStart();
    return {
      key: `subq_${num}`,
      parentNum: isCircled ? '' : num,
      subNum: isCircled ? num : '',
      style: isCircled ? 'circled' : 'primary',
      label: isCircled ? `小问 ${formatSubChildBadge(num)}` : `第 (${num}) 问`,
      body: rest || trimmed,
      explicit: true,
      strong: true,
      isSubLevel: false,
    };
  }

  // 4. 常见显式单级写法：第(1)问： / (1) / （1） / ① / (i)（后须跟中文、空白、$或“解/证”）
  const headingRe = /^(?:\*\*)?\s*(?:(?:解|证明)\s*[:：]?\s*)?(?:第\s*[(（]?\s*([1-9]\d?|[一二三四五六七八九十])\s*[)）]?\s*小?问\s*(?:\*\*)?\s*[:：\-—、]?\s*|[(（]\s*([1-9]\d?|[一二三四五六七八九十ⅠⅡⅢⅣⅤ]|I{1,3}|IV|V)\s*[)）]\s*(?:\*\*)?\s*(?:[:：\-—、]\s*|\s+|(?=[\u4e00-\u9fff$]))|([①②③④⑤⑥⑦⑧⑨⑩])\s*(?:\*\*)?\s*(?:[:：\-—、]\s*|\s+|(?=[\u4e00-\u9fff$]))|[(（]\s*([iⅰ]{1,3}|iv|v|ⅱ|ⅲ|ⅳ|ⅴ)\s*[)）]\s*(?:\*\*)?\s*(?:[:：\-—、]\s*|\s+|(?=[\u4e00-\u9fff$])))/;
  m = headingRe.exec(trimmed);
  if (m) {
    const isCircled = Boolean(m[3]);
    const isRoman = Boolean(m[4]);
    const num = normalizeSubQuestionToken(m[1] || m[2] || m[3] || m[4]);
    const rest = trimmed.slice(m[0].length).trimStart();
    return {
      key: `subq_${num}`,
      parentNum: isCircled || isRoman ? '' : num,
      subNum: isCircled || isRoman ? num : '',
      style: isCircled ? 'circled' : (isRoman ? 'roman' : 'primary'),
      label: isCircled ? `小问 ${formatSubChildBadge(num)}` : `第 (${num}) 问`,
      body: rest || trimmed,
      explicit: true,
      strong: Boolean(m[1]),
      isSubLevel: false,
    };
  }

  return empty;
}

/**
 * 将扁平 steps 列表按小问智能分组（支持单级 (1)(2)(3) 与两级嵌套 (1) + (2)①②；单问题保持 isMulti=false）
 * @param {Array<{ stepId?: string, index?: number, text: string }>} steps
 * @returns {{
 *   isMulti: boolean,
 *   groups: Array<{ key: string, label: string, isSubLevel: boolean, items: Array<{ step: any, localIndex: number, displayText: string, rawText: string }> }>
 * }}
 */
function groupStepsBySubQuestion(steps) {
  const list = Array.isArray(steps) ? steps : [];
  if (list.length === 0) {
    return { isMulti: false, groups: [] };
  }

  const parsed = list.map((step) => ({
    step,
    meta: parseStepSubQuestion(step?.text || ''),
  }));

  // 先做上下文归属解析：若已在一级括号小问（如第 (2) 问）下遇到 ①/②/(i)/(ii)，自动挂载为该小问的次级小问，防止与第 (1) 问撞 key
  let currentPrimaryNum = '';
  const resolved = parsed.map(({ step, meta }) => {
    if (!meta.explicit) {
      return { step, meta, key: '', label: '', isSubLevel: false, displayText: step?.text || '' };
    }
    if (meta.isSubLevel && meta.parentNum) {
      currentPrimaryNum = meta.parentNum;
      return {
        step,
        meta,
        key: meta.key,
        label: meta.label,
        isSubLevel: true,
        displayText: meta.body,
      };
    }
    if (meta.style === 'primary' && meta.parentNum) {
      currentPrimaryNum = meta.parentNum;
      return {
        step,
        meta,
        key: meta.key,
        label: meta.label,
        isSubLevel: false,
        displayText: meta.body,
      };
    }
    if ((meta.style === 'circled' || meta.style === 'roman') && currentPrimaryNum) {
      return {
        step,
        meta,
        key: `subq_${currentPrimaryNum}_${meta.subNum}`,
        label: `第 (${currentPrimaryNum}) 问 · ${formatSubChildBadge(meta.subNum)}`,
        isSubLevel: true,
        displayText: meta.body,
      };
    }
    return {
      step,
      meta,
      key: meta.key,
      label: meta.label,
      isSubLevel: false,
      displayText: meta.body,
    };
  });

  const explicitKeys = new Set();
  let hasStrongTag = false;
  for (const item of resolved) {
    if (item.meta.explicit && item.key) {
      explicitKeys.add(item.key);
      if (item.meta.strong) hasStrongTag = true;
    }
  }

  // 仅当检测到 >=2 个不同小问，或显式包含强小问标签（如流式阶段刚输出到【第(1)问】）时启用分组
  const isMulti = explicitKeys.size >= 2 || (hasStrongTag && explicitKeys.size >= 1);
  if (!isMulti) {
    return {
      isMulti: false,
      groups: [
        {
          key: 'default',
          label: '',
          isSubLevel: false,
          items: list.map((step, i) => ({
            step,
            localIndex: i,
            displayText: step?.text || '',
            rawText: step?.text || '',
          })),
        },
      ],
    };
  }

  const groupMap = new Map();
  const groups = [];
  let activeKey = '';
  let activeLabel = '';
  let activeIsSub = false;

  for (const item of resolved) {
    let key = item.key;
    let label = item.label;
    let isSubLevel = item.isSubLevel;
    let displayText = item.displayText;

    if (item.meta.explicit && key) {
      activeKey = key;
      activeLabel = label;
      activeIsSub = isSubLevel;
    } else if (activeKey) {
      key = activeKey;
      label = activeLabel;
      isSubLevel = activeIsSub;
      displayText = item.step?.text || '';
    } else {
      key = 'subq_0';
      label = '审题与公共准备';
      isSubLevel = false;
      displayText = item.step?.text || '';
    }

    let group = groupMap.get(key);
    if (!group) {
      group = { key, label, isSubLevel, items: [] };
      groupMap.set(key, group);
      groups.push(group);
    }
    group.items.push({
      step: item.step,
      localIndex: group.items.length,
      displayText,
      rawText: item.step?.text || '',
    });
  }

  return { isMulti: true, groups };
}

window.renderStemHtml=renderStemHtml;window.normalizeLatexClient=normalizeLatexClient;})();