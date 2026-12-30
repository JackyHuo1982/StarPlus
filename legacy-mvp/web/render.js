// Render an intentionally small, non-HTML dialect. Model and catalog text are untrusted.
const Science=(()=>{
  const svgNS='http://www.w3.org/2000/svg';
  function shape(tag,attrs,text){
    const node=document.createElementNS(svgNS,tag);
    for(const [key,value] of Object.entries(attrs))node.setAttribute(key,String(value));
    if(text!=null)node.textContent=text;
    return node;
  }
  function vector(body){
    if(body.length>16000)throw Error();
    const fragment=DOMPurify.sanitize(body,{
      RETURN_DOM_FRAGMENT:true,ALLOW_DATA_ATTR:false,ALLOW_ARIA_ATTR:false,
      ALLOWED_TAGS:'svg g path line polyline polygon circle ellipse rect text tspan'.split(' '),
      ALLOWED_ATTR:'viewBox width height x y x1 y1 x2 y2 cx cy r rx ry fill stroke stroke-width stroke-dasharray stroke-linecap stroke-linejoin opacity points d font-size text-anchor transform'.split(' ')
    });
    const root=fragment.firstElementChild;
    if(root?.namespaceURI!==svgNS||root.localName!=='svg'||root.querySelectorAll('*').length>220)throw Error();
    for(const node of [root,...root.querySelectorAll('*')]){
      for(const attr of [...node.attributes]){
        if(['fill','stroke'].includes(attr.name)&&!/^(?:#[\da-f]{3,8}|[a-z]{1,24})$/i.test(attr.value))node.removeAttribute(attr.name);
      }
    }
    if(!root.hasAttribute('viewBox')){
      let w=parseFloat(root.getAttribute('width')),h=parseFloat(root.getAttribute('height'));
      root.setAttribute('viewBox','0 0 '+(w>0?w:360)+' '+(h>0?h:220));
    }
    root.removeAttribute('height');root.removeAttribute('width');
    return root;
  }
  // A bounded math grammar. No JavaScript evaluation or property lookup from expressions.
  function expression(source){
    const tokens=String(source).replace(/^y\s*=\s*/i,'').replace(/\s/g,'').match(/\d*\.?\d+|[a-z]+|./gi)||[];
    if(tokens.length>96)throw Error();
    let i=0;
    const unary=new Map(['sin','cos','tan','sqrt','log','abs','exp'].map(k=>[k,Math[k]]));
    function parse(priority=0){
      const t=tokens[i++];
      let a;
      if(t==='-'||t==='+'){
        const b=parse(3);a=x=>t==='-'?-b(x):b(x);
      }else if(t==='('||unary.has(t)){
        if(t!=='('&&tokens[i++]!=='(')throw Error();
        const b=parse();
        if(tokens[i++]!==')')throw Error();
        a=t==='('?b:x=>unary.get(t)(b(x));
      }else if(t==='x')a=x=>x;
      else if(t==='pi')a=()=>Math.PI;
      else if(Number.isFinite(Number(t)))a=()=>Number(t);
      else throw Error();
      while(i<tokens.length){
        const op=tokens[i],p=op==='^'?3:op==='*'||op==='/'?2:op==='+'||op==='-'?1:0;
        if(!p||p<priority)break;
        ++i;
        const left=a,right=parse(op==='^'?p:p+1);
        a=x=>{
          const u=left(x),v=right(x);
          return op==='+'?u+v:op==='-'?u-v:op==='*'?u*v:op==='/'?u/v:Math.pow(u,v);
        };
      }
      return a;
    }
    const f=parse();
    if(i!==tokens.length)throw Error();
    return f;
  }
  function plot(body){
    const config=JSON.parse(body);
    const [l,r]=config.xDomain||config.xAxis?.domain||[-5,5];
    const [b,t]=config.yDomain||config.yAxis?.domain||[-5,5];
    if(![l,r,b,t].every(n=>Number.isFinite(n)&&Math.abs(n)<1e6)||r-l<1e-6||t-b<1e-6)throw Error();
    const X=x=>30+360*(x-l)/(r-l),Y=y=>220-200*(y-b)/(t-b);
    const root=shape('svg',{viewBox:'0 0 420 250'});
    const line=(x1,y1,x2,y2,axis=false)=>root.append(shape('line',{x1,y1,x2,y2,stroke:axis?'#385c54':'#e1e9e4'}));
    const text=(x,y,value)=>root.append(shape('text',{x,y,'text-anchor':'middle','font-size':12,fill:'#24463d'},value));
    for(let j=0;j<=4;j++){
      const x=l+j*(r-l)/4,y=b+j*(t-b)/4;
      line(X(x),20,X(x),220);line(30,Y(y),390,Y(y));
      text(X(x),238,+x.toPrecision(4));text(13,Y(y)+4,+y.toPrecision(4));
    }
    if(l<=0&&r>=0)line(X(0),20,X(0),220,true);
    if(b<=0&&t>=0)line(30,Y(0),390,Y(0),true);
    text(402,218,'x');text(28,13,'y');
    let curves=config.functions||config.data||[config.fn||config.expression];
    if(!Array.isArray(curves))throw Error();
    for(const [idx,s] of curves.slice(0,4).entries()){
      if(!s)continue;
      const f=expression(s.fn||s.expression||s),color=['#127563','#cd7324','#7458a1','#3781af'][idx];
      let d='',last;
      for(let j=0;j<=720;j++){
        const x=l+j*(r-l)/720,y=Y(f(x));
        if(!Number.isFinite(y)||y<20||y>220){last=undefined;continue}
        d+=(last==null||Math.abs(last-y)>120?'M':'L')+X(x).toFixed(2)+' '+y.toFixed(2);
        last=y;
      }
      root.append(shape('path',{d,stroke:color,'stroke-width':2,fill:'none'}));
    }
    for(const p of (config.points||[]).slice(0,30)){
      const [x,y,label]=Array.isArray(p)?p:[p.x,p.y,p.label];
      if(!Number.isFinite(x)||!Number.isFinite(y)||x<l||x>r||y<b||y>t)continue;
      root.append(shape('circle',{cx:X(x),cy:Y(y),r:3.5,fill:'#b85731'}));
      if(label)text(X(x)+8,Y(y)-6,String(label).slice(0,12));
    }
    return root;
  }
  function molecule(body){
    if(body.length>150||!/^[a-zA-Z0-9@+\-\\/.=#$%()[\]:*]+$/.test(body))throw Error();
    const node=shape('svg',{});
    const drawer=new SmilesDrawer.SvgDrawer({width:380,height:180});
    SmilesDrawer.parse(body,tree=>drawer.draw(tree,node,'light'),()=>{throw Error()});
    if(!node.firstElementChild)throw Error();
    // Embedded SVG style selectors otherwise change .sub labels on the surrounding page.
    for(const style of node.querySelectorAll('style')){
      style.textContent=style.textContent.replace(/\.(element|sub|text)\b/g,'.mol-$1');
    }
    for(const atom of node.querySelectorAll('.element,.sub,.text')){
      for(const name of ['element','sub','text'])atom.classList.replace(name,'mol-'+name);
    }
    return node;
  }
  // Legacy notes and streamed follow-ups may not have gone through the
  // current normalizer. Only interpret recognizable, bounded math runs.
  const mathSignal=/\\(?:[dt]?frac|sqrt|sin|cos|tan|log|pi|angle|triangle|perp|parallel|times|cdot|leq?|geq?|infty|alpha|beta|theta|mathrm|sum|lim|int|Delta|pm|ne|boxed)\b|[√₀-₉⁰¹²³⁴-⁹∠△⊥∥≌∽]|[a-zA-Z0-9]\^[{(\d]|(?:^|[=+−\-])\d+\/\d+(?:$|[=+−\-])/;
  function mathSource(text){
    if(!/\\(?:ce|text|textbf|textrm)\s*\{/.test(text)){
      text=text.replace(/([vVaAF])([∥⊥])(′{0,2})(?![A-Za-z])/g,(_,v,d,p)=>v+(d==='∥'?'_{\\parallel}':'_{\\perp}')+"'".repeat(p.length))
        .replace(/e\^[-−](?![\w{])/g,'e^{-}')
        .replace(/[₀-₉]+/g,s=>'_{'+[...s].map(c=>c.charCodeAt(0)-8320).join('')+'}')
        .replace(/[⁰¹²³⁴-⁹]+/g,s=>'^{'+[...s].map(c=>'⁰¹²³⁴⁵⁶⁷⁸⁹'.indexOf(c)).join('')+'}')
        .replace(/√\s*(\d+(?:\.\d+)?|[a-zA-Z]|\{[^{}]+\})/g,'\\sqrt{$1}')
        .replace(/√\s*\(((?:[^()]|\([^()]*\))*)\)/g,'\\sqrt{$1}')
        .replace(/[∠△⊥∥≌∽]/g,c=>({'∠':'\\angle ','△':'\\triangle ','⊥':'\\perp ','∥':'\\parallel ','≌':'\\cong ','∽':'\\sim '})[c])
        .replace(/(?<![a-zA-Z\\])(sin|cos|tan)(?=\\angle|\()/g,'\\$1 ');
    }
    return text;
  }
  function typeset(text,display=false){
    const node=el('span');
    if(text.includes('\\ce{'))node.className=text.length>31?'long-equation':'chem-inline';
    katex.render(text,node,{
      trust:false,throwOnError:true,maxExpand:300,maxSize:10,displayMode:display
    });
    return node;
  }
  function plain(target,text){
    // Treat OCR footnotes as characters, never as untrusted HTML.
    text=text.replace(/<(sup|sub)>([0-9]{1,8}|[①-⑳])<\/\1>/gi,(_,tag,value)=>
      value.replace(/\d/g,n=>(tag.toLowerCase()==='sup'?'⁰¹²³⁴⁵⁶⁷⁸⁹':'₀₁₂₃₄₅₆₇₈₉')[n]));
    const runs=/(?:\\(?:sin|cos|tan|log|angle|triangle|sqrt) +|[a-zA-Z0-9\\{}()[\]^_=+*/×÷·:√₀-₉⁰¹²³⁴-⁹∠△⊥∥≌∽πθαβγ±−\-≤≥≠≈′]|(?<=\d)\.(?=\d))+/gu;
    let pos=0;
    for(const m of text.matchAll(runs)){
      const raw=m[0];
      if(raw.length>512||!(mathSignal.test(raw)||/\\(?:sqrt|[dt]?frac)\d|e\^[-−]$/.test(raw))||/https?:|^\/|\/$/.test(raw))continue;
      if(/√$|\\(?:sqrt|frac|dfrac|tfrac)$/.test(raw))continue;
      let tex=mathSource(raw);
      // Do not infer the scope of ambiguous divisions such as a/b/c.
      tex=tex.replace(/(^|[=+−\-])(\d*(?:\\sqrt\{\d+\})|\d+)\/(\d+|\\sqrt\{\d+\})(?=$|[=+−\-])/g,'$1\\frac{$2}{$3}');
      try{
        const node=typeset(tex);
        target.append(text.slice(pos,m.index),node);pos=m.index+raw.length;
      }catch{/* Leave uncertain notation verbatim. */}
    }
    target.append(text.slice(pos));
  }
  function inline(target,source){
    const pattern=/\$\$([\s\S]+?)\$\$|\$([^$\n]+)\$|\\\((.+?)\\\)|\\\[([\s\S]*?)\\\]|(\\ce\{(?:[^{}]|\{[^{}]*\})*\})|\*\*([^*\n]+)\*\*|\x60([^\x60\n]+)\x60/g;
    let p=0;
    for(const m of source.matchAll(pattern)){
      plain(target,source.slice(p,m.index));p=m.index+m[0].length;
      if(m[6]){const bold=el('strong');inline(bold,m[6]);target.append(bold);continue}
      if(m[7]){target.append(el('code',m[7]));continue}
      try{
        const display=!!(m[1]||m[4]);
        let expr=m[1]||m[2]||m[3]||m[4]||m[5];
        if(display)expr=expr.replace(/^\s*\$([^$]+)\$\s*$/,'$1');
        target.append(typeset(/[√∥⊥]/.test(expr)?mathSource(expr):expr,display));
      }catch{target.append(el('span',m[0],'formula-fallback'))}
    }
    plain(target,source.slice(p));
  }
  function markdown(text){
    const node=el('span');
    const match=text.match(/^(#{1,6}|[-*+]|\d+[.)]|>)\s+([\s\S]*)$/);
    if(!match){inline(node,text);return node}
    const marker=match[1];
    if(marker.startsWith('#'))node.className='md-title';
    else if(marker==='>')node.className='md-quote';
    else node.append(/^\d/.test(marker)?marker+' ':'• ');
    inline(node,match[2]);
    return node;
  }
  function diagram(part){
    const type=part.match(/^\s*(svg|plot|smiles)\s+/i);
    if(!type)return el('code',part);
    const body=part.slice(type[0].length).trim(),fig=el('figure');
    try{
      const kind=type[1].toLowerCase();
      fig.append(({svg:vector,plot,smiles:molecule})[kind](body));
      fig.append(el('figcaption',kind==='smiles'?body:kind==='plot'?'函数图像 · 采样示意':'辅助示意图 · 以原题为准'));
    }catch{fig.append(el('small','图形无法显示，请核对格式。'),el('code',body))}
    return fig;
  }
  function publicText(source,stream){
    // A draft or even its opening tag may be split over multiple SSE frames.
    const value=String(source??'').replace(/<coord_calc\b[^>]*>[\s\S]*?(?:<\/coord_calc\s*>|$)/gi,'')
      .replace(/<coord_calc\b[^>]*$/i,'');
    const i=value.lastIndexOf('<');
    return stream&&i!==-1&&'<coord_calc>'.startsWith(value.slice(i).toLowerCase())?value.slice(0,i):value;
  }
  function completeMath(text){
    // Preserve completed display math across newlines and defer incomplete TeX runs.
    const pattern=/\$\$|\$|\\\(|\\\[|\\ce\{/g;
    let match;
    while((match=pattern.exec(text))){
      if(match[0]==='\\ce{'){
        let i=pattern.lastIndex,depth=1;
        while(depth && i<text.length){
          const ch=text[i++];
          if(ch==='\\')i++;
          else if(ch==='{')depth++;
          else if(ch==='}')depth--;
        }
        if(depth)return text.slice(0,match.index);
        pattern.lastIndex=i;
        continue;
      }
      const end={'$$':'$$','$':'$','\\(':'\\)','\\[':'\\]','\\ce{':'}'}[match[0]];
      const pos=text.indexOf(end,pattern.lastIndex);
      if(pos<0)return text.slice(0,match.index);
      pattern.lastIndex=pos+end.length;
    }
    // Avoid displaying a split command or an unfinished radical as plain text.
    return text.replace(/(?:\\[a-zA-Z]*|√|(?:\\sqrt|\\frac|√)[{(][^{}()]*|\\[([])$/,'');
  }
  const streams=new WeakMap();
  function render(target,source,stream=false){
    target.classList.add('science');
    const parts=publicText(source,stream).split('\x60\x60\x60');
    const previous=streams.get(target)||[];
    const next=[];
    function add(key,value,draw){
      const prior=previous[next.length];
      const node=prior?.key===key&&prior.value===value?prior.node:draw(value);
      const at=target.childNodes[next.length];
      if(!at)target.append(node);
      else if(at!==node)at.replaceWith(node);
      next.push({key,value,node});
    }
    for(const [i,part] of parts.entries()){
      const last=i===parts.length-1;
      if(i%2){
        if(last)add('pending',stream?'正在绘制示意图…':'图形代码不完整，请核对原题。',s=>el('span',s,'badge'));
        else add('diagram',part,diagram);
        continue;
      }
      const text=stream&&last?completeMath(part.replace(/\x60{1,2}$/,'')):part;
      const lines=text.split(/(\$\$[\s\S]*?\$\$|\\\[[\s\S]*?\\\]|\n)/g).filter(Boolean);
      for(const line of lines)add('text',line,markdown);
    }
    while(target.childNodes.length>next.length)target.lastChild.remove();
    if(stream)streams.set(target,next);
    else streams.delete(target);
    return target;
  }
  // Add a generic provenance marker. Never copy camera metadata, account or run IDs.
  async function mark(blob){
    const bytes=new Uint8Array(await blob.arrayBuffer());
    const payload=new TextEncoder().encode('tEXtSoftware\0StarPlus - AI-assisted study notes');
    const chunk=new Uint8Array(payload.length+8),view=new DataView(chunk.buffer);
    view.setUint32(0,payload.length-4);chunk.set(payload,4);
    let crc=0xffffffff;
    for(const n of payload){
      crc^=n;
      for(let i=0;i<8;i++)crc=(crc>>>1)^((crc&1)?0xedb88320:0);
    }
    view.setUint32(payload.length+4,crc^0xffffffff);
    return new Blob([bytes.slice(0,33),chunk,bytes.slice(33)],{type:'image/png'});
  }
  function displayDownload(blob){
    const url=URL.createObjectURL(blob);
    if(/MicroMessenger|iPhone|iPad|Android/i.test(navigator.userAgent)){
      const dialog=$('posterDialog');
      $('posterPreview').src=$('posterLink').href=url;
      $('closePoster').onclick=()=>dialog.close();
      dialog.onclose=()=>{
        $('posterPreview').removeAttribute('src');$('posterLink').removeAttribute('href');
        URL.revokeObjectURL(url);
      };
      dialog.showModal();
    }else{
      const link=el('a');link.href=url;
      link.download='星奕解题-学习笔记.png';link.click();
      setTimeout(()=>URL.revokeObjectURL(url),60000);
    }
  }
  async function picture(src){
    // Only use photos already shown in this session. Flatten to pixels to drop metadata.
    if(!/^data:image\/jpeg;base64,/.test(src)&&!/^\/api\/(assets|illustrations)\/[\w-]+$/.test(src))throw Error('不支持外部配图。');
    const img=el('img');
    img.crossOrigin='anonymous';img.src=src;
    try{await img.decode()}catch{throw Error('题图已过期或无法加载，可取消附图后重试。')}
    const scale=Math.min(1,1800/Math.max(img.naturalWidth,img.naturalHeight));
    const c=el('canvas');
    c.width=Math.max(1,Math.round(img.naturalWidth*scale));
    c.height=Math.max(1,Math.round(img.naturalHeight*scale));
    c.getContext('2d').drawImage(img,0,0,c.width,c.height);
    img.src=c.toDataURL('image/png');await img.decode();
    return img;
  }
  // Reuse the same structured layout for the streamed result and the exported note.
  function partLabel(q,index){
    if(q?.pathLabel)return q.pathLabel;
    const value=String(q?.number||'').trim();
    if(/^\d+[.．、]$/.test(value))return '第 '+parseInt(value,10)+' 题';
    return '第 '+(index+1)+' 问';
  }
  // Keep the original tree intact for replay and export. Only leaves are actionable.
  function questionIndex(tree){
    const nodes=new Map(),leaves=[];
    function visit(list,parent=''){
      list.forEach((q,index)=>{
        const number=String(q.number||'').trim()||String(index+1);
        const pathLabel=parent?parent+' › '+number:partLabel(q,index);
        const item={...q,pathLabel};
        nodes.set(q.id,item);
        if(q.children?.length)visit(q.children,pathLabel);
        else leaves.push(item);
      });
    }
    visit(tree);
    return {nodes,leaves};
  }
  function multiView(questions,actions){
    const root=el('article',null,'multi-solution'),views=new Map();
    const {nodes}=questionIndex(questions);
    const nav=el('div',null,'part-nav'),info=el('small',null,'solution-meta');
    nav.setAttribute('role','navigation');
    nav.setAttribute('aria-label','小问导航');
    root.append(nav);
    function add(q,container){
      const label=nodes.get(q.id).pathLabel;
      const chips=el('div',null,'part-points'),title=el('div',null,'part-header');
      if(q.children?.length){
        const group=el('section',null,'part-group'),context=el('header',null,'part-context');
        group.dataset.partId=q.id;
        group.setAttribute('aria-label',label);
        title.append(el('h3',label),el('small','共同条件'));
        context.append(title,render(el('div',null,'part-stem'),q.content||''),chips);
        group.append(context);
        container.append(group);
        views.set(q.id,{chips});
        for(const child of q.children)add(child,group);
        return;
      }
      const card=el('article',null,'part-card'),view=solutionView();
      const status=el('small','等待解答','part-status');
      const heading=el('h3',[label,q.type].filter(Boolean).join(' · '));
      title.append(heading,status);
      card.dataset.partId=q.id;
      card.tabIndex=-1;
      card.append(title,render(el('div',null,'part-stem'),q.content||''),chips,view.root);
      const button=btn(label,()=>{
        card.focus({preventScroll:true});
        card.scrollIntoView({block:'start'});
      },'quiet');
      nav.append(button);
      function setTitles(view){
        if(!/证明/.test(q.type)&&!/求证|证明/.test(q.content))return;
        for(const [key,name] of Object.entries({idea:'证明思路',steps:'详细证明',answer:'证明结论'}))
          view.root.querySelector('.solution-'+key+' h2').textContent=name;
      }
      setTitles(view);
      const controls=el('div',null,'part-actions');
      if(actions){
        controls.append(btn('追问本问',()=>actions(q.id,'followup'),'text'),
          btn('换种解法',()=>actions(q.id,'alternative'),'text'));
        controls.hidden=true;
        card.append(controls);
      }
      container.append(card);
      views.set(q.id,{view,status,card,button,controls,chips,setTitles});
    }
    for(const q of questions)add(q,root);
    root.append(info);
    function event(name,p,feedback){
      const entry=views.get(p.part_id);
      if(!entry)return;
      const {view,status,card,button,controls,chips}=entry;
      if(name==='part_exam_points'){
        chips.replaceChildren(...p.points.map(point=>el('span',point.name)));
        return;
      }
      if(!view)return;
      if(name==='part_reset'){
        feedback?.(view.root);
        entry.view=solutionView();
        entry.setTitles(entry.view);
        view.root.replaceWith(entry.view.root);
        controls.hidden=true;
        card.dataset.state=button.dataset.state='running';
        status.textContent='正在重新核对…';
        return;
      }
      if(name==='part_start'){
        status.textContent='正在解答…';card.dataset.state='running';
      }
      if(name==='part_idea')view.write('idea',0,p.idea,false);
      if(name==='part_step'&&Number.isInteger(p.index)&&p.index>=0&&p.index<100){
        const row=view.freeze(p.index,p.step);
        if(row&&p.step_id)feedback?.(row,p);
      }
      if(name==='part_answer')view.write('answer',0,p.answer,false);
      if(name==='part_pitfalls')p.pitfalls.forEach((x,i)=>view.write('pitfalls',i,x,false));
      if(name==='part_done'&&p.part){
        const missing=p.part.status==='missing';
        if(missing){
          view.root.replaceChildren(render(el('p',null,'note'),p.part.idea||p.part.answer||p.part.message||'本问缺少条件，请补充题干。'));
        }else view.finish(p.part,'');
        controls.hidden=missing;
        card.dataset.state=button.dataset.state=missing?'missing':'done';
        status.textContent=missing?'待补充条件':'已完成';
      }
    }
    function finish(result,source){
      for(const part of result.parts)event('part_done',{part_id:part.id,part});
      info.textContent=source;
      return root;
    }
    return {root,event,finish,activate(){root.id='solution'}};
  }
  function solutionView(){
    const root=el('article',null,'solution'),parts={},frozen=new Map();
    const headings={idea:'解题思路',steps:'详细步骤',answer:'最终答案',pitfalls:'易错点'};
    for(const [key,title] of Object.entries(headings)){
      const section=el('section',null,'solution-'+key);
      const value=el(key==='steps'?'ol':key==='pitfalls'?'ul':'div');
      section.hidden=true;
      section.append(el('h2',title),value);
      root.append(section);parts[key]=value;
    }
    const info=el('small',null,'solution-meta');root.append(info);
    function write(key,index,value,stream){
      let node=parts[key];
      if(!node||!value)return;
      if(key==='steps'&&frozen.has(index))return;
      node.parentElement.hidden=false;
      if(key==='steps'||key==='pitfalls'){
        while(node.children.length<=index){
          const row=el('li',null,key==='steps'?'step-card':'');
          if(key==='steps'){
            const number=el('span',node.children.length+1,'stepNumber');
            number.setAttribute('aria-hidden','true');
            row.append(number);
          }
          row.append(el('div',null,key==='steps'?'step-body':''));node.append(row);
        }
        node=node.children[index].querySelector('div');
        if(key==='steps')value=value.replace(new RegExp('^\\s*'+(index+1)+'[.、．]\\s+(?!\\d+\\s*分)'), '');
      }
      render(node,value,stream);
    }
    function freeze(index,value){
      if(!value?.trim()||frozen.has(index))return null;
      write('steps',index,value,false);
      frozen.set(index,value);
      return parts.steps.children[index];
    }
    function finish(result,source){
      for(const [index,value] of frozen){
        if(result.steps[index]?.trim()!==value.trim())throw Error('步骤内容已更新，请重新解题。');
      }
      for(const key of Object.keys(parts)){
        const items=Array.isArray(result[key])?result[key]:[result[key]];
        if(key==='steps'||key==='pitfalls'){
          const list=parts[key];
          while(list.children.length>items.length)list.lastChild.remove();
        }
        items.forEach((value,index)=>write(key,index,value,false));
      }
      info.textContent=source;
      return root;
    }
    function activate(){
      root.id='solution';
      for(const [key,node] of Object.entries(parts))node.id=key==='answer'?'finalAnswer':key;
    }
    return {root,write,freeze,finish,activate};
  }
  async function poster(problem,points,logs,images=[]){
    const wrap=el('div',null,'offscreen'),stage=el('section');
    stage.id='posterStage';
    stage.append(el('h2','星奕解题'),el('p','包含 AI 辅助生成内容，仅供学习，请自行核对。','note'),
      render(el('div',null,'equation'),problem));
    for(const src of images)stage.append(await picture(src));
    for(const l of logs){
      if(l.solution?.parts?.length){
        const view=multiView(l.solution.sub_questions?.length?l.solution.sub_questions:l.questions||l.solution.parts);
        for(const [part_id,points] of Object.entries(l.partPoints||{}))
          view.event('part_exam_points',{part_id,points});
        stage.append(view.finish(l.solution,l.title));
      }
      else if(l.solution)stage.append(solutionView().finish(l.solution,l.title));
      else stage.append(el('h3',l.title),render(el('div',null,'entry mine'),l.text));
    }
    if(points.length)stage.append(el('h2','相关考点'));
    for(const p of points){
      stage.append(el('h3',p.name),render(el('p'),p.tip));
      if(p.pitfall)stage.append(render(el('p','', 'note'),'常见易错点 · '+p.pitfall));
    }
    wrap.append(stage);document.body.append(wrap);
    try{
      await document.fonts.ready;
      // A poster cannot scroll. Fit oversized, indivisible formulas only here.
      for(const formula of stage.querySelectorAll('.katex')){
        const available=formula.closest('.science').clientWidth;
        const width=Math.max(...[...formula.querySelectorAll('.katex-html>.katex-base')].map(x=>x.offsetWidth),0);
        if(available&&width>available)formula.style.fontSize=(parseFloat(getComputedStyle(formula).fontSize)*available/width*.96)+'px';
      }
      const scale=Math.min(2,16000/stage.offsetHeight);
      if(scale<1)throw Error('解答过长，请减少附图后重试。');
      // Embed the local fonts directly. No temporary <base> or remote font service.
      const sheet=document.querySelector('link[href$="/katex.min.css"]').sheet;
      const faces=stage.querySelector('.katex')?[...sheet.cssRules].filter(r=>r.type===CSSRule.FONT_FACE_RULE):[];
      const fonts=await Promise.all(faces.map(async rule=>{
        const match=rule.cssText.match(/url\("?(fonts\/[\w.-]+\.woff2)"?\)/);
        if(!match)return '';
        const resource=await fetch(new URL(match[1],sheet.href));
        if(!resource.ok)throw Error('无法加载本机公式字体。');
        const binary=new Uint8Array(await resource.arrayBuffer());
        return rule.cssText.replace(match[0],'url(data:font/woff2;base64,'+btoa(String.fromCharCode(...binary))+')');
      }));
      const blob=await modernScreenshot.domToBlob(stage,{
        type:'image/png',scale,backgroundColor:'#fff',font:{cssText:fonts.join('\n')||' '}
      });
      displayDownload(await mark(blob));
    }finally{wrap.remove()}
  }
  return {render,poster,solutionView,multiView,partLabel,questionIndex};
})();
