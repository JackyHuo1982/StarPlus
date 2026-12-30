(() => {
  const panel=$('monitor'), button=$('reloadLoad'), status=$('loadStatus');
  const roles={vision:'图片识别',coach:'文字求解',diagram:'图文求解',embedding:'考点向量'};
  const active=()=>!panel.hidden&&!document.hidden&&!$('dashboard').hidden;
  const pair=(a,b)=>a.toLocaleString()+' / '+b.toLocaleString();
  function metric(label,value,warning=false){
    const node=el('div',null,'card');
    node.append(el('small',label),el('strong',value,warning?'load-warning':''));
    return node;
  }
  function render({queue:q,minute:m,models}){
    const done=m.solved+m.failed;
    $('loadCards').replaceChildren(
      metric('正在解题',pair(q.active,q.capacity),q.active>=q.capacity),
      metric('正在排队',pair(q.queued,q.queue_limit),q.queued>0),
      metric('平均排队 · 近 60 秒',m.mean_wait_ms==null?'—':m.mean_wait_ms+' ms'),
      metric('开始解题 · 近 60 秒',m.started),
      metric('完成 / 失败 · 近 60 秒',pair(m.solved,m.failed),m.failed>0),
      metric('失败率 · 不含取消及拒绝',done?(100*m.failed/done).toFixed(1)+'%':'—',m.failed>0),
      metric('拒绝 · 近 60 秒',m.rejected,m.rejected>0),
      metric('取消 · 近 60 秒',m.cancelled));
    $('loadModels').replaceChildren(...Object.entries(roles).map(([key,name])=>{
      const pool=models[key], card=el('article',null,'card');
      card.append(el('h3',name));
      const fields=[['并发',pair(pool.active,pool.limit)],['等待',pool.waiting],
        ['请求数',pair(pool.requests,pool.rpm)],['预留 Token',pair(pool.tokens,pool.tpm)],
        ['错误 / 重试 / 拒绝',[pool.errors,pool.retries,pool.rejected].join(' / ')]];
      for(const [label,value] of fields){
        const row=el('div');
        row.append(el('small',label),el('span',value));
        card.append(row);
      }
      return card;
    }));
    status.textContent=(q.distributed?'Redis 共享调度':'本进程调度')+' · 每 5 秒刷新 · '
      +new Date().toLocaleTimeString()+(m.partial?' · 近一分钟部分统计丢失':'');
  }
  let request;
  async function refresh(){
    if(!active()||request)return;
    request=new AbortController();
    button.disabled=true;
    const watchdog=setTimeout(()=>request?.abort(),8000);
    try{
      const data=await api('admin/load',null,'GET',request.signal);
      if(active())render(data);
    }catch{
      if(active())status.textContent='暂时无法刷新，请稍后重试。已有数据可能过期。';
    }finally{
      clearTimeout(watchdog);
      button.disabled=false;
      request=null;
    }
  }
  let interval;
  function update(){
    clearInterval(interval);
    if(active()){
      refresh();
      interval=setInterval(refresh,5000);
    }else request?.abort();
  }
  button.onclick=refresh;
  $('tabs').addEventListener('click',update);
  document.addEventListener('visibilitychange',update);
})();
