// Transform a copy of the explanation only. Never mutate the visible formula.
const names = {
 angle:'角',triangle:'三角形',circ:'度',perp:'垂直于',parallel:'平行于',cong:'全等于',sim:'相似于',
 approx:'约等于',neq:'不等于',ne:'不等于',leq:'小于等于',le:'小于等于',geq:'大于等于',ge:'大于等于',
 in:'属于',notin:'不属于',cup:'并',cap:'交',infty:'无穷',emptyset:'空集',
 cdot:'乘',times:'乘以',div:'除以',pm:'正负',to:'趋于',rightarrow:'指向',therefore:'所以',because:'因为',
 Rightarrow:'推出',Leftrightarrow:'等价于',sum:'求和',prod:'连乘',lim:'极限',int:'积分',
 sin:'正弦',cos:'余弦',tan:'正切',log:'对数',ln:'自然对数',pi:'派',alpha:'阿尔法',beta:'贝塔',
 gamma:'伽马',theta:'西塔',sigma:'西格玛',mu:'缪',lambda:'兰姆达',delta:'德尔塔',Delta:'德尔塔',
 vec:'向量',overrightarrow:'向量',overline:'上划线',bar:'上划线',ldots:'等等',cdots:'等等',
 left:'',right:'',displaystyle:'',mathrm:'',text:'',mathbf:'',mathit:'',operatorname:'',mathbb:'',
 quad:' ',qquad:' ',big:'',Big:'',ce:''
};
const symbols={'=':'等于','+':'加','-':'减','−':'减','×':'乘以','÷':'除以','<':'小于','>':'大于',
 '≤':'小于等于','≥':'大于等于','≠':'不等于','≈':'约等于','±':'正负','∞':'无穷','∈':'属于',
 '√':'根号','∠':'角','⊥':'垂直于','π':'派','²':'平方','³':'立方','°':'度','/':'除以','*':'乘以'};
function formula(source){
 const s=source.replace(/\\(?:begin|end)\{[^{}]*\}/g,'').replace(/\\(?:left|right)\b/g,'')
  .replace(/\\[,!;: ]/g,' ').replace(/\\\\/g,'，').replace(/&/g,'')
  .replace(/\^\{?\\circ\}?/g,'度').replace(/\\infty\b/g,'∞')
  .replace(/(?:\\in\b|∈)\s*([[(])\s*([^,，()[\]]+)[,，]\s*([^,，()[\]]+)([)\]])/g,
    (_,a,x,y,b)=>'属于'+x+'到'+y+({'()':'的开区间','[]':'的闭区间','[)':'的左闭右开区间','(]':'的左开右闭区间'}[a+b]))
  .replace(/(?:\\angle\b|∠)\s*([A-Z]{3})/g,(_,v)=>'角 '+v.split('').join(' ')+' ')
  .replace(/\+∞/g,'正无穷').replace(/[-−]∞/g,'负无穷').replace(/(^|[=,，(（{到])\s*[-−]/g,'$1负')
  .replace(/>=/g,'≥').replace(/<=/g,'≤').replace(/!=/g,'≠').replace(/\|([^|]+)\|/g,'绝对值（$1）');
 const tokens=s.match(/\\[A-Za-z]+|./gu)||[];
 let i=0;
 function read(stop,d){
   let out='';
   while(i<tokens.length&&tokens[i]!==stop)out+=unit(d);
   if(i<tokens.length)i++;
   return out;
 }
 function arg(d){
   while(tokens[i]===' ')i++;
   return unit(d+1);
 }
 function unit(d){
   if(d>40){i=tokens.length;return '请看屏幕公式';}
   const t=tokens[i++]||'';
   if(t==='{')return read('}',d+1);
   if(t==='}'||t==='\\')return '';
   if(/^\\[dt]?frac$/.test(t)){
     const x=arg(d),y=arg(d);
     if(!x||!y)return '请看屏幕分式';
     if(/^[\dA-Za-z]+$/.test(y)&&/^[\dA-Za-z]+$/.test(x))return y+'分之'+x;
     return '（'+x+'）除以（'+y+'）';
   }
   if(t==='\\sqrt'){
     let n='';
     if(tokens[i]==='['){i++;n=read(']',d+1);}
     const x=arg(d);
     return n?'（'+x+'）的'+n+'次方根':'根号'+(x.length>2?'（'+x+'）':x);
   }
   if(t==='^'){const x=arg(d);return x==='2'?'平方':x==='3'?'立方':'的'+x+'次方';}
   if(t==='_')return '下标'+arg(d)+' ';
   if(t.startsWith('\\'))return names[t.slice(1)]??t.slice(1);
   return symbols[t]??t;
 }
 return read(null,0);
}
export function toSpeechText(markdown){
 const raw=String(markdown??'').replace(/\x60{3}[\s\S]*?\x60{3}/g,'请看屏幕示意，')
  .replace(/!\[[^\]]*\]\([^)]*\)/g,'').replace(/\[([^\]]+)\]\([^)]+\)/g,'$1')
  .replace(/^[ \t]*(?:#+|>|[-*] )/gm,'').replace(/\*\*|\x60/g,'')
  .replace(/<\/?(?:span|div|em|strong|sub|sup|br|p|code|b|i)(?:\s+[^<>]*)?>/g,'').replace(/\\[()[\]]/g,'$');
 return raw.split(/(\$\$[\s\S]*?\$\$|\$[^$]+\$)/g).map((part,i)=>{
   if(i%2)return formula(part.replace(/^\$+|\$+$/g,''));
   return part.split(/([，。；：！？\n])/).map(line=>/[\\^_=∠√²³≤≥×÷±π<>]/.test(line)?formula(line):line).join('');
 }).join('').replace(/\s+/g,' ').trim();
}
