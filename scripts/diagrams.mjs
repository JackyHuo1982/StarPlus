import fs from 'node:fs'
import {launch} from './browser.mjs'
import {createHash} from 'node:crypto'
const dir='site/architecture/',out='site/public/figures/'
fs.mkdirSync(out,{recursive:true})
const browser=await launch()
try{
const page=await browser.newPage()
await page.route('**/*',r=>r.abort())
await page.addScriptTag({path:'node_modules/mermaid/dist/mermaid.min.js'})
await page.evaluate(()=>window.mermaid.initialize({startOnLoad:false,securityLevel:'strict',theme:'base',fontFamily:'Arial, Microsoft YaHei, sans-serif',flowchart:{htmlLabels:false},themeVariables:{primaryColor:'#eef5ff',primaryTextColor:'#11325e',primaryBorderColor:'#5976d6',lineColor:'#455da3',secondaryColor:'#e7faf9',tertiaryColor:'#f3f1ff'}}))
let count=0;const used=new Set()
for(const f of fs.readdirSync(dir).filter(n=>n.endsWith('.md'))){
 const md=fs.readFileSync(dir+f,'utf8').replaceAll('\r','')
 for(const [,content] of md.matchAll(/\x60{3}mermaid\n([\s\S]*?)\x60{3}/g)){
 const id='fig'+createHash('sha256').update(content.trim()).digest('hex').slice(0,12)
 try{
 const svg=await page.evaluate(async ([id,s])=>(await window.mermaid.render(id,s)).svg,[id,content])
 fs.writeFileSync(out+id+'.svg',svg);used.add(id+'.svg');count++
 }catch(e){console.error(f,content.slice(0,120));throw e}
 }}
console.log('Rendered diagrams:',count)
if(!count || used.size!==count)throw Error('Missing or duplicate diagrams')
for (const f of fs.readdirSync(out)) if(/^fig[a-f0-9]{12}\.svg$/.test(f)&&!used.has(f)) fs.unlinkSync(out+f)
}finally{await browser.close()}
