import {completeSentences} from './step_speech.js?v=110';
import {renderIntoElement} from './render.js?v=20261221i';

const subjects={
  math:['数学',()=>import('./board_math.js?v=110')],
  physics:['物理',()=>import('./board_physics.js?v=110')],
  chemistry:['化学',()=>import('./board_chemistry.js?v=110b')]
};
const FRAMES=20;
const unit=n=>Math.max(0,Math.min(n,1));
let styles;
function style(){
  if(!styles)styles=new Promise((resolve,reject)=>{
    const el=document.createElement('link');
    el.rel='stylesheet';el.href='/css/board.css?v=110b';
    el.onload=resolve;el.onerror=()=>{styles=null;el.remove();reject()};
    document.head.append(el);
  });
  return styles;
}
function escapeText(node,s){if(node.textContent!==s)node.textContent=s}
export async function openBoard(dialog,launch,ctx){
  const [name,load]=subjects[ctx.subject];
  const [{draw}]=await Promise.all([load(),style()]);
  if(!dialog.open||!launch.isConnected||dialog.spBoard)return;
  const card=document.createElement('section');
  card.className='sp-board';
  card.setAttribute('aria-label',name+'动态板书');
  card.innerHTML='<header><b></b><span></span></header>'+
    '<div class="sb-figure"><svg viewBox="0 0 600 320" role="img"></svg><div class="sb-formula" hidden></div></div>'+
    '<div class="sb-sub"></div><div class="sb-caption"></div>'+
    '<div class="sb-track"><input type="range" min="0" max="20" value="0" step="1" aria-label="板书帧"><output></output></div>'+
    '<div class="sb-controls"><button data-action="play">播放</button><button data-action="replay">重播</button><button data-action="prev">上一帧</button><button data-action="next">下一帧</button><button data-action="sound">语音同步</button></div>';
  const el=q=>card.querySelector(q);
  const [play,replay,prev,next,sound]=card.querySelectorAll('button');
  for(const b of [play,replay,prev,next,sound])b.type='button';
  const title=el('header b'),state=el('header span'),slider=el('input'),counter=el('output');
  const svg=el('svg'),caption=el('.sb-caption'),formula=el('.sb-formula'),note=el('.sb-sub');
  title.textContent=name+' · 动态板书';
  launch.after(card);
  dialog.classList.add('has-board');
  launch.textContent='收起板书';launch.setAttribute('aria-expanded','true');
  const original=document.querySelector('#diagramsGrid:not(.hidden) img[src]');
  ctx.hasImage=!!original;
  if(original){
    const view=document.createElement('details'),summary=document.createElement('summary');
    summary.textContent='对照原图';
    view.append(summary);
    for(const src of document.querySelectorAll('#diagramsGrid:not(.hidden) img[src]')){
      const img=document.createElement('img');img.alt='本题配图';img.src=src.src;view.append(img);
    }
    card.append(view);
  }
  let raf,dead=false,last=0,position=0,manual=false,running=false,silent=false;
  let model=null,prior='',parts=[],lastSentence='',lastScene='',mode='',wasPlaying=false;
  const speech=()=>dialog.spSpeech;
  const hasAudio=()=>!!(speech()?.audio&&!speech().closed&&speech().items.length);
  const linked=()=>!silent&&hasAudio();
  function reset(){
    model=null;prior='';parts=[];running=manual=wasPlaying=false;
    position=0;lastScene=lastSentence='';last=0;
  }
  function destroy(){
    dead=true;cancelAnimationFrame(raf);
    dialog.removeEventListener('close',destroy);
    dialog.classList.remove('has-board');
    launch.textContent='动态板书';launch.setAttribute('aria-expanded','false');
    delete dialog.spBoard;card.remove();
  }
  dialog.spBoard={destroy,reset,isSilent:()=>silent};
  dialog.addEventListener('close',destroy,{once:true});
  function view(){
    const sp=speech();
    if(model!==sp){reset();model=sp}
    if(hasAudio())return sp.items;
    const src=sp?.latest||ctx.body;
    if(prior!==src||!parts.length){
      prior=src;parts=completeSentences(src,true).filter(x=>x.trim()).map(raw=>({raw}));
    }
    return parts.length?parts:[{raw:ctx.body}];
  }
  function paint(list){
    const count=list.length,max=count*FRAMES;
    position=Math.max(0,Math.min(max,position));
    const index=Math.min(count-1,Math.floor(position/FRAMES));
    const progress=unit(position/FRAMES-index);
    const text=list[index].raw.trim();
    const num=Math.floor(position);
    const key=[index,text,count,Math.round(position*10)].join('|');
    if(key===lastScene)return;
    lastScene=key;
    if(text!==lastSentence){
      lastSentence=text;
      renderIntoElement(caption,text);
      caption.scrollTop=caption.scrollLeft=0;
    }
    const frame={...ctx,text,index,count,progress};
    svg.replaceChildren();
    let desc='';
    try{desc=draw(svg,frame)||''}catch{svg.replaceChildren()}
    if(!desc){
      // Unknown geometry stays unaltered. Reveal the actual step, including its typeset formulas.
      svg.replaceChildren();
      const eqs=[...text.matchAll(/\$\$?([^$]+)\$\$?/g)].map(m=>m[0]);
      const source=eqs.length?eqs.join('　'):(text.length<95?text:ctx.body);
      if(formula.dataset.source!==source){
        renderIntoElement(formula,source);
        formula.dataset.source=source;
      }
      formula.hidden=false;
      const n=document.createElementNS(svg.namespaceURI,'path');
      n.setAttribute('d','M 24 299 H '+(24+552*progress));
      n.setAttribute('stroke','#3476e8');n.setAttribute('stroke-width','5');n.setAttribute('stroke-linecap','round');
      svg.append(n);
      desc=eqs.length?'本句公式 · 对照推导':'本步要点 · 随讲解阅读';
    }else formula.hidden=true;
    svg.setAttribute('aria-label',desc);
    escapeText(note,desc);
    slider.max=max;slider.value=num;
    counter.textContent='第 '+(index+1)+' / '+count+' 句 · '+num+' / '+max+' 帧';
    prev.disabled=num===0;next.disabled=num===max;
  }
  function refresh(time){
    const list=view(),sp=speech(),delta=last?Math.min(180,time-last):0;
    last=time;
    if(linked()){
      const a=sp.audio;
      if(sp.playing||wasPlaying&&!manual){
        if(sp.current && Number.isFinite(a.duration)&&a.duration>0){
          position=(sp.index+unit(a.currentTime/a.duration))*FRAMES;
        }else if(!sp.current)position=sp.index*FRAMES;
        if(sp.playing)manual=false;
      }
      running=sp.playing;wasPlaying=sp.playing;
      mode=sp.status.textContent;
    }else{
      wasPlaying=false;
      if(running){
        const i=Math.min(list.length-1,Math.floor(position/FRAMES));
        const duration=Math.min(11500,Math.max(2800,list[i].raw.length*130));
        position+=FRAMES*delta/duration;
        if(position>=list.length*FRAMES){position=list.length*FRAMES;running=false}
      }
      mode=silent?'静音演示':sp?.closed?'文字演示':'正在准备讲解';
    }
    paint(list);
    escapeText(state,mode);
    escapeText(play,running?'暂停':position>=list.length*FRAMES?'再播放':position?'继续':'播放');
    sound.hidden=!hasAudio();
    escapeText(sound,silent?'开启语音':'语音同步');
    sound.setAttribute('aria-pressed',String(linked()));
  }
  function tick(time){
    if(dead||!dialog.open||!dialog.isConnected)return destroy();
    if(!last||time-last>=49)refresh(time);
    raf=requestAnimationFrame(tick);
  }
  function move(n){
    const items=view();
    running=false;manual=true;wasPlaying=false;
    position=Math.min(items.length*FRAMES,Math.max(0,n));
    if(linked()){
      const i=Math.min(items.length-1,Math.floor(position/FRAMES));
      speech().seekForBoard(i,unit(position/FRAMES-i));
    }
    refresh(performance.now());
  }
  slider.oninput=()=>move(+slider.value);
  prev.onclick=()=>move(Math.ceil(position)-1);
  next.onclick=()=>move(Math.floor(position)+1);
  sound.onclick=()=>{
    if(!hasAudio())return;
    if(!silent)speech().pauseForBoard();
    silent=!silent;
    move(Math.round(position));
  };
  function start(rewind){
    const max=view().length*FRAMES;
    if(rewind||position>=max)move(0);
    if(linked()){
      if(rewind)speech().restart();
      else speech().button.click();
    }else{
      running=rewind||!running;
      if(running)silent=true;
    }
    refresh(performance.now());
  }
  play.onclick=()=>start(false);
  replay.onclick=()=>start(true);
  // Respect the existing voice controls when the student uses them directly.
  dialog.addEventListener('click',follow,true);
  function follow(e){
    if(e.target.closest('.speech-play,.speech-repeat')){
      silent=false;manual=false;running=false;
    }
  }
  const dispose=dialog.spBoard.destroy;
  dialog.spBoard.destroy=()=>{dialog.removeEventListener('click',follow,true);dispose()};
  tick(performance.now());
  card.scrollIntoView({block:'nearest'});
}
