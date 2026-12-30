(() => {
 if(sessionStorage.opened)return;sessionStorage.opened='yes';Phone.intro();
 history.replaceState(history.state,'',location.pathname+location.search);
 const screen=document.createElement('dialog');
 screen.id='sp-intro';
 screen.setAttribute('aria-label','星奕辅导');
 screen.style.cssText='position:fixed;inset:0;width:100%;height:100%;max-width:none;max-height:none;margin:0;padding:0;border:0;background:#030719;overflow:hidden;outline:none';
 const surface=document.createElement('div');screen.append(surface);const shadow=surface.attachShadow({mode:'open'});
 shadow.innerHTML=`
 <style>
 .page{position:absolute;inset:0;overflow:hidden;background:radial-gradient(ellipse at 52% 110%,#194a91,transparent 52%),radial-gradient(ellipse at 68% 45%,#171946,transparent 64%),#02071a;color:white;font-family:"Microsoft YaHei UI","Microsoft YaHei",sans-serif}
 canvas{position:absolute;width:100%;height:100%;animation:drift 5s ease-out both}
 .rim{position:absolute;left:-35%;width:170%;height:65%;top:91%;border-radius:50%;background:linear-gradient(#0b2152,#03081a 13%);box-shadow:0 -1px 2px #dcfcff,0 -4px 12px #78ceff,0 -10px 44px #4699ff,0 -32px 98px #195dce;animation:horizon 3.5s both}
 .rim:before{content:"";position:absolute;left:34%;width:32%;height:9%;top:-4.5%;background:radial-gradient(ellipse,#fff,#8ddfff80 19%,transparent 68%);filter:blur(3px)}
 .logo{position:absolute;left:50%;top:50%;width:clamp(96px,min(25vh,30vw),160px);transform:translate(-50%,-50%);animation:focus 2.65s cubic-bezier(.52,.01,.28,1) both}
 .logo svg{display:block;width:100%;height:auto;overflow:visible;filter:drop-shadow(0 0 20px #559dff68)}
 .logo rect{animation:in .75s 1.85s both}
 .logo g path{stroke-dasharray:1;stroke-dashoffset:1;animation:draw 1.15s .62s ease-out forwards}
 .logo g path:last-of-type{animation-delay:1.16s}
 .logo circle{transform-box:fill-box;transform-origin:center;animation:node 1.65s var(--d) both}
 .logo>svg>path{transform-box:fill-box;transform-origin:center;animation:flare 2.95s both}
 .brand{position:absolute;top:56%;width:100%;text-align:center;text-shadow:0 1px 24px #538aff;animation:type .85s 2.4s both}
 strong{font-size:clamp(26px,min(5.8vh,8vw),44px);letter-spacing:.17em;padding-left:.17em;font-weight:600}
 small{display:block;font-size:clamp(12px,1.8vh,16px);letter-spacing:.23em;color:#bfdbff;margin-top:1em;animation:type .75s 2.9s both}
 i{position:absolute;width:16vw;height:1px;background:linear-gradient(90deg,transparent,#abcaff 90%,white);box-shadow:0 0 9px #507bea;animation:shoot 1.3s .1s linear both}
 i:after{content:"";position:absolute;right:0;width:4px;height:4px;border-radius:50%;background:white;box-shadow:0 0 9px #8efaff}
 i+i{animation-delay:2.57s;top:-10%;left:44%;width:10vw}
 @keyframes shoot{0%{transform:translate(0,5vh) rotate(29deg);opacity:0}30%{opacity:.88}100%{transform:translate(47vw,calc(5vh + 26vw)) rotate(29deg);opacity:0}}
 @keyframes horizon{from{transform:translateY(14vh);opacity:0}to{transform:none}}
 @keyframes drift{from{transform:scale(1.14) rotate(-2deg)}to{transform:none}}
 @keyframes focus{0%,28%{transform:translate(-50%,-50%) scale(2.45)}100%{transform:translate(-50%,calc(-50% - 10vh))}}
 @keyframes draw{to{stroke-dashoffset:0}}
 @keyframes in{from{opacity:0}to{opacity:1}}
 @keyframes node{0%{opacity:0;transform:translate(var(--x),var(--y)) scale(.25)}30%{opacity:1;fill:white;filter:drop-shadow(0 0 7px #6df)}70%{transform:none}100%{opacity:1}}
 @keyframes flare{0%{scale:0}32%{scale:.48;rotate:-90deg;filter:drop-shadow(0 0 8px #8cf)}68%{scale:.64}82%{scale:1.55;filter:drop-shadow(0 0 16px #9df)}to{scale:1;rotate:0deg}}
 @keyframes type{from{opacity:0;transform:translateY(14px)}to{opacity:1;transform:none}}
 @media(prefers-reduced-motion:reduce){*{animation-duration:.01s!important;animation-delay:0s!important}i{display:none}}
 </style>
 <div class="page"><canvas></canvas><i></i><i></i><div class="rim"></div>
 <div class="logo"><svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 384 384">
<title>星奕辅导</title>
<defs>
<radialGradient id="night" cx="44%" cy="44%" r="77%"><stop stop-color="#111e40"/><stop offset="1" stop-color="#060d23"/></radialGradient>
<linearGradient id="rim" x2="0.88" y2="1"><stop stop-color="#4cc7ff"/><stop offset=".55" stop-color="#4967ad"/><stop offset="1" stop-color="#303974"/></linearGradient>
<linearGradient id="grid" gradientUnits="userSpaceOnUse" x1="94" y1="94" x2="290" y2="107"><stop stop-color="#46c9ff"/><stop offset=".5" stop-color="#799dfa"/><stop offset="1" stop-color="#ac8cff"/></linearGradient>
<linearGradient id="low" gradientUnits="userSpaceOnUse" x1="94" y1="290" x2="290" y2="290"><stop stop-color="#605fd3"/><stop offset=".55" stop-color="#6288f2"/><stop offset="1" stop-color="#4ccaff"/></linearGradient>
<linearGradient id="ray" gradientUnits="userSpaceOnUse" x1="94" y1="290" x2="279" y2="107"><stop stop-color="#5656be"/><stop offset=".55" stop-color="#719fff"/><stop offset="1" stop-color="#ad8aff"/></linearGradient>
<linearGradient id="column" gradientUnits="userSpaceOnUse" x1="94" y1="94" x2="94" y2="290"><stop stop-color="#54bcff"/><stop offset="1" stop-color="#555cc8"/></linearGradient>
<linearGradient id="right" gradientUnits="userSpaceOnUse" x1="290" y1="130" x2="290" y2="290"><stop stop-color="#b694ff"/><stop offset=".45" stop-color="#979dff"/><stop offset="1" stop-color="#4ccaff"/></linearGradient>
</defs>
<rect x="3" y="3" width="378" height="378" rx="89" fill="url(#night)" stroke="url(#rim)" stroke-width="6"/>
<g fill="none" stroke-width="7.5" stroke-linecap="round">
<path stroke="url(#column)" d="M94 94V290M192 94V290"/>
<path stroke="url(#right)" d="M290 139V290"/>
<path stroke="url(#grid)" d="M94 94H245M94 192H290"/>
<path stroke="url(#low)" d="M94 290H290"/>
<path stroke="url(#ray)" d="M94 192L268 105M94 290L274 110M192 290L279 116"/>
<g fill="#0c1632">
<circle cx="94" cy="94" r="13.5" stroke="#46c9ff"/>
<circle cx="192" cy="94" r="13.5" stroke="#9995ff"/>
<circle cx="94" cy="192" r="13.5" stroke="#558de4"/>
<circle cx="192" cy="192" r="13.5" stroke="#719fff"/>
<circle cx="290" cy="192" r="13.5" stroke="#a399ff"/>
<circle cx="94" cy="290" r="13.5" stroke="#605fd3"/>
<circle cx="192" cy="290" r="13.5" stroke="#6288f2"/>
<circle cx="290" cy="290" r="13.5" stroke="#4ccaff"/>
</g></g>
<path fill="#fff" transform="translate(290 94) scale(1)" d="M0-34C4-11 11-4 34 0C11 4 4 11 0 34C-4 11-11 4-34 0C-11-4-4-11 0-34Z"/>
</svg></div>
 <div class="brand"><strong>星奕辅导</strong><small>一步一步，把问题想明白</small></div></div>`;
 shadow.querySelectorAll('path').forEach(x=>x.setAttribute('pathLength',1));
 shadow.querySelectorAll('.logo circle').forEach((x,i)=>{
 x.style.setProperty('--d',(.06*i)+'s');
 x.style.setProperty('--x',Math.cos(i*4)*120+'px');
 x.style.setProperty('--y',Math.sin(i*4)*105+'px');
 });
 function sky(){
 const c=shadow.querySelector('canvas'),g=c.getContext('2d');if(!g)return;
 const w=innerWidth,h=innerHeight,d=Math.min(1.5,devicePixelRatio,2400/w);
 c.width=w*d;c.height=h*d;g.scale(d,d);
 let seed=24; const r=()=>((seed=Math.imul(1664525,seed)+1013904223>>>0)/4294967296);
 function glow(x,y,a,col){const grad=g.createRadialGradient(x,y,0,x,y,a);grad.addColorStop(0,col);grad.addColorStop(1,'transparent');g.fillStyle=grad;g.fillRect(x-a,y-a,2*a,2*a)}
 const band=x=>h*.53+(w*.5-x)*.4;
 g.globalCompositeOperation='lighter';
 for(let i=0;i<90;i++){
 const x=r()*w,y=band(x)+(r()-.5)*h*.32;
 glow(x,y,(.03+r()*.2)*h,i%3?'#355eb013':'#8952ce22');
 }
 for(let i=0;i<2600;i++){
 const x=r()*w,y=i<880?r()*h:band(x)+(r()+r()+r()-1.5)*h*.22;
 const a=i<880?.26+1.1*r()**6:.2+.48*r();
 g.globalAlpha=(.18+r()*.8)*(i<880?1:.56);
 if(a>1.12){glow(x,y,7,'#649bff7a');if(i%4===0){g.fillStyle='#aad6ff99';g.fillRect(x-.4,y-5,.8,10);g.fillRect(x-4,y-.4,8,.8)}}
 g.fillStyle=i%5?'#c6e0ff':'#fff4dc';g.beginPath();g.arc(x,y,a,0,Math.PI*2);g.fill();
 }
 }
 function finish(){screen.remove()}
 setTimeout(finish,5000);
 window.addEventListener('pagehide',finish,{once:true});
 const skin=document.createElement('style');skin.textContent='#sp-intro::backdrop{background:transparent}';document.head.append(skin);document.documentElement.append(screen);
 screen.showModal();sky();
 screen.animate([{opacity:1},{opacity:0}],{delay:4450,duration:540,fill:'forwards'});
})();

