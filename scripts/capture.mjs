// Serve only bundled static files in a fresh browser context. No calls to the installed service.
import { launch } from './browser.mjs'
import {resolve,sep} from 'node:path'
import {existsSync,mkdirSync} from 'node:fs'
const browser=await launch()
try{
const page=await browser.newPage({viewport:{width:1360,height:840},serviceWorkers:'block'})
const web=resolve('windows/bundle/app/apps/web'), out='site/public/'
await page.route('**/*', async r=>{
 const u=new URL(r.request().url())
 if(u.hostname!=='127.0.0.1')return r.abort()
 if(u.pathname.startsWith('/api/'))return r.fulfill({json:{}})
 const path=resolve(web,'.'+(u.pathname==='/'?'/index.html':u.pathname))
 if(!path.startsWith(web+sep)||!existsSync(path))return r.abort()
 return r.fulfill({path})
})
await page.goto('http://127.0.0.1:41080/')
await page.waitForTimeout(900)
mkdirSync('site/.vitepress/cache/frames',{recursive:true})
const shot=async name=>page.screenshot({path:(name.startsWith('select')?'site/.vitepress/cache/frames/':out)+name+'.png',animations:'disabled'})
await shot('student')
const demo=await page.evaluate(()=>{
 const c=document.createElement('canvas');c.width=900;c.height=340;const g=c.getContext('2d')
 g.fillStyle='#fff';g.fillRect(0,0,900,340);g.fillStyle='#112244';g.font='30px sans-serif'
 ;['已知直角三角形的两条直角边分别为 3 和 4。','（1）求斜边的长度。','（2）求三角形的面积。'].forEach((s,i)=>g.fillText(s,60,86+75*i))
 return c.toDataURL().split(',')[1]
})
await page.locator('#fileInputGallery').setInputFiles({name:'triangle.png',mimeType:'image/png',buffer:Buffer.from(demo,'base64')})
await page.waitForTimeout(700)
await shot('crop')
const box=await page.locator('#cropCanvas').boundingBox()
await page.mouse.move(box.x+26,box.y+22)
await page.mouse.down()
for(let j=1;j<=15;j++){
 await page.mouse.move(box.x+26+(box.width-55)*j/15,box.y+22+(box.height-44)*j/15)
 await shot('select'+String(j).padStart(2,'0'))
}
await page.mouse.up()
await shot('selected')
await page.goto('http://127.0.0.1:41080/admin.html')
await shot('parent')
}finally{await browser.close()}
