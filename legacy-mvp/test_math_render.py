"""Run bundled assets in Edge, isolated from the server and external network."""
from pathlib import Path
from playwright.sync_api import sync_playwright


def check():
    root=Path(__file__).resolve().parent/"web"
    html='<!doctype html><html lang="zh-CN"><meta charset="UTF-8">'
    html+=''.join(f'<link rel="stylesheet" href="/{n}.css">' for n in
                  ('app','vendor/katex.min','student','interface'))
    html+='<body>'+''.join(f'<script src="/{n}.js"></script>' for n in
                           ('common','vendor/katex.min','vendor/mhchem.min','render'))
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True,chromium_sandbox=True)
        page=browser.new_page()
        def serve(route):
            url=route.request.url
            if url=='http://localhost/':
                return route.fulfill(content_type='text/html',body=html)
            path=(root/url.removeprefix('http://localhost/')).resolve()
            if path.is_relative_to(root) and path.is_file():
                return route.fulfill(path=str(path))
            return route.abort()
        page.route('**/*',serve)
        page.goto('http://localhost/')
        steps=[r'由勾股定理得 AB=√(3²+2²)=√13。',r'结果 3√13/13。',
               r'已知 $\sqrt{\frac{2a}{b}}$。',r'有 f(x)=x\cos x。',
               r'角度 sin∠BAD，AB⊥CD，△ABC∽△DEF，x₁+x₂。',
               r'反应 $\ce{2H2 + O2 -> 2H2O}$。',r'已知 \sqrt{17}。',
               r'$$\sqrt{'+ '+'.join(['x_{123}']*20) +r'}$$',
               r'计算氢原子数：结构中有1个碳碳双键、2个羰基，不饱和度为5；由不饱和度公式 $\Omega=\frac{2C+2-H}{2}$，代入 $C=13$、$\Omega=5$，得 $H=2\times13+2-2\times5=18$，另有2个氧，所以分子式为 $\ce{C13H18O2}$。']
        steps.extend([r'\['+'\n'+r'$\boxed{v=\frac43\sqrt{v_0^2-2g(h_2-h_1)}}$'+'\n'+r'\]',
                      '碰撞后速度 v∥′，垂直分量 v⊥，AB∥CD。',
                      '还原反应中 +4e^-。',r'即 \frac35。也有 \frac1{2}，以及 \dfrac12。'])
        for width in [390,1280]:
            page.set_viewport_size(dict(width=width,height=800))
            checks=page.evaluate(r"""async steps=>{
                const view=Science.solutionView();document.body.replaceChildren(view.root);
                view.activate();
                view.write('steps',0,'开始 $\\sqrt{1',true);
                const pending=document.querySelector('.step-body').textContent==='开始 ';
                const fragment=document.createElement('div');
                Science.render(fragment,'离子 \\ce{Fe^{3+}',true);
                if(fragment.textContent.trim()!=='离子')throw Error('unfinished ion');
                Science.render(fragment,'沣头<sup>①</sup>送蒋侯 x<sup>2</sup>');
                if(!fragment.textContent.startsWith('沣头①送蒋侯')||!fragment.querySelector('.katex'))throw Error('superscript');
                steps.forEach((s,i)=>view.freeze(i,s));
                view.finish({steps},'');await document.fonts.ready;
                const probe=document.createElement('div');
                Science.render(probe,'代码 \x60√13\x60 与 \x60\\sqrt{13}\x60');
                const rows=[...document.querySelectorAll('.step-body')];
                return {pending,overflow:rows[8].scrollWidth-rows[8].clientWidth,code:probe.querySelectorAll('code').length===2&&!probe.querySelector('.katex'),
                    split:rows[10].querySelector('annotation').textContent==="v_{\\parallel}'"&&
                        rows[10].querySelectorAll('annotation')[2].textContent==="AB\\parallel CD"&&
                        rows[11].querySelector('annotation').textContent==="+4e^{-}",
                    counts:rows.map(x=>x.querySelectorAll('.katex').length),
                    fallback:document.querySelectorAll('.formula-fallback,.katex-error').length,
                    width:document.documentElement.scrollWidth<=innerWidth,
                    sqrt:[...document.querySelectorAll('.sqrt svg')].filter(x=>x.getBoundingClientRect().height>0).length,
                    fraction:!!rows[1].querySelector('.mfrac'),
                    fonts:[...document.fonts].every(x=>x.status!=='error')};
            }""",steps)
            print(width,checks)
            assert checks['counts']==[1,1,1,1,4,1,1,1,5,1,3,1,3] and checks['sqrt']>=7 and checks['split']
            assert checks['overflow']<=1
            assert all(checks[k] for k in ('pending','width','code','fraction','fonts'))
            assert checks['fallback']==0
        # Capture the exact layout supplied to the poster exporter, without
        # creating a file or downloading an image on the user's desktop.
        layout=page.evaluate(r"""async steps=>{
            let report;
            window.modernScreenshot={domToBlob:async stage=>{
                const b=stage.getBoundingClientRect();
                const formulas=[...stage.querySelectorAll('.katex-base')];
                report={count:formulas.length,outer:stage.scrollWidth-stage.clientWidth,
                    clipped:formulas.filter(x=>x.getBoundingClientRect().right>b.right+1||
                        x.getBoundingClientRect().left<b.left-1).length};
                throw new Error('captured');
            }};
            try{await Science.poster('题目',[],[{solution:{steps}}])}
            catch(e){if(e.message!=='captured')throw e}
            return report;
        }""",steps)
        print('poster',layout)
        assert layout['count'] and layout['outer']==0 and layout['clipped']==0
        browser.close()


if __name__=='__main__':
    check()
