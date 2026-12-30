export function backups(token,signal){
 if(signal.aborted)return;
 const host=document.querySelector('#tab-archives');
 host.innerHTML='<div class="sp-archive"><h2>数据与备份</h2><p>仅在本机处理。所有备份均需设置独立密码，遗失后无法找回。仅完整备份包含模型与语音密钥，不包含家长管理码。</p><label>备份密码 <input type="password" autocomplete="new-password" minlength="10" maxlength="200" placeholder="至少 10 位"></label><hr><h3>导出加密文件</h3><select><option value="study">个人学习记录与错题</option><option value="book">错题本</option><option value="bank">公共题库与知识图谱</option><option value="full">完整备份（含配置及密钥）</option></select> <button class="btn btn-primary">下载备份</button><hr><h3>合并恢复</h3><p>请仅导入可信文件。按记录 ID 与唯一键查重，冲突时保留本机记录。跨机器请先导入题库。文件最大 384 MB。</p><input type="file" accept=".spbk"><button class="btn">预览</button> <button class="btn btn-primary" disabled>确认合并</button><p role="status"></p></div>';
 const [pwd,file]=host.querySelectorAll('input'),[download,preview,apply]=host.querySelectorAll('button'),kind=host.querySelector('select'),status=host.querySelector('[role=status]');
 file.onchange=pwd.oninput=()=>{apply.disabled=true;status.textContent=''};
 signal.addEventListener('abort',()=>host.replaceChildren(),{once:true});
 async function send(exporting,commit=false){
 if(pwd.value.length<10||(!exporting&&!file.files.length)){status.textContent='请输入至少 10 位密码并检查文件选择';return}
 const data=new FormData();data.append('password',pwd.value);
 if(exporting)data.append('kind',kind.value);
 else{data.append('file',file.files[0]);data.append('apply',String(commit))}
 for(const b of [download,preview,apply,file,pwd,kind])b.disabled=true;
 status.textContent='正在处理，请稍候…';
 try{
 const r=await fetch('/api/admin/archives/'+(exporting?'export':'restore'),{method:'POST',body:data,headers:{'X-Admin-Token':token()},signal});
 if(!r.ok)throw Error((await r.json()).detail||'操作失败');
 if(exporting){
 const link=document.createElement('a');link.href=URL.createObjectURL(await r.blob());link.download='StarPlus-'+kind.value+'-'+Date.now()+'.spbk';link.click();setTimeout(()=>URL.revokeObjectURL(link.href),30000);
 status.textContent='已生成加密备份，请妥善保存密码。';
 }else{
 const j=await r.json(),rows=Object.values(j.counts),n=rows.reduce((s,v)=>s+v[0],0),all=rows.reduce((s,v)=>s+v[1],0);
 status.textContent=(commit?'已合并':'预览')+' · 新增 '+n+' 条，保留本机重复记录 '+(all-n)+' 条，补充媒体 '+j.media+' 个。'+(j.kind==='full'?'包含模型及语音配置。':'')+(commit?'请刷新页面。':'');
 apply.disabled=commit;
 }
 }catch(e){status.textContent=e.message}finally{for(const b of [download,preview,file,pwd,kind])b.disabled=false}
 }
 download.onclick=()=>send(true);preview.onclick=()=>send(false);apply.onclick=()=>send(false,true);
}
