(()=>{
  const dialog=$('reviewDialog'),list=$('reviewList'),detail=$('reviewDetail'),status=$('reviewStatus');
  const names={pending:'待审核',published:'已发布',linked:'已关联',rejected:'已退回',all:'全部投稿'};
  for(const [key,label] of Object.entries(names))status.add(new Option(label,key));
  let page=1,version=0;
  const urls=[];
  function clear(){
    version++;
    urls.splice(0).forEach(url=>URL.revokeObjectURL(url));
    detail.replaceChildren();
    $('reviewError').textContent='';
    dialog.scrollTop=0;
  }
  dialog.onclose=clear;
  $('reviewClose').onclick=()=>dialog.close();
  function error(e){
    $('reviewError').textContent=e.message;
    $('reviewError').scrollIntoView({block:'nearest'});
  }
  async function inbox(message=''){
    clear();
    const ticket=version,rows=$('reviewRows'),pages=$('reviewPages');
    list.hidden=false;detail.hidden=true;
    rows.textContent='正在读取投稿…';pages.replaceChildren();
    try{
      const data=await call('submissions?status='+status.value+'&page='+page);
      if(ticket!==version)return;
      if(page>1&&!data.items.length){page--;return inbox(message)}
      rows.textContent=message;
      if(!data.items.length)rows.append(el('p','暂无符合条件的投稿。'));
      for(const q of data.items){
        const row=el('article');
        row.append(el('small',[names[q.status],q.subject,q.question_type].join(' · ')),
          el('p',q.stem.slice(0,160)),btn(q.status==='pending'?'审核':'查看',()=>open(q.id)));
        rows.append(row);
      }
      if(page>1)pages.append(btn('上一页',()=>{page--;inbox()}));
      pages.append(el('small','第 '+page+' 页 · 共 '+data.total+' 条'));
      if(page*20<data.total)pages.append(btn('下一页',()=>{page++;inbox()}));
    }catch(e){if(ticket===version){rows.replaceChildren();error(e)}}
  }
  $('reviewInbox').onclick=()=>{page=1;status.value='pending';dialog.showModal();inbox()};
  status.onchange=()=>{page=1;inbox()};
  async function open(id){
    clear();
    const ticket=version,path='submissions/'+encodeURIComponent(id);
    list.hidden=true;detail.hidden=false;
    detail.append(btn('‹  返回投稿列表',()=>inbox(),'text'),el('p','正在查找相似题…'));
    try{
      const [q,graph]=await Promise.all([call(path),call('graph')]);
      if(ticket!==version)return;
      detail.lastChild.remove();
      const editable=q.status==='pending',form=el('fieldset');
      form.disabled=!editable;
      const stageName={primary:'小学',junior_high:'初中',high_school:'高中'}[q.school_stage];
      detail.append(el('h3',names[q.status]+' · '+(stageName||'')+q.subject),form);
      if(!editable)form.append(el('p','以下为学生投稿原稿。公开版本请在题库中查看。'));
      if(q.reason)form.append(el('p',q.reason));
      if(q.question_id)form.append(el('p','公共题目编号 '+q.question_id));
      const field=(title,value,tag='textarea',parent=form)=>{
        const label=el('label',title),control=el(tag);
        if(tag==='textarea')control.rows=3;
        control.value=value??'';label.append(control);parent.append(label);return control;
      };
      const row=el('div',null,'pair triple');
      form.append(row);
      function select(label,src,value){
        const input=field(label,'','select',row);
        input.add(new Option('请选择',''));
        for(const opt of $(src).options)input.add(opt.cloneNode(true));
        input.value=value||'';return input;
      }
      const subject=select('学科','qSubject',q.subject),grade=select('年级','qGrade',q.grade),
        difficulty=select('难度','difficulty',q.difficulty);
      grade.id='reviewGrade';
      const type=field('题型',q.question_type,'input'),stem=field('题干',q.stem);
      stem.closest('label').hidden=!!q.solution.parts;
      const images=[];
      if(q.media_urls.length)form.append(el('p','仅勾选解题必需的图片。请确认题干与所选图片不含个人信息。'));
      q.media_urls.forEach((url,i)=>{
        const label=el('label',null,'check'),box=el('input'),img=el('img');
        box.type='checkbox';box.disabled=true;
        images.push(box);img.alt='正在加载…';
        label.append(box,el('span',i?'配图 '+i:'原图'));form.append(label,img);
        if(url!=='/api/admin/'+path+'/images/'+i)return;
        fetch(url,{headers:{'X-Admin':adminCode,'X-StarPlus':'1'},redirect:'error'}).then(res=>{
          if(!res.ok)throw Error();return res.blob();
        }).then(blob=>{
          if(ticket!==version)return;
          img.onload=()=>{box.disabled=false;box.checked=q.image_indices.includes(i)};
          img.onerror=()=>{img.alt='图片无法显示'};
          img.src=URL.createObjectURL(blob);urls.push(img.src);
        }).catch(()=>{img.alt='图片加载失败，请重新打开投稿'});
      });
      const partBox=el('div');form.append(partBox);
      const multipart=partEditor(partBox,q,graph,()=>({subject:subject.value,grade:Number(grade.value)}));
      let answerFields;
      if(multipart){
        answerFields=()=>{
          const {structured_solution,common_stem,sub_questions,part_codes,stem}=multipart.read();
          return {solution:structured_solution,common_stem,sub_questions,part_codes,stem};
        };
      }else{
        const answer=q.solution,idea=field('解题思路',answer.idea),
          steps=answer.steps.map((s,i)=>field('步骤 '+(i+1),s)),
          result=field('最终答案',answer.answer),pitfalls=answer.pitfalls.map((s,i)=>field('易错点 '+(i+1),s));
        answerFields=()=>({solution:{idea:idea.value.trim(),steps:steps.map(x=>x.value.trim()),
          answer:result.value.trim(),pitfalls:pitfalls.map(x=>x.value.trim())}});
      }
      const search=field('关联考点 · 搜索名称或编码','','input'),points=el('div',null,'choices');
      points.id='reviewPoints';form.append(points);
      const stage=g=>g<=6?1:g<=9?2:3;
      function choices(){
        multipart?.update();
        points.replaceChildren();
        for(const p of graph.points){
          if(!grade.value||subject.value!==p.subject||stage(grade.value)!==stage(p.grade))continue;
          const label=el('label',null,'check'),box=el('input');
          box.type='checkbox';box.value=p.code;box.checked=q.codes.includes(p.code);
          label.append(box,el('span',p.name+' · '+p.code));
          points.append(label);
        }
        if(!points.children.length)points.textContent='请核对年级与学科，确认本学段已有公开考点。';
        search.value='';
      }
      search.oninput=()=>{for(const label of points.children)label.hidden=!label.textContent.includes(search.value.trim())};
      grade.onchange=subject.onchange=choices;choices();
      if(!editable)return;
      async function act(action,body){
        if(form.disabled)return;
        form.disabled=true;
        try{
          const response=await call(path+'/'+action,body);
          if(action==='publish')$('refreshBank').click();
          if(ticket===version)await inbox(names[response.status]||'审核完成');
        }catch(e){if(ticket===version){error(e);form.disabled=false}}
      }
      if(q.candidates.length)form.append(el('h3','相似题 · 核对一致后可直接关联'));
      for(const c of q.candidates){
        const article=el('article');
        if(c.shared_parts?.length)article.append(el('p','相同小问 '+c.shared_parts.join('、')+'，请核对公共题干与全部小问。'));
        article.append(el('small',(c.method==='semantic'?'语义':'文本')+'相似度 '+Math.round(c.score*100)+'%'),
          el('p',c.stem),el('p','答案　'+c.answer));
        for(const src of c.media_urls||[]){
          if(!src.startsWith('/api/illustrations/'))continue;
          const image=el('img');image.src=src;article.append(image);
        }
        article.append(btn('关联此题',()=>{if(confirm('确认是同一道题？关联后不会新增公共题目。'))act('link',{question_id:c.id})}));
        form.append(article);
      }
      const publish=btn('审核通过并发布',()=>act('publish',{
        grade:Number(grade.value),subject:subject.value,difficulty:Number(difficulty.value),
        question_type:type.value.trim(),stem:stem.value.trim(),
        image_indices:images.flatMap((box,i)=>box.checked?[i]:[]),
        codes:[...points.querySelectorAll('input:checked')].map(x=>x.value),
        ...answerFields()
      }),'primary');
      publish.id='reviewPublish';form.append(publish);
      const reason=field('退回原因（仅退回时填写）','');
      reason.maxLength=500;
      form.append(btn('退回投稿',()=>act('reject',{reason:reason.value.trim()})));
    }catch(e){if(ticket===version)error(e)}
  }
})();
