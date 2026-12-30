"""Read-only replay of local acceptance events. Render stored answers without another model call."""
from pathlib import Path
import argparse
import asyncio
import json

from playwright.async_api import async_playwright
from formula_audit import audit


def load_samples(folders):
    import windows_runtime
    windows_runtime.configure()
    import psycopg
    import backend
    records={}
    with psycopg.connect(backend.dsn(),options="-c default_transaction_read_only=on") as conn:
        for folder in folders:
            for f in sorted(folder.glob("*.json")):
                j=json.loads(f.read_text('utf8'))
                if j.get('status')!='solved':
                    continue
                events=conn.execute("SELECT events FROM sp_runs WHERE id=%s AND state='solved'",(j['sid'],)).fetchone()
                if not events:
                    raise RuntimeError(f"Run expired for {f.name}")
                raw=events[0]
                series=json.loads(raw) if isinstance(raw,str) else raw
                p=next(v for k,v in series if k=='perception_done')
                a=next(v['solution'] for k,v in reversed(series) if k=='llm_chunk' and v.get('solution'))
                if j['n'] in records and records[j['n']][0]['sha256']!=j['sha256']:
                    raise ValueError("Image changed")
                records[j['n']]=(j,p.get('stem_md') or p['stem'],a)
    return records


async def main(args):
    results={}
    samples=load_samples(args.folders)
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(channel='msedge',headless=True,chromium_sandbox=True)
        page=await browser.new_page()
        errors=[]
        page.on("pageerror",lambda err:errors.append(type(err).__name__))
        await page.route('**/api/**',lambda r:r.fulfill(json={}))
        await page.goto('http://127.0.0.1:8765/')
        for n,(row,stem,solution) in sorted(samples.items()):
            await page.evaluate("""([stem,solution])=>{
                document.querySelectorAll("main>section").forEach(x=>x.hidden=x.id!=='practice');
                Science.render(document.getElementById('problem'),stem);
                const v=Science.solutionView();
                document.getElementById('log').replaceChildren(v.root);
                v.activate();
                v.finish(solution,'');
            }""",[stem,solution])
            data=await audit(page)
            results[n]=dict(render=data,sha256=row["sha256"],errors=errors.copy())
            for width,d in data.items():
                bad={k:v for k,v in d.items() if v and k not in ("count","roots","steps")}
                if bad or errors or d['steps']!=len(solution['steps']):
                    print(n,width,bad,errors)
                    if args.inspect and width=='390':
                        print(await page.evaluate(r"""()=>[...document.querySelectorAll('#problem,#solution .science')].map(n=>{
                            let copy=n.cloneNode(true);
                            copy.querySelectorAll('.katex,code,figure').forEach(x=>x.remove());
                            return [n.className,copy.textContent.slice(0,220),n.scrollWidth-n.clientWidth];
                        }).filter(x=>x[2]>2||/[\\$√∠⊥∥△≌²³₀-₉_^]/.test(x[1]))"""))
            errors.clear()
        await browser.close()
    print('replayed',len(results))
    if args.out:
        args.out.write_text(json.dumps(results,ensure_ascii=False,indent=2),'utf8')


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('folders',type=Path,nargs='+')
    p.add_argument('--out',type=Path)
    p.add_argument('--inspect',action='store_true')
    asyncio.run(main(p.parse_args()))
