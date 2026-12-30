(() => {
  const recent=$('traceRecent'), key=$('traceKey'), view=$('traceView'), state=$('traceState');
  const names={
    retry_backoff:'退避等待',crop:'题图裁剪',
    request_ready:'接入与校验',lookup:'题库匹配',image_save:'图片存储',response_parse:'解析模型响应',
    completed_answer:'完整解答就绪',final_event:'末帧入队',client:'前端计时',
    configuration:'配置读取',queue:'解题排队',perception:'图像感知',image_preprocess:'图片预处理',
    solve:'求解分支',search:'考点召回分支',embedding:'生成查询向量',vector_search:'向量检索',
    prompt_compile:'提示词编排',graph_evidence:'图像投影定位',solver_attempt:'求解尝试',verification:'答案核验',model_wait:'模型池等待',
    model_call:'模型请求',backoff:'退避等待',first_visible:'首段可见正文',
    first_reasoning:'首个推理片段',headers:'响应头',first_packet:'首包',first_content:'首个正文片段'
  };
  const roles={vision:'识图',coach:'文字求解',diagram:'图文求解',embedding:'向量'};
  const states={solved:'已完成',failed:'失败',unavailable:'未解出',cancelled:'已取消',running:'进行中',
    needs_confirmation:'待核对',invalid:'无效',non_question:'非试题'};
  const ms=n=>Number.isFinite(n)?(n>=1000?(n/1000).toFixed(3)+' 秒':+n.toFixed(3)+' ms'):'—';
  const label=item=>[new Date(item.created*1000).toLocaleString('zh-CN'),item.subject,
    item.question_type,states[item.status]||item.status,ms(item.duration_ms)].filter(Boolean).join(' · ');
  const roleOf=a=>roles[a.role]||a.role||'';
  const json=data=>el('pre',JSON.stringify(data,null,2));
  const mathScopes=new Map(Object.entries({
    coplanar:'直线与平面',pyramid_angle:'棱锥二面角',cube_region:'正方体区域面积',asymptote:'渐近线',focus:'圆锥曲线焦点',polynomial_extremum:'函数极值',parabola:'抛物线及焦点',math:'数学验算',linear:'一次方程',quadratic:'二次方程',polynomial:'多项式方程',radical:'根式方程',
    rational:'分式方程',inequality:'不等式',arithmetic:'算术运算',simplify:'代数化简',domain:'定义域',
    function_value:'函数值',derivative:'导数',mean:'平均数',variance:'方差',stdev:'标准差'
  }));
  const ruleScopes=new Map(Object.entries({
    vector_arithmetic:'向量分量运算',dihedral:'二面角定向',linear_steps:'线性移项',word_count:'作文字数',clock_interval:'时间差',review:'解题内容规则',choice_consistency:'选项与末步',choice_value:'选项与数值',
    numeric_consistency:'末步与答案数值',statement_consistency:'命题判断与汇总',
    unit_dimension:'单位量纲',conservation:'反应式守恒',atom_balance:'原子守恒',
    charge_balance:'电荷守恒',stem_integrity:'题干完整性'
  }));
  const outcomes=new Map(Object.entries({
    failed:'发现矛盾',partial:'仅完成部分检查',unsupported:'不支持该项',inconclusive:'无法确定',
    timeout:'验算超时',skipped:'未执行',unavailable:'暂不可用'
  }));
  function verdict(result,isMath){
    if(result==='passed')return isMath?'数学验算通过':'规则未发现矛盾';
    return outcomes.get(result)||'结果未记录';
  }
  function verificationTitle(a){
    const title=a.kind==='local'?'本地核验':a.kind==='review'?'内容规则检查':a.kind==='math'?'数学验算':'答案核验';
    return [title,a.part_id&&'小问 '+a.part_id].filter(Boolean).join(' · ');
  }
  function verificationDetail(box,a){
    const checks=Array.isArray(a.checks)?a.checks.filter(c=>c&&typeof c==='object'):[];
    const math=a.kind==='math'||checks.some(c=>mathScopes.has(c.scope)&&c.result==='passed');
    box.append(el('b',verdict(a.result,math)+(a.corrected===true?' · 已纠正':'')),
      el('p','结果仅适用于已检查的项目，不代表整题推理正确。','sub'));
    for(const c of checks){
      const label=mathScopes.get(c.scope)||ruleScopes.get(c.scope)||'其他检查';
      box.append(el('p',label+' · '+verdict(c.result,mathScopes.has(c.scope))));
      if(typeof c.reason==='string'&&c.reason)box.append(el('p',c.reason,'sub'));
    }
    if(!checks.length&&typeof a.reason==='string')box.append(el('p',a.reason,'sub'));
  }
  function line(span,total,box,data){
    const row=el('div',null,'traceLine'), attrs=span.attrs||{};
    const title=span.name==='verification'?verificationTitle(attrs):[names[span.name]||span.name,roleOf(attrs)].filter(Boolean).join(' · ');
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
    const rect=document.createElementNS(svg.namespaceURI,'rect');
    const left=100*span.start_ms/total;
    const width=Math.max(.6,100*(span.end_ms-span.start_ms)/total);
    rect.setAttribute('x',Math.min(left,99.4)+'%');
    rect.setAttribute('width',width+'%');
    rect.setAttribute('height','100%');
    rect.setAttribute('fill',attrs.error_kind||attrs.exception||attrs.result==='failed'?'#b34e16':/search|embedding/.test(span.name+attrs.role)?'#008479':'#4662da');
    svg.append(rect);
    svg.setAttribute('aria-hidden','true');
    const caption=box&&(span.name==='model_call'||span.name==='verification')?btn(title,()=>{
      box.open=true;
      box.querySelector('summary').focus({preventScroll:true});
      box.scrollIntoView({block:'center'});
    },'text'):el('span',title);
    caption.append(el('small','　+'+ms(span.start_ms)));
    if(span.name==='prompt_compile'){
      const open=btn('查看完整提示词',()=>PromptDetail.open(data,span),'text promptOpen');
      open.setAttribute('aria-haspopup','dialog');
      caption.append(open);
    }
    row.append(caption,svg,el('span',ms(span.end_ms-span.start_ms)));
    return row;
  }
  function detail(span,index){
    const box=el('details'), a=span.attrs||{}, {body,usage,...other}=a;
    const stage=span.name==='verification'?verificationTitle(a):names[span.name]||span.name;
    const title=[stage,roleOf(a),body?.model,a.error_kind,
      '+'+ms(span.start_ms),ms(span.end_ms-span.start_ms)].filter(Boolean).join(' · ');
    box.append(el('summary',(index+1)+'　'+title));
    if(a.retry_reason)box.append(el('p','重试原因　'+a.retry_reason));
    if(span.marks){
      for(const [name,stamp] of Object.entries(span.marks)){
        box.append(el('p',(names[name]||name)+'　+'+ms(stamp)+'　距本段开始 '+ms(stamp-span.start_ms)));
      }
    }
    if(span.name==='verification')verificationDetail(box,a);
    else if(Object.keys(other).length)box.append(json(other));
    if(span.name==='model_call'){
      box.append(el('b','服务商返回用量'),usage?json(usage):el('p','本次未记录用量'));
      if(Array.isArray(body?.messages)){
        for(const msg of body.messages){
          box.append(el('b',String(msg.role)+' 消息'));
          const parts=Array.isArray(msg.content)?msg.content:[msg.content];
          for(const part of parts){
            const text=typeof part==='string'?part:part?.text;
            if(text)box.append(el('pre',text));
          }
        }
      }
      box.append(el('b','请求正文（图片已脱敏）'),body?json(body):el('p','本次未记录正文'));
    }
    return box;
  }
  function render(data){
    const spans=[...data.spans].sort((a,b)=>a.start_ms-b.start_ms);
    const total=Math.max(1,data.duration_ms||0,...spans.map(s=>s.end_ms));
    view.replaceChildren(el('h3',label(data)),el('small',data.solve_id+' · 模型请求 '+data.attempts+' 次'),
       el('p','横条按整题时间定位，重叠和嵌套阶段不重复累加。蓝色为解题，绿色为检索，橙色为异常。','sub'));
    if(data.client){
      view.append(el('h3','学生端计时'),el('p','图片处理单列，其余时间从发起请求算起，来自浏览器上报。','sub'));
      const labels={photo_prepare:'图片处理',first_event:'首次事件',perception:'收到题干',first_content:'首段显示',complete_answer:'完整答案',stream_end:'结束接收'};
      view.append(el('p',Object.entries(labels).filter(([k])=>data.client[k]!=null).map(([k,v])=>v+' '+ms(data.client[k])).join(' · ')));
    }
    const boxes=[];
    for(const span of spans){
      const box=span.name==='model_call'||Object.keys(span.attrs||{}).length||Object.keys(span.marks||{}).length
        ?detail(span,boxes.length):null;
      if(box)boxes.push(box);
      view.append(line(span,total,box,data));
    }
    if(!spans.length)view.append(el('p','本题暂无阶段记录。'));
    else{
      view.append(el('h3','请求与阶段详情','gap'),
        el('p','展开查看实际提示词、调用参数和重试原因。正文等待包含网络和服务端处理，不能单独代表模型推理耗时。','sub'));
      view.append(...boxes);
    }
    view.hidden=false;
  }
  let pending;
  function clear(){
    PromptDetail.close();
    pending?.abort();
    view.hidden=true;
    view.replaceChildren();
    state.textContent='';
  }
  async function load(id){
    clear();
    if(id&&!/^[a-zA-Z0-9_-]{1,96}$/.test(id)){state.textContent='请检查解题 ID。';return}
    const controller=pending=new AbortController();
    state.textContent='正在读取…';
    const timer=setTimeout(()=>controller.abort(),12000);
    try{
      const data=await api('admin/traces'+(id?'/'+encodeURIComponent(id):'?limit=30'),null,'GET',controller.signal);
      if(pending!==controller||controller.signal.aborted)return;
      state.textContent='';
      if(id)render(data);
      else{
        recent.replaceChildren(new Option(data.items.length?'选择最近解题记录':'暂无记录',''));
        for(const item of data.items)recent.add(new Option(label(item)+' · '+item.solve_id.slice(-8),item.solve_id));
      }
    }catch{
      if(pending===controller)state.textContent='暂时无法读取记录，请检查解题 ID、记录有效期和管理权限。';
    }finally{clearTimeout(timer)}
  }
  recent.onchange=()=>{key.value=recent.value;recent.value?load(recent.value):clear()};
  $('traceLookup').onsubmit=e=>{e.preventDefault();recent.value='';load(key.value.trim())};
  $('traceRefresh').onclick=()=>{key.value='';load()};
  $('tabs').addEventListener('click',()=>{
    clear();pending=null;
    key.value='';
    recent.replaceChildren();
    if(!$('monitor').hidden)load();
  });
})();
