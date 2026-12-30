(() => {
  const slot=$('account');
  if(!slot)return;
  const d=el('dialog'), form=el('form');
  const field=(name,type,label)=>{
    const l=el('label',label), i=el('input');
    i.type=type;i.name=name;i.required=true;i.autocomplete=name==='password'?'current-password':'username';
    l.append(i);form.append(l);return i;
  };
  form.append(el('h2','学生账号'),el('p','使用昵称，不填写真实姓名。注册前请与监护人确认。','sub'));
  const name=field('username','text','昵称（2–32 个汉字、字母、数字、_ 或 -）');
  const pass=field('password','password','密码（至少 8 位）');
  const grade=el('select');grade.setAttribute('aria-label','年级');
  for(let i=1;i<=12;i++)grade.add(new Option(i+' 年级',i,false,i===7));
  const error=el('p','','error'), row=el('div',null,'row actions');
  const login=btn('登录',null,'primary'), reg=btn('注册并登录',null);
  login.type=reg.type='submit';login.value='login';reg.value='register';
  row.append(login,reg,btn('关闭',()=>d.close(),'text'));form.append(grade,row,error);
  form.onsubmit=async e=>{
    e.preventDefault();
    login.disabled=reg.disabled=true;
    try{
      await api('account/'+e.submitter.value,{username:name.value.trim(),password:pass.value,grade:+grade.value});
      location.reload();
    }catch(x){error.textContent=x.message}finally{login.disabled=reg.disabled=false}
  };
  d.append(form);document.body.append(d);
  task(async()=>{
    const {user,require_login}=await api('me');
    if(user){
      slot.replaceChildren(btn(user.username+' · 退出',task(async()=>{await api('account/logout',{});location.reload()}),'text'));
    }else{
      slot.replaceChildren(btn('登录 / 注册',()=>d.showModal(),'quiet'));
      if(require_login)d.showModal();
    }
  })();
})();
