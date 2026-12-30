import {launch} from './browser.mjs'
import {spawn} from 'node:child_process'
import fs from 'node:fs'
import assert from 'node:assert/strict'
import {setTimeout as wait} from 'node:timers/promises'
const port=42731, base='http://127.0.0.1:'+port+'/StarPlus-V1.1.0-HomeEdition-Installer/'
const server=spawn(process.execPath,['node_modules/vitepress/bin/vitepress.js','preview','site','--host','127.0.0.1','--port',String(port)],{stdio:'inherit'})
let browser
try{
for(let i=0;i<60;i++){
 if(server.exitCode!=null)throw Error('preview failed')
 if(await fetch(base).then(r=>r.ok).catch(()=>false))break
 await wait(200)
}
browser=await launch()
const page=await browser.newPage({viewport:{width:1440,height:900}})
const errors=[]
page.setDefaultTimeout(6000)
page.on('pageerror',e=>errors.push(e.message))
page.on('response',r=>{if(r.status()>=400)errors.push(r.status()+' '+r.url())})
const links=new Set(),figs=new Set(),anchors=new Set(),ids=new Map()
const files=fs.readdirSync('site/.vitepress/dist',{recursive:true}).filter(f=>f.endsWith('.html')&&f!=='404.html')
for(const f of files){
 const url=base+f.replaceAll('\\','/').replace(/index.html$/,'')
 await page.goto(url)
 await page.waitForSelector('.VPNav')
 const data=await page.evaluate(()=>({ids:Array.from(document.querySelectorAll('[id]'),n=>n.id),urls:Array.from(document.links,a=>a.href),figs:Array.from(document.querySelectorAll('.arch img'),x=>x.naturalWidth?x.src:'broken')}))
 ids.set(url,data.ids)
 for(const u of data.urls)if(u.startsWith('http://127.0.0.1')){
   links.add(u.split('#')[0])
   if(new URL(u).hash)anchors.add(u)
 }
 for(const u of data.figs)figs.add(u)
 if(f==='index.html')await page.screenshot({path:'site/.vitepress/home.png'})
 await page.setViewportSize({width:390,height:844})
 await page.waitForTimeout(60)
 if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+2))errors.push('mobile overflow '+f)
 await page.setViewportSize({width:1440,height:900})
}
for(const u of links)if(!(await fetch(u)).ok)errors.push('link '+u)
for(const u of anchors){
 const [dest,id]=u.split('#')
 if(!ids.has(dest)){
   await page.goto(dest)
   ids.set(dest,await page.evaluate(()=>Array.from(document.querySelectorAll('[id]'),n=>n.id)))
 }
 if(!ids.get(dest).includes(decodeURIComponent(id)))errors.push('anchor '+u)
}
console.log({anchors:anchors.size,pages:files.length,links:links.size,figures:figs.size,errors:[...new Set(errors)].slice(0,12)})
const expected=new Set(fs.readdirSync('site/public/figures').filter(x=>/^fig[a-f0-9]{12}\.svg$/.test(x)))
assert(expected.size>0)
assert.deepEqual(new Set([...figs].map(u=>u.split('/').pop())),expected)
assert(!figs.has('broken'))
await page.goto(base)
await page.getByRole('button',{name:'上传与框选'}).click()
await page.locator('img[alt="上传与框选"]').waitFor()
await page.locator('.VPSwitchAppearance').first().click()
await page.locator('.DocSearch-Button, .VPLocalSearchBox, .VPNavBarSearch button').first().click()
await page.locator('input[type="search"],#localsearch-input').first().fill('检索')
await page.locator('.results li, .result, .VPLocalSearchBox a').first().waitFor()
await page.keyboard.press('Escape')
await page.goto(base+'map.html')
await page.getByRole('button',{name:'功能入口'}).click()
for(let i=0;i<8;i++){
 await page.locator('.picks button').nth(i).click()
 await page.locator('.rel>a').waitFor()
 await page.getByRole('button',{name:'功能入口'}).click()
}
await page.getByRole('button',{name:'源码关系'}).click()
await page.locator('select').first().selectOption({label:'函数'})
await page.getByPlaceholder('查找接口、文件或符号').fill('_run_fanout_and_solve')
await page.locator('.results button').first().click()
assert((await page.locator('.rel>a').innerText()).includes('v2_solve.py'))
await page.goto(base+'public-demo.html')
await page.locator('video').waitFor()
if(await page.evaluate(()=>!!document.querySelector('video').canPlayType('video/mp4; codecs="avc1.64001F"')))await page.waitForFunction(()=>document.querySelector('video').duration>5)
assert.deepEqual([...new Set(errors)],[])
console.log('navigation, source map, search and media PASS')
}finally{await browser?.close();server.kill()}
