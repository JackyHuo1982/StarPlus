let db,preview,active;
const ttl=86400000;
function store(){
 return db??=new Promise((ok,no)=>{
 const req=indexedDB.open('sp-recent-108',1);
 req.onupgradeneeded=()=>req.result.createObjectStore('jobs',{keyPath:'id'});
 req.onsuccess=()=>ok(req.result);req.onerror=no;
 });
}
async function op(method,value){
 const d=await store();
 return new Promise((ok,no)=>{
 const tx=d.transaction('jobs',method==='getAll'?'readonly':'readwrite');
 const s=tx.objectStore('jobs'),r=method==='getAll'?s.getAll():s[method](value);
 tx.oncomplete=()=>ok(r.result);tx.onabort=no;
 });
}
function forget(id){op('delete',id).catch(()=>{});op('delete','image:'+id).catch(()=>{})}
async function recent(){
 const values=await op('getAll'),images=new Map(values.filter(t=>t.blob).map(t=>[t.id,t.blob]));const all=values.filter(t=>!t.blob).map(t=>({...t,image:images.get('image:'+t.id)})).sort((a,b)=>b.at-a.at);
 return all.filter((v,i)=>{if(i>=30||Date.now()-v.at>ttl){forget(v.id);return false}return true});
}
function save(t,select=false){
 if(!t)return;
 if(select){active=t.id;try{sessionStorage.setItem('sp-most-recent',active)}catch{}}
 const {image,...record}=t;
 if(image&&select)op('put',{id:'image:'+t.id,blob:image}).catch(()=>{});
 op('put',record).catch(()=>{document.getElementById('recentWork').title='本机无法保存恢复记录'});
}
export const tasks={
 preview(image,mode){preview='preview'+Date.now();save({id:preview,image,mode,at:Date.now()},true)},
 begin(url,body,r,paper){
 if(!r.task){
 const q=paper?.selected;
 r.task={id:body.request_id,at:Date.now(),url,body,image:r.localImage,parent:paper?.task?.id,q:q?.id,key:JSON.stringify(q?.regions)};
 if(r.localImage&&preview&&!q){forget(preview);preview=null}
 }
 save(r.task,true);setTimeout(()=>recent().catch(()=>{}),1000);
 },
 update(r){
 if(!r.task)return;
 save(Object.assign(r.task,{sid:r.solveId,rev:r.revision,mastered:[...r.mastered],title:r.stemMd?.slice(0,46),status:r.status,...r.page&&{boxes:r.page.questions}}));
 },
 savePage(t,boxes){if(t){t.boxes=boxes;save(t)}},
 async restoreOnReload(open,toast){
 try{
 const list=await recent(),t=list.find(v=>v.id===sessionStorage.getItem('sp-most-recent'));
 if(t&&!active&&performance.getEntriesByType('navigation')[0]?.type==='reload'&&t.body&&t.status!=='completed'&&!location.hash){
 if(t.sid||t.boxes)await open(t,list,false);
 else toast('最近任务中可继续检查上次上传');
 }
 }catch{}
 },
 async show(open,toast){
 try{
 const list=await recent();
 const d=document.createElement('dialog');d.className='recent-sp';
 d.innerHTML='<header><b>最近任务</b><button class="btn btn-sm">关闭</button></header><p>本机浏览器保留最近 24 小时内的 30 项任务。清除本机记录不删除错题和学习数据。</p>';
 d.querySelector('button').onclick=()=>d.close();
 d.onclose=()=>d.remove();
 if(!list.length)d.append('暂无任务');
 for(const v of list){
 const row=document.createElement('article'),title=document.createElement('span');
 const status=v.boxes?'整卷识题':!v.body?'待确认':({completed:'已完成',failed:'失败',cancelled:'已取消',needs_confirmation:'待核对'})[v.status]||'待恢复';
 title.textContent=new Date(v.at).toLocaleTimeString()+' · '+status+'　'+(v.title||'图片');row.append(title);
 function button(label,fn){const b=document.createElement('button');b.className='btn btn-sm';b.textContent=label;b.onclick=fn;row.append(b)}
 async function go(retry){d.close();try{await open(v,list,retry)}catch{toast('恢复失败，请检查连接或单独重试','error')}}
 button('打开',()=>go(false));
 if(v.body&&!v.boxes&&v.status!=='completed')button('重试',()=>{if(confirm('重新提交会再次调用模型。建议先打开查看原任务，确认重新提交？'))go(true)});
 button('移除',()=>{forget(v.id);row.remove()});
 d.append(row);
 }
 document.body.append(d);d.showModal();
 }catch{toast('当前浏览器无法读取本地任务记录','error')}
 }
};
