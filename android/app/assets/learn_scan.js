/* Each QR is a local projective anchor for its own answer box. */
export function marker(canvas,paper,n,answer) {
  const qr=globalThis.qrcode(0,'M')
  const rc=canvas.getBoundingClientRect(),box=answer.getBoundingClientRect()
  const units=[box.left-rc.left,box.top-rc.top,box.width,box.height].map(v=>Math.round(v/rc.width*1000))
  qr.addData(['XY1',paper.toUpperCase(),n,...units].join(':'),'Alphanumeric');qr.make()
  const count=qr.getModuleCount(),cell=8
  canvas.width=canvas.height=(count+8)*cell
  const c=canvas.getContext('2d')
  c.fillStyle='#fff';c.fillRect(0,0,canvas.width,canvas.height);c.fillStyle='#000'
  for(let y=0;y<count;y++)for(let x=0;x<count;x++)if(qr.isDark(y,x))c.fillRect((x+4)*cell,(y+4)*cell,cell,cell)
}
function transform(corners){
  const [a,b,c,d]=corners
  const dx1=b.x-c.x,dx2=d.x-c.x,dx3=a.x-b.x+c.x-d.x
  const dy1=b.y-c.y,dy2=d.y-c.y,dy3=a.y-b.y+c.y-d.y
  const det=dx1*dy2-dy1*dx2
  if(Math.abs(det)<20)return null
  const g=(dx3*dy2-dy3*dx2)/det,h=(dx1*dy3-dy1*dx3)/det
  return (x,y)=>[(a.x+(b.x-a.x+g*b.x)*x+(d.x-a.x+h*d.x)*y)/(g*x+h*y+1),
                 (a.y+(b.y-a.y+g*b.y)*x+(d.y-a.y+h*d.y)*y)/(g*x+h*y+1)]
}
export async function detect(canvas){
  if(!globalThis.jsQR)await import('./jsQR.js')
  const scale=Math.min(1,3600/Math.max(canvas.width,canvas.height))
  const tmp=document.createElement('canvas')
  tmp.width=Math.round(canvas.width*scale);tmp.height=Math.round(canvas.height*scale)
  const c=tmp.getContext('2d',{willReadFrequently:true})
  c.drawImage(canvas,0,0,tmp.width,tmp.height)
  const found=[]
  // Sweep overlapping tiles because an entire sheet usually contains several codes.
  const side=Math.min(850,Math.max(560,Math.round(tmp.width*.43)),Math.max(tmp.width,tmp.height))
  const tiles=tmp.width*tmp.height<4600000?[[0,0,tmp.width,tmp.height]]:[]
  for(let y=0;y<tmp.height;y+=Math.floor(side*.65))for(let x=tmp.width-side;x>-side;x-=Math.floor(side*.65))
    tiles.push([Math.max(0,x),y,Math.min(side,tmp.width),Math.min(side,tmp.height-y)])
  // Orthogonal strips isolate adjacent column headers with aligned finder patterns.
  const strip=Math.min(480,Math.max(180,Math.round(tmp.width*.22)));
  for(let x=0;x<tmp.width;x+=Math.floor(strip/2))for(let y=0;y<tmp.height;y+=Math.floor(side*.8))
   tiles.push([x,y,Math.min(strip,tmp.width-x),Math.min(side,tmp.height-y)])
  for(const [x,y,w,h] of tiles){
    if(w<50||h<50)continue
    // Mask each detected code and check the tile again. Nearby markers can share every tile.
    for(let pass=0;pass<40;pass++){
    const code=jsQR(c.getImageData(x,y,w,h).data,w,h,{inversionAttempts:'dontInvert'})
    if(code?.data.match(/^XY1:[0-9a-f-]{36}:\d{1,2}:(-?\d{1,6}:){3}\d{1,6}$/i)){
      const [,paper,idx,...raw]=code.data.toLowerCase().split(':')
      const n=Number(idx)

      const pts=['topLeftCorner','topRightCorner','bottomRightCorner','bottomLeftCorner'].map(k=>({x:(code.location[k].x+x)/scale,y:(code.location[k].y+y)/scale}))
      c.fillStyle='white';c.beginPath();for(const p of pts)c.lineTo(p.x*scale,p.y*scale);c.fill()
      if(n<1||n>40||found.some(f=>f.paper===paper&&f.n===n))continue
      const project=transform(pts)
      if(!project)continue
      const dim=17+4*code.version, [left,top,width,height]=raw.map(v=>+v/1000)
      const unit=v=>(v*(dim+8)-4)/dim
      const quad=[[left,top],[left+width,top],[left+width,top+height],[left,top+height]].map(([u,v])=>project(unit(u),unit(v)))
      if(quad.some(([u,v])=>!Number.isFinite(u+v)||u<-.08*canvas.width||v<-.08*canvas.height||u>1.08*canvas.width||v>1.08*canvas.height))continue
      found.push({paper,n,quad})
      if(found.length>40)return found
    }else break
    await new Promise(r=>setTimeout(r,0))
    }
    await new Promise(r=>setTimeout(r,0))
  }
  return found
}
export function crop(canvas,quad){
  const pt=quad.map(([x,y])=>({x,y})),project=transform(pt)
  if(!project)throw Error('请重新框选作答区。')
  const width=Math.hypot(pt[0].x-pt[1].x,pt[0].y-pt[1].y)
  const height=Math.hypot(pt[0].x-pt[3].x,pt[0].y-pt[3].y)
  const s=Math.min(1,1800/Math.max(width,height))
  const out=document.createElement('canvas')
  const w=out.width=Math.round(width*s),h=out.height=Math.round(height*s)
  if(w<12||h<12)throw Error('作答区过小，请重新框选。')
  const src=canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height).data
  const ctx=out.getContext('2d'),dst=ctx.createImageData(w,h);dst.data.fill(255)
  for(let y=0;y<h;y++)for(let x=0;x<w;x++){
    const [u,v]=project(x/w,y/h)
    if(u>=0&&u<canvas.width&&v>=0&&v<canvas.height){
      const i=(Math.floor(v)*canvas.width+Math.floor(u))*4,j=(y*w+x)*4
      dst.data[j]=src[i];dst.data[j+1]=src[i+1];dst.data[j+2]=src[i+2]
    }
  }
  ctx.putImageData(dst,0,0)
  return out.toDataURL('image/jpeg',.92)
}

