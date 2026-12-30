(() => {
  const panel=$('users'),tab=document.querySelector('[data-tab="users"]');
  if(!panel||!tab)return;
  const refresh=task(async()=>{
    const [rows,feedback,health]=await Promise.all(['students','feedback','index'].map(s=>api('admin/'+s)));
    const top=el('div',null,'lead'),list=el('div',null,'card'),notes=el('div',null,'card');
    top.append(el('h1','学生账号'),btn('刷新',refresh));
    list.append(el('h2','学生 · '+rows.length));
    for(const s of rows){
      const row=el('div',null,'record');
      row.append(el('div',s.username+'　·　'+s.grade+'年级'),el('small',s.enabled?'可登录':'已冻结'),
        btn(s.enabled?'冻结账号':'恢复账号',task(async()=>{
          if(!confirm('确认变更此学生的登录权限？'))return;
          await api('admin/students/'+s.id,{enabled:!s.enabled});await refresh();
        })));
      list.append(row);
    }
    notes.append(el('h2','学生反馈 · '+feedback.length));
    for(const f of feedback){
      const item=el('div',null,'record'), content=el('div');
      content.append(el('strong',f.category),el('p',f.note),el('small',f.stem||'题目已过期'));
      item.append(content,f.closed?el('small','已处理'):btn('标为已处理',task(async()=>{
        await api('admin/feedback/'+f.id,{});await refresh();
      })));
      notes.append(item);
    }
    const idx=el('div',null,'card');
    idx.append(el('h2','检索服务'),el('p',[health.backend,health.source,'考点 '+health.points,'题目 '+health.questions,'待同步 '+health.pending,health.error].join('　'),'sub'),
      btn('同步索引',task(async()=>{await api('admin/index/sync',{});await refresh()})),
      btn('重建索引',task(async()=>{if(confirm('重新生成检索副本？')){await api('admin/index/rebuild',{});await refresh()}}),'text'));
    panel.replaceChildren(top,list,notes,idx);
  });
  tab.addEventListener('click',()=>refresh());
})();
