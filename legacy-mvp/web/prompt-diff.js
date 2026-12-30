(() => {
  function append(parent,tag,text) {
    const node=document.createElement(tag);
    if(text!=null) node.textContent=text;
    parent.append(node);
    return node;
  }
  function stats(span) {
    const a=span.attrs,b=a.body,u=a.usage||{},d=u.completion_tokens_details||{};
    const {messages,...options}=b;
    return {'模型':b.model,'推理强度':b.reasoning_effort,'温度':b.temperature,'输出上限':b.max_tokens,
      '耗时 (ms)':span.end_ms==null?null:Math.round(span.end_ms-span.start_ms),
      '输入 Token':u.prompt_tokens,'输出 Token':u.completion_tokens,'推理 Token':d.reasoning_tokens,
      '正文 Token':d.text_tokens,'HTTP':a.http_status,'结束原因':a.finish_reason,'异常':a.error_kind,
      ...Object.fromEntries(Object.entries(options).filter(([k])=>!['model','reasoning_effort','temperature','max_tokens'].includes(k))
        .map(([k,v])=>[k,JSON.stringify(v)]))};
  }
  function lines(span) {
    return span.attrs.body.messages.flatMap(m=>{
      const chunks=Array.isArray(m.content)?m.content:[m.content];
      return ['【'+m.role+'】',...chunks.flatMap(c=>(typeof c==='string'?c:c?.text??JSON.stringify(c)).split('\n'))];
    });
  }
  // Bound work for unusually long transcriptions. Preserve exact changed lines.
  function changes(a,b,emit) {
    let i=0,n=a.length,m=b.length;
    while(i<n&&i<m&&a[i]===b[i]) i++;
    while(i<n&&i<m&&a[n-1]===b[m-1]) { n--; m--; }
    if(i===n&&i===m) return false;
    if((n-i+1)*(m-i+1)>250000||Math.max(n-i,m-i)>3000) {
      emit('del',a.slice(i,n).join('\n'));
      emit('ins',b.slice(i,m).join('\n'));
      return true;
    }
    const k=i,dp=Array.from({length:n+1-k},()=>new Uint16Array(m+1-k));
    for(let x=n-k-1;x>=0;x--) for(let y=m-k-1;y>=0;y--)
      dp[x][y]=a[x+k]===b[y+k]?1+dp[x+1][y+1]:Math.max(dp[x+1][y],dp[x][y+1]);
    let j=k;
    while(i<n||j<m) {
      if(i<n&&j<m&&a[i]===b[j]) { i++;j++; }
      else if(j===m||(i<n&&dp[i+1-k][j-k]>=dp[i-k][j+1-k])) emit('del',a[i++]);
      else emit('ins',b[j++]);
    }
    return true;
  }
  window.promptDiff=(before,after)=>{
    const root=document.createElement('section');
    root.className='promptDiff';
    const table=append(root,'table'),head=append(table,'tr');
    for(const t of ['调用对比','上一次','本次']) append(head,'th',t);
    const prev=stats(before),next=stats(after);
    for(const k of Object.keys({...prev,...next})) {
      if(prev[k]==null&&next[k]==null||prev[k]===next[k]&&['response_format','stream_options'].includes(k)) continue;
      const row=append(table,'tr');
      append(row,'th',k);
      for(const v of [prev[k],next[k]]) append(row,'td',v??'—');
    }
    append(root,'h4','提示词变化（− 删除，+ 新增）');
    const out=append(root,'pre');
    if(!changes(lines(before),lines(after),(tag,line)=>{
      out.append(tag==='del'?'− ':'+ ');
      append(out,tag,line);
      out.append('\n');
    })) out.textContent='两次提示词相同';
    return root;
  };
})();
