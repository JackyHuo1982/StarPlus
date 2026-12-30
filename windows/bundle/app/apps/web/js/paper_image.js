// Work entirely in EXIF-corrected display coordinates. Fail closed to the
// original file if the visible page cannot be separated from the background.
const distance = ([x,y], [u,v]) => Math.hypot(x-u,y-v);
const clamp = (x,hi) => Math.max(0,Math.min(hi,x));

// Fit a line y=ax+b to border crossings. Sample well-separated pairs,
// then refit the largest consensus; headings, fingers and shadows are outliers.
function borderLine(points, length) {
  const stride = Math.max(1, Math.floor(points.length/32));
  let best = null, top = length * 0.40;
  for (let i=0; i<points.length; i+=stride) {
    const [x,y] = points[i];
    for (let j=i+stride; j<points.length; j+=stride) {
      const [u,v] = points[j];
      if (u-x < length*.28) continue;
      const a=(v-y)/(u-x), b=y-a*x;
      if (Math.abs(a)>.45) continue;
      let count=0,sx=0,sy=0,sxx=0,sxy=0;
      for (const [p,q] of points) {
        if (Math.abs(q-a*p-b)>2.4) continue;
        count++; sx+=p; sy+=q; sxx+=p*p; sxy+=p*q;
      }
      if (count<=top) continue;
      const slope=(sxy*count-sx*sy)/(sxx*count-sx*sx);
      best=[slope,(sy-slope*sx)/count];
      top=count;
    }
  }
  return best;
}

function findSheet({data,width:w,height:h}) {
  const gray=new Uint8Array(w*h), hist=new Uint32Array(256), edge=new Uint32Array(256);
  let edgeN=0;
  for(let y=0; y<h; y++) for(let x=0; x<w; x++) {
    const i=y*w+x, j=i*4;
    const value=(data[j]*77+data[j+1]*150+data[j+2]*29)>>8;
    gray[i]=value;
    hist[value]++;
    if(x<3 || y<3 || x>=w-3 || y>=h-3) {edge[value]++;edgeN++;}
  }
  function percentile(bins,n) {
    for(let i=0;i<256;i++) if((n-=bins[i])<=0) return i;
    return 255;
  }
  const white=percentile(hist,w*h*.8), dark=percentile(edge,edgeN*.75);
  if(white<135 || white-dark<38) return null;
  const cut=(white+dark)/2;
  function scan(horizontal,reverse) {
    const len=horizontal?w:h, depth=horizontal?h:w, points=[];
    for(let i=0;i<len;i++) {
      let run=0;
      for(let k=0;k<depth*.46;k++) {
        const d=reverse?depth-1-k:k;
        const lum=gray[horizontal?d*w+i:i*w+d];
        run=lum>cut?run+1:0;
        if(run===4) {
          if(k>=7) points.push([i,d+(reverse?3:-3)]);
          break;
        }
      }
    }
    return borderLine(points,len);
  }
  const top=scan(true,false), bottom=scan(true,true), left=scan(false,false), right=scan(false,true);
  if(!top || !bottom || !left || !right) return null;
  function intersect([a,b],[c,d]) {
    const x=(d+c*b)/(1-c*a);
    return [x,a*x+b];
  }
  const corners=[intersect(top,left),intersect(top,right),intersect(bottom,right),intersect(bottom,left)];
  if(corners.some(([x,y])=>x<4||y<4||x>w-5||y>h-5))return null;
  const [t,r,b,l]=corners.map((p,i)=>distance(p,corners[(i+1)%4]));
  const ratio=Math.max(t+b,l+r)/Math.min(t+b,l+r);
  if(ratio<1.20 || ratio>1.65 || Math.abs(t-b)>.24*Math.max(t,b) || Math.abs(l-r)>.24*Math.max(l,r))return null;
  let area=0;
  for(let i=0;i<4;i++) {
    const [x,y]=corners[i], [u,v]=corners[(i+1)%4], len=distance([x,y],[u,v]);
    area+=x*v-y*u;
    // Each of the four paper edges must have a bright interior AND darker exterior.
    const nx=(y-v)/len, ny=(u-x)/len;
    let good=0;
    for(let j=1;j<=48;j++) {
      const cx=x+(u-x)*j/49, cy=y+(v-y)*j/49;
      const sample=k=>gray[Math.round(cy+k*ny)*w+Math.round(cx+k*nx)];
      if(sample(4)>cut && sample(-4)<cut && sample(4)-sample(-4)>26) good++;
    }
    if(good<39)return null;
  }
  if(area<.74*w*h)return null;
  return corners;
}

// Inverse homography maps every destination pixel to the source quadrilateral.
// Bilinear interpolation preserves small indices without triangle seams.
function projector([[x,y],[u,v],[p,q],[s,t]]) {
  const dx=u-p,dy=v-q,ex=s-p,ey=t-q,fx=x-u+p-s,fy=y-v+q-t;
  const det=dx*ey-dy*ex;
  const g=(fx*ey-fy*ex)/det, h=(dx*fy-dy*fx)/det;
  return [u*(1+g)-x,s*(1+h)-x,x,v*(1+g)-y,t*(1+h)-y,y,g,h];
}

async function warp(canvas, corners) {
  const {width:w,height:h}=canvas;
  const source=canvas.getContext('2d').getImageData(0,0,w,h).data;
  const [a,b,c,d,e,f,g,k]=projector(corners);
  const width=Math.max(distance(corners[0],corners[1]),distance(corners[2],corners[3]));
  const height=Math.max(distance(corners[0],corners[3]),distance(corners[1],corners[2]));
  const scale=Math.min(1,3840/Math.max(width,height),Math.sqrt(10000000/(width*height)));
  const W=canvas.width=Math.round(width*scale), H=canvas.height=Math.round(height*scale);
  const ctx=canvas.getContext('2d');
  let lastYield=performance.now();
  for(let row=0;row<H;row+=64) {
    const part=ctx.createImageData(W,Math.min(64,H-row)), dst=part.data;
    let i=0;
    for(let j=row;j<row+part.height;j++) {
      const v=j/(H-1), bx=b*v+c, by=e*v+f, z=k*v+1;
      for(let x=0;x<W;x++) {
        const u=x/(W-1), inv=1/(g*u+z);
        const sx=clamp((a*u+bx)*inv,w-1.001),sy=clamp((d*u+by)*inv,h-1.001);
        const ix=sx|0,iy=sy|0,tx=sx-ix,ty=sy-iy;
        let pos=(iy*w+ix)*4;
        for(let ch=0;ch<3;ch++,pos++) {
          const lo=source[pos]*(1-tx)+source[pos+4]*tx;
          const hi=source[pos+w*4]*(1-tx)+source[pos+w*4+4]*tx;
          dst[i++]=lo*(1-ty)+hi*ty;
        }
        dst[i++]=255;
      }
    }
    ctx.putImageData(part,0,row);
    if(performance.now()-lastYield>20){
      await new Promise(resolve=>setTimeout(resolve,0));
      lastYield=performance.now();
    }
  }
}

export async function rectifyPaper(file) {
  if(!file || file.size>32*1024*1024 || !/^image\/(jpeg|png|webp)$/i.test(file.type))return file;
  const url=URL.createObjectURL(file), img=new Image(), canvas=document.createElement('canvas');
  try {
    // HTMLImageElement and drawImage both honour EXIF orientation in modern browsers.
    img.src=url;
    await img.decode();
    const w=img.naturalWidth,h=img.naturalHeight;
    if(Math.min(w,h)<540 || w*h>52000000 || Math.max(w,h)>2.05*Math.min(w,h))return file;
    const ctx=canvas.getContext('2d',{willReadFrequently:true});
    function draw(scale) {
      canvas.width=Math.round(w*scale);
      canvas.height=Math.round(h*scale);
      ctx.fillStyle='#fff';
      ctx.fillRect(0,0,canvas.width,canvas.height);
      ctx.imageSmoothingQuality='high';
      ctx.drawImage(img,0,0,canvas.width,canvas.height);
    }
    draw(Math.min(1,560/Math.max(w,h)));
    const pw=canvas.width, ph=canvas.height;
    const corners=findSheet(ctx.getImageData(0,0,pw,ph));
    if(!corners)return file;
    draw(Math.min(1,4000/Math.max(w,h),Math.sqrt(11500000/(w*h))));
    img.removeAttribute('src');
    // Leave a slight safety margin for thin lines near the sheet boundary.
    const cx=corners.reduce((n,p)=>n+p[0],0)/4,cy=corners.reduce((n,p)=>n+p[1],0)/4;
    await warp(canvas,corners.map(([x,y])=>[
      (x+.5+(x-cx)*.01)*canvas.width/pw,
      (y+.5+(y-cy)*.01)*canvas.height/ph
    ]));
    const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',.96));
    if(!blob?.size)return file;
    return new File([blob],'paper.jpg',{type:blob.type,lastModified:file.lastModified});
  } catch {
    return file;
  } finally {
    URL.revokeObjectURL(url);
    canvas.width=canvas.height=1;
    img.removeAttribute('src');
  }
}

// Refine one page at preview scale; all output coordinates still refer to
// the full upright source. No OCR. A dark stroke must differ from nearby
// background as well as its global paper colour (shadows and phone noise).
function refineRegions({data,width:w,height:h}, regions) {
  const gray=new Uint8Array(w*h), ink=new Uint8Array(w*h);
  const unit=Math.min(w,h);
  const radius=Math.max(3,Math.round(unit*.006));
  const pad=Math.max(3,Math.round(unit*.006));
  for(let i=0,j=0;i<gray.length;i++,j+=4)
    gray[i]=(data[j]*77+data[j+1]*150+data[j+2]*29)>>8;
  for(let y=0;y<h;y++)for(let x=0;x<w;x++) {
    const p=y*w+x, v=gray[p];
    if(v>=220)continue;
    const max=Math.max(gray[p-Math.min(x,radius)],gray[p+Math.min(w-1-x,radius)],
      gray[p-Math.min(y,radius)*w],gray[p+Math.min(h-1-y,radius)*w]);
    if(max-v>=32)ink[p]=1;
  }
  const dims=[w,h,w,h];
  const boxes=regions.map(r=>r.map((n,i)=>clamp(Math.round(n*dims[i]/1000),dims[i])));
  const result=boxes.map(r=>r.slice());
  function adjust(index,side) {
    const axis=side%2, cross=1-axis, sign=side<2?-1:1;
    const rect=result[index], origin=boxes[index], start=origin[side];
    const span=origin[axis+2]-origin[axis];
    let limit=Math.min(Math.round(dims[axis]*.045),Math.max(4*pad,Math.round(span*.32)),
      sign>0?dims[axis]-start:start);
    // Stop at the gutter halfway to the next question. Repeated shared
    // passages use identical coordinates and never act as neighbours.
    for(const other of boxes) {
      if(other===origin)continue;
      const overlap=Math.min(origin[cross+2],other[cross+2])-Math.max(origin[cross],other[cross]);
      if(overlap<=0)continue;
      const gap=sign*(other[(side+2)%4]-start);
      if(gap>=0) limit=Math.min(limit,Math.floor(gap/2-dims[axis]/1000));
      else if(other[axis]<start && other[axis+2]>start) limit=0;
    }
    if(limit<1)return;
    const n=rect[cross+2]-rect[cross];
    const stride=axis===1?1:w;
    const band=Math.max(2,Math.min(pad,limit));
    let last=-band, best=0, longest=0;
    for(let offset=-band;offset<limit;offset++) {
      const at=start+(sign===1?offset:-offset-1);
      if(at<0 || at>=dims[axis])continue;
      let pos=axis===1?at*w+rect[0]:rect[1]*w+at;
      let hits=0;
      for(let i=0;i<n && hits<2;i++,pos+=stride)hits+=ink[pos];
      if(hits>=2)last=offset+1;
      else {
        const gap=offset+1-last;
        if(gap>longest) {
          longest=gap;
          best=Math.max(0,last+Math.ceil(gap/2));
        }
        if(gap>=2*band)break;
      }
    }
    // Never extend to an arbitrary hard limit through a dense printed area.
    if(longest>=band && best>0)rect[side]=start+sign*best;
  }
  for(let i=0;i<boxes.length;i++) {
    for(const side of [1,3,0,2,1,3])adjust(i,side);
  }
  return result.map((rect,i)=>rect.map((value,j)=>{
    if(value===boxes[i][j])return regions[i][j];
    const n=value*1000/dims[j];
    return j<2?Math.floor(n):Math.ceil(n);
  }));
}

export async function refineBoxes(file,questions) {
  const copy=questions.map(q=>({...q,regions:q.regions.map(r=>r.slice())}));
  const regions=copy.flatMap(q=>q.regions);
  if(!file || !regions.length || regions.length>192 ||
    regions.some(r=>r.length!==4 || !r.every(Number.isFinite)))return copy;
  const url=URL.createObjectURL(file), img=new Image(), canvas=document.createElement('canvas');
  try {
    img.src=url;
    await img.decode();
    const w=img.naturalWidth,h=img.naturalHeight;
    const scale=Math.min(1,2200/Math.max(w,h),Math.sqrt(3300000/(w*h)));
    canvas.width=Math.round(w*scale);
    canvas.height=Math.round(h*scale);
    const ctx=canvas.getContext('2d',{willReadFrequently:true});
    ctx.fillStyle='#fff';
    ctx.fillRect(0,0,canvas.width,canvas.height);
    ctx.drawImage(img,0,0,canvas.width,canvas.height);
    const corrected=refineRegions(ctx.getImageData(0,0,canvas.width,canvas.height),regions);
    let i=0;
    for(const q of copy)q.regions=q.regions.map(()=>corrected[i++]);
    return copy;
  } catch {
    return copy;
  } finally {
    URL.revokeObjectURL(url);
    canvas.width=canvas.height=1;
    img.removeAttribute('src');
  }
}


