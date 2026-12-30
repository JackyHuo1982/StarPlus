(function(){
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
function groupStepsBySubQuestion(steps, stemMd = '') {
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

window.groupStepsBySubQuestion=groupStepsBySubQuestion})();
(function(){
// Transform a copy of the explanation only. Never mutate the visible formula.
const names = {
 angle:'角',triangle:'三角形',circ:'度',perp:'垂直于',parallel:'平行于',cong:'全等于',sim:'相似于',
 approx:'约等于',neq:'不等于',ne:'不等于',leq:'小于等于',le:'小于等于',geq:'大于等于',ge:'大于等于',
 in:'属于',notin:'不属于',cup:'并',cap:'交',infty:'无穷',emptyset:'空集',
 cdot:'乘',times:'乘以',div:'除以',pm:'正负',to:'趋于',rightarrow:'指向',therefore:'所以',because:'因为',
 Rightarrow:'推出',Leftrightarrow:'等价于',sum:'求和',prod:'连乘',lim:'极限',int:'积分',
 sin:'正弦',cos:'余弦',tan:'正切',log:'对数',ln:'自然对数',pi:'派',alpha:'阿尔法',beta:'贝塔',
 gamma:'伽马',theta:'西塔',sigma:'西格玛',mu:'缪',lambda:'兰姆达',delta:'德尔塔',Delta:'德尔塔',
 vec:'向量',overrightarrow:'向量',overline:'上划线',bar:'上划线',ldots:'等等',cdots:'等等',
 left:'',right:'',displaystyle:'',mathrm:'',text:'',mathbf:'',mathit:'',operatorname:'',mathbb:'',
 quad:' ',qquad:' ',big:'',Big:'',ce:''
};
const symbols={'=':'等于','+':'加','-':'减','−':'减','×':'乘以','÷':'除以','<':'小于','>':'大于',
 '≤':'小于等于','≥':'大于等于','≠':'不等于','≈':'约等于','±':'正负','∞':'无穷','∈':'属于',
 '√':'根号','∠':'角','⊥':'垂直于','π':'派','²':'平方','³':'立方','°':'度','/':'除以','*':'乘以'};
function formula(source){
 const s=source.replace(/\\(?:begin|end)\{[^{}]*\}/g,'').replace(/\\(?:left|right)\b/g,'')
  .replace(/\\[,!;: ]/g,' ').replace(/\\\\/g,'，').replace(/&/g,'')
  .replace(/\^\{?\\circ\}?/g,'度').replace(/\\infty\b/g,'∞')
  .replace(/(?:\\in\b|∈)\s*([[(])\s*([^,，()[\]]+)[,，]\s*([^,，()[\]]+)([)\]])/g,
    (_,a,x,y,b)=>'属于'+x+'到'+y+({'()':'的开区间','[]':'的闭区间','[)':'的左闭右开区间','(]':'的左开右闭区间'}[a+b]))
  .replace(/(?:\\angle\b|∠)\s*([A-Z]{3})/g,(_,v)=>'角 '+v.split('').join(' ')+' ')
  .replace(/\+∞/g,'正无穷').replace(/[-−]∞/g,'负无穷').replace(/(^|[=,，(（{到])\s*[-−]/g,'$1负')
  .replace(/>=/g,'≥').replace(/<=/g,'≤').replace(/!=/g,'≠').replace(/\|([^|]+)\|/g,'绝对值（$1）');
 const tokens=s.match(/\\[A-Za-z]+|./gu)||[];
 let i=0;
 function read(stop,d){
   let out='';
   while(i<tokens.length&&tokens[i]!==stop)out+=unit(d);
   if(i<tokens.length)i++;
   return out;
 }
 function arg(d){
   while(tokens[i]===' ')i++;
   return unit(d+1);
 }
 function unit(d){
   if(d>40){i=tokens.length;return '请看屏幕公式';}
   const t=tokens[i++]||'';
   if(t==='{')return read('}',d+1);
   if(t==='}'||t==='\\')return '';
   if(/^\\[dt]?frac$/.test(t)){
     const x=arg(d),y=arg(d);
     if(!x||!y)return '请看屏幕分式';
     if(/^[\dA-Za-z]+$/.test(y)&&/^[\dA-Za-z]+$/.test(x))return y+'分之'+x;
     return '（'+x+'）除以（'+y+'）';
   }
   if(t==='\\sqrt'){
     let n='';
     if(tokens[i]==='['){i++;n=read(']',d+1);}
     const x=arg(d);
     return n?'（'+x+'）的'+n+'次方根':'根号'+(x.length>2?'（'+x+'）':x);
   }
   if(t==='^'){const x=arg(d);return x==='2'?'平方':x==='3'?'立方':'的'+x+'次方';}
   if(t==='_')return '下标'+arg(d)+' ';
   if(t.startsWith('\\'))return names[t.slice(1)]??t.slice(1);
   return symbols[t]??t;
 }
 return read(null,0);
}
function toSpeechText(markdown){
 const raw=String(markdown??'').replace(/\x60{3}[\s\S]*?\x60{3}/g,'请看屏幕示意，')
  .replace(/!\[[^\]]*\]\([^)]*\)/g,'').replace(/\[([^\]]+)\]\([^)]+\)/g,'$1')
  .replace(/^[ \t]*(?:#+|>|[-*] )/gm,'').replace(/\*\*|\x60/g,'')
  .replace(/<\/?(?:span|div|em|strong|sub|sup|br|p|code|b|i)(?:\s+[^<>]*)?>/g,'').replace(/\\[()[\]]/g,'$');
 return raw.split(/(\$\$[\s\S]*?\$\$|\$[^$]+\$)/g).map((part,i)=>{
   if(i%2)return formula(part.replace(/^\$+|\$+$/g,''));
   return part.split(/([，。；：！？\n])/).map(line=>/[\\^_=∠√²³≤≥×÷±π<>]/.test(line)?formula(line):line).join('');
 }).join('').replace(/\s+/g,' ').trim();
}

window.toSpeechText=toSpeechText})();
(function(){
function completeSentences(source, final) {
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


window.completeSentences=completeSentences})();
