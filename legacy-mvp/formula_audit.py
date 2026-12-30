"""DOM checks shared by live and offline photo acceptance. No external calls."""
CHECK = r"""async () => {
  const scopes=[...document.querySelectorAll('#problem, #solution .science')];
  const all=selector=>scopes.flatMap(x=>Array.from(x.querySelectorAll(selector)));
  await document.fonts.ready;
  await new Promise(ok=>requestAnimationFrame(()=>requestAnimationFrame(ok)));
  const math=all('.katex'), roots=all('.sqrt svg'), problems=[];
  for (const block of scopes) {
    const copy=block.cloneNode(true);
    copy.querySelectorAll('.katex,code,figure').forEach(e=>e.remove());
    const text=copy.textContent;
    for(const m of text.matchAll(/<\/?su[bp]>|\\[a-zA-Z]+|√|∠|⊥|∥|△|≌|[²³⁰⁴-⁹₀-₉]|\$|\^[{0-9a-zA-Z-]|_[{0-9a-zA-Z]/g)){
      problems.push(m[0]);
    }
  }
  const hidden=e=>{const r=e.getBoundingClientRect();return r.height<1||r.width<1||getComputedStyle(e).visibility==='hidden'};
  return {count:math.length, roots:roots.length, steps:document.querySelectorAll('#steps .step-body').length,
    fallback:all('.formula-fallback,.katex-error').length, missing:math.filter(hidden).length+roots.filter(hidden).length,
    fonts:[...document.fonts].filter(f=>f.status==='error').length,
    spills:scopes.filter(x=>x.scrollWidth>x.clientWidth+2&&!['auto','scroll'].includes(getComputedStyle(x).overflowX)).length,
    pageOverflow:document.documentElement.scrollWidth>innerWidth+3,
    raw:[...new Set(problems)], rawCount:problems.length}
}"""


async def audit(page):
    results={}
    for width in (1280,390):
        await page.set_viewport_size({"width":width,"height":900})
        results[str(width)]=await page.evaluate(CHECK)
    return results
