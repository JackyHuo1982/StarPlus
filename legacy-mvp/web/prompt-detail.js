const PromptDetail=(()=>{
  const dialog=$('promptDetail'), select=$('promptAttempt'), panel=$('promptPanel');
  const compare=$('promptCompare'), status=$('promptStatus'), meta=$('promptMeta');
  const tabList=$('promptTabs'), copyAll=$('promptCopyAll'), download=$('promptDownload');
  const json=value=>JSON.stringify(value,null,2);
  const roles={diagram:'图文求解',coach:'文字求解'};
  let entries=[], solveId='', activeTab=0, comparing=false;

  // Legacy traces have no compile_id. Keep fallback local to one compile window.
  function requests(spans){
    const ordered=[...spans].sort((a,b)=>a.start_ms-b.start_ms);
    const compilations=ordered.filter(s=>s.name==='prompt_compile');
    const calls=ordered.filter(s=>s.name==='model_call'&&['coach','diagram'].includes(s.attrs?.role));
    return compilations.flatMap((compile,i)=>{
      const attrs=compile.attrs||{}, next=compilations[i+1];
      const matches=calls.filter(call=>{
        const a=call.attrs;
        if(attrs.compile_id||a.compile_id)return attrs.compile_id===a.compile_id;
        return a.role===attrs.role && call.start_ms>=compile.start_ms && (!next||call.start_ms<next.start_ms);
      });
      return (matches.length?matches:[null]).map(call=>({compile,call}));
    });
  }
  function partText(part){
    if(typeof part==='string')return part;
    if(part?.type==='image_url'){
      const image=part.image_url;
      return image?.sha256?'[图片 · '+image.bytes+' bytes · SHA-256 '+image.sha256+']':'[图片已脱敏]';
    }
    return part?.text??json(part);
  }
  function messageText(message){
    return Array.isArray(message.content)?message.content.map(partText).join('\n'):partText(message.content);
  }
  async function copy(text){
    try{
      await navigator.clipboard.writeText(text);
      status.textContent='已复制';
    }catch{status.textContent='复制失败，请手动选择文字'}
  }
  function showMessages(messages){
    for(const message of messages){
      const block=el('section',null,'promptMessage'), bar=el('div',null,'promptBar');
      const text=messageText(message);
      bar.append(el('strong',message.role),el('small',Array.from(text).length+' 字符'),
        btn('复制',()=>copy(text),'quiet promptCopy'));
      block.append(bar,el('pre',text));
      panel.append(block);
    }
  }
  function showLayers(attrs){
    if(!attrs.layers?.length){
      panel.append(el('p','未记录分层内容，无法还原历史编排。'));
      if(attrs.plugin_versions)panel.append(el('b','已记录插件版本'),el('pre',json(attrs.plugin_versions)));
      return;
    }
    for(const layer of attrs.layers){
      const section=el('section');
      section.append(el('strong',layer.id+' · '+layer.title),
        el('pre',layer.content===''?'未启用':layer.content??'未记录'));
      for(const plugin of layer.plugins||[]){
        const item=el('details');
        item.append(el('summary',plugin.name+' · '+plugin.version),el('pre',plugin.content??'未记录'));
        section.append(item);
      }
      panel.append(section);
    }
  }
  function showParams(call){
    const {messages,...params}=call.attrs.body;
    panel.append(el('b','实际请求参数'),el('pre',json(params)),
      el('b','请求正文大小与摘要'),el('pre',(call.attrs.request_body_bytes??'未记录')+' bytes\nSHA-256 '+(call.attrs.request_body_sha256??'未记录')),
      el('b','服务商返回用量'),
      el('pre',json(call.attrs.usage)??'未记录'));
  }
  function requestSummary(index,messages){
    const {compile,call}=entries[index], previous=entries[index-1];
    const attrs=compile.attrs||{}, a=call?.attrs||{};
    const hasImage=messages.some(m=>Array.isArray(m.content)&&m.content.some(p=>p?.type==='image_url'));
    const reason=a.retry_reason||attrs.retry_reason;
    const info=[roles[a.role||attrs.role],a.body?.model,'编排 '+(compile.end_ms-compile.start_ms).toFixed(3)+' ms'];
    if(call){
      info.push('请求编号 '+(a.attempt_id??'未记录'),'调用 '+(call.end_ms-call.start_ms).toFixed(3)+' ms',
        'HTTP '+(a.http_status??'未记录'),'finish_reason '+(a.finish_reason??'未记录'),a.error_kind);
    }
    if(previous?.compile===compile){
      const prior=previous.call.attrs;
      info.push('同次编排重发（前次 HTTP '+(prior.http_status??'未记录')+'，error_kind '+(prior.error_kind??'未记录')+'）');
    }
    if(reason)info.push('重试原因 '+reason);
    if(!attrs.compile_id)info.push('历史记录按时间和角色匹配');
    if(hasImage)info.push('图片已脱敏');
    return info.filter(Boolean).join(' · ');
  }
  function render(){
    const index=select.selectedIndex,{compile,call}=entries[index];
    const attrs=compile.attrs||{}, body=call?.attrs.body;
    const messages=Array.isArray(body?.messages)?body.messages:[];
    const full=messages.map(m=>'['+m.role+']\n'+messageText(m)).join('\n\n');
    const adjacent=index===0?1:index-1;
    compare.disabled=!messages.length||!entries[adjacent]?.call?.attrs.body?.messages?.length;
    compare.setAttribute('aria-pressed',String(comparing));
    copyAll.disabled=download.disabled=!messages.length;
    copyAll.onclick=()=>copy(full);
    download.onclick=()=>{
      const link=el('a'), url=URL.createObjectURL(new Blob([full],{type:'text/plain;charset=utf-8'}));
      link.download='LLM2-'+solveId+'-'+(index+1)+'.txt';
      link.href=url;
      link.click();
      setTimeout(()=>URL.revokeObjectURL(url),30000);
    };
    status.textContent='';
    meta.textContent=requestSummary(index,messages);
    panel.replaceChildren();
    panel.scrollTop=0;
    tabs.forEach((tab,i)=>{
      tab.setAttribute('aria-selected',String(activeTab===i&&!comparing));
      tab.tabIndex=activeTab===i?0:-1;
    });
    panel.setAttribute('aria-labelledby',comparing?compare.id:tabs[activeTab].id);
    if(comparing){
      const from=Math.min(index,adjacent), to=from+1;
      panel.append(el('b','第 '+(from+1)+' 次 → 第 '+(to+1)+' 次'),
        window.promptDiff(entries[from].call,entries[to].call));
    }else if(activeTab===1)showLayers(attrs);
    else if(!body)panel.append(el('p','未找到对应的实际请求。'));
    else if(activeTab===2)showParams(call);
    else if(activeTab===3)panel.append(el('pre',json(body)));
    else if(messages.length)showMessages(messages);
    else panel.append(el('p','未记录实际请求消息。'));
  }
  const tabs=['完整提示词','分层编排','模型参数','原始请求'].map((title,i)=>{
    const tab=btn(title,()=>{activeTab=i;comparing=false;render()},'text');
    tab.id='promptTab'+i;
    tab.setAttribute('role','tab');
    tab.setAttribute('aria-controls',panel.id);
    tabList.append(tab);
    return tab;
  });
  tabList.onkeydown=e=>{
    const n=tabs.length;
    const i={ArrowRight:(activeTab+1)%n,ArrowLeft:(activeTab+n-1)%n,Home:0,End:n-1}[e.key];
    if(Number.isInteger(i)){e.preventDefault();tabs[i].focus();tabs[i].click()}
  };
  function open(data,selected){
    entries=requests(data.spans);
    solveId=data.solve_id;
    select.replaceChildren(...entries.map(({call,compile},i)=>new Option(
      '第 '+(i+1)+' 次 · '+(call?.attrs.body?.model||'未记录')+
      (compile.attrs?.retry_reason?' · '+compile.attrs.retry_reason:''),String(i))));
    select.selectedIndex=entries.findIndex(item=>item.compile===selected);
    activeTab=0;
    comparing=false;
    render();
    dialog.showModal();
  }
  function close(){
    if(dialog.open)dialog.close();
    entries=[];
    panel.replaceChildren();
    meta.textContent=status.textContent=solveId='';
    select.replaceChildren();
    download.onclick=copyAll.onclick=null;
  }
  dialog.oncancel=close;
  $('promptClose').onclick=close;
  compare.onclick=()=>{comparing=!comparing;render()};
  select.onchange=()=>{comparing=false;render()};
  return {open,close};
})();
