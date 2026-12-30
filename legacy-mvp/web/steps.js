'use strict';
function requestId(){
  return Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,'0')).join('');
}

// Keep timing in browser performance entries. Do not include account or problem data.
function visibleTiming(name,start,details={}){
  if(details.postStart!=null&&name.startsWith('solve.')){
    const key=name.slice(6);
    details[key]??=performance.now()-details.postStart;
  }
  if(!performance.measure)return;
  try{
    const key='starplus.'+name;
    if(performance.getEntriesByName(key).length>=100)performance.clearMeasures(key);
    performance.measure(key,{start,end:performance.now(),detail:details});
  }catch{/* WebViews without User Timing Level 3 can still render. */}
}

// Both streams can split a UTF-8 character, a JSON value or even the CRLF delimiter.
async function readEvents(res,receive){
  const reader=res.body.getReader(),decoder=new TextDecoder();
  let pending='';
  try{
    while(true){
      const {value,done}=await reader.read();
      pending+=decoder.decode(value,{stream:!done});
      const frames=pending.split(/\r?\n\r?\n/);pending=frames.pop();
      if(done&&pending.trim())frames.push(pending);
      for(const frame of frames){
        const event=frame.match(/^event: *(.+)$/m)?.[1],lines=[...frame.matchAll(/^data: ?(.*)$/gm)];
        const id=frame.match(/^id: *(.+)$/m)?.[1];
        if(event&&lines.length)receive(event,JSON.parse(lines.map(m=>m[1]).join('\n')),id);
      }
      if(done)return;
    }
  }finally{await reader.cancel().catch(()=>{})}
}

const StepFeedback=(()=>{
  const mounted=new Map();
  const levels={
    completely_lost:['完全不理解','深度拆解'],
    slightly_confused:['不太理解','关键点拨'],
    understood:['理解了'],
    mastered:['非常理解']
  };
  function dispose(root){
    if(!root)return;
    for(const node of mounted.keys()){
      if(node!==root&&root.contains(node))dispose(node);
    }
    mounted.get(root)?.forEach(cleanup=>cleanup());
    mounted.delete(root);
  }
  function clear(){for(const root of mounted.keys())dispose(root)}
  function attach(root,row,ref,index){
    if(!mounted.has(root))mounted.set(root,[]);
    const lifetime=new AbortController();
    let job,recorded=Promise.resolve();
    const group=el('div',null,'step-feedback'),mark=el('span',null,'step-state');
    const panel=el('div',null,'step-explain'),body=el('div',null,'explanation-body');
    const title=el('strong'),toggle=btn('收起',collapse,'text');
    const heading=el('div',null,'explanation-title');
    heading.append(title,toggle);
    panel.id='explain-'+requestId();
    panel.hidden=true;
    panel.append(heading,body);
    group.setAttribute('role','group');
    group.setAttribute('aria-label','第 '+(index+1)+' 步理解反馈');
    mark.setAttribute('role','status');
    row.dataset.stepId=ref.step_id;
    row.dataset.frozen='true';
    row.tabIndex=0;
    row.append(mark,group,panel);
    const buttons={};
    for(const [key,[label,explanation]] of Object.entries(levels)){
      const button=btn(label,()=>selectLevel(key),'level');
      buttons[key]=button;
      button.dataset.level=key;
      button.setAttribute('aria-pressed','false');
      if(explanation)button.setAttribute('aria-controls',panel.id);
      group.append(button);
    }
    mounted.get(root).push(()=>{
      lifetime.abort();
      job?.controller.abort();
      job=null;
      group.remove();mark.remove();panel.remove();
    });
    function collapse(){
      body.hidden=!body.hidden;
      toggle.textContent=body.hidden?'展开':'收起';
      toggle.setAttribute('aria-expanded',String(!body.hidden));
    }
    function selectLevel(level,retry=false){
      if(!retry&&job?.level===level){
        if(!panel.hidden&&job.complete)collapse();
        return;
      }
      job?.controller.abort();
      const feedback=retry?job.feedback:{...ref,level,feedback_id:requestId()};
      job={level,feedback,controller:new AbortController(),complete:false,start:performance.now()};
      row.dataset.level=level;
      for(const [k,b] of Object.entries(buttons))b.setAttribute('aria-pressed',String(k===level));
      const explanation=levels[level][1];
      mark.textContent=explanation?'':'正在记录…';
      panel.hidden=!explanation;
      title.textContent=explanation||'';
      body.textContent=explanation?'正在准备讲解…':'';
      body.hidden=true;collapse();
      run(job,explanation);
    }
    async function run(current,explanation){
      const {feedback,level,controller:{signal}}=current;
      const valid=()=>current===job&&!signal.aborted&&root.isConnected;
      try{
        // Preserve click order within this step, even if the prior POST has
        // already reached the server. Other steps and the solve stay independent.
        recorded=recorded.catch(()=>{}).then(()=>api('v2/telemetry/step-feedback',feedback,'POST',lifetime.signal));
        await recorded;
        if(!valid())return;
        if(!explanation){
          mark.textContent=level==='mastered'?'✓ 非常理解':'✓ 已理解';
          current.complete=true;
          return;
        }
        // Complete replies are cached by the server under the current authorization,
        // content fingerprint and published template. Only the open panel stays in memory.
        const payload={...feedback,request_id:requestId()};
        const res=await api('v2/solve/step-explain/stream',payload,'POST',signal);
        let content='',last=0,ended=false,cached=false,visible=false;
        await readEvents(res,(event,p)=>{
          if(!valid()||ended||!p||Object.keys(payload).some(k=>p[k]!==payload[k]))return;
          if(!Number.isSafeInteger(p.seq)||p.seq<=last)return;
          if(last&&p.seq!==last+1)throw Error('讲解未接收完整。');
          last=p.seq;
          if(event==='explain_started')cached=!!p.cached;
          if(event==='explain_error')throw Error(p.message||'讲解暂不可用。');
          if(event==='explain_chunk'&&typeof p.delta==='string'){
            content+=p.delta;
            Science.render(body,content,true);
            if(!visible&&!body.hidden&&body.textContent.trim()){
              visible=true;
              visibleTiming('step.first_content',current.start,{cached,request_id:payload.request_id});
            }
          }
          if(event==='explain_done'&&content.trim()){
            ended=current.complete=true;
            Science.render(body,content);
          }
        });
        if(valid()&&!ended)throw Error('讲解中断。');
      }catch(error){
        if(!valid()||current.complete)return;
        const target=explanation?body:mark;
        target.replaceChildren(el('span',error instanceof TypeError?'连接中断。':error.message),
          btn('重试',()=>selectLevel(level,true),'text'));
      }
    }
  }
  window.addEventListener('pagehide',clear);
  return {attach,dispose,clear};
})();
